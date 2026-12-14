"""CLI for inspection, yearly daily maxima, spatial-block thresholds and monthly metrics."""
import argparse
from pathlib import Path
import numpy as np
import xarray as xr
from .io import config, manifest, daily_path, threshold_path, metrics_path
from .core import monthly_metrics


def inspect(cfg, year):
    path = manifest(cfg['manifest'])[year]
    with xr.open_dataset(path, decode_times=True) as ds:
        print('PATH:', path)
        print(ds)
        var = ds[cfg['variable']]
        print('SHAPE:', var.shape, 'DTYPE:', var.dtype)
        print('CHUNKS:', var.encoding.get('chunksizes'))
        print('COMPRESSION:', {k: var.encoding.get(k) for k in ['zlib','complevel','shuffle']})
        print('TIME FIRST/LAST:', ds[cfg['time_dim']].values[[0,-1]])


def daily(cfg, year):
    src = manifest(cfg['manifest'])[year]
    dst = daily_path(cfg, year)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    t, n = cfg['time_dim'], cfg['node_dim']
    with xr.open_dataset(src, chunks={n: cfg['node_chunk']}) as ds:
        h = ds[cfg['variable']].transpose(t, n)
        # Count finite hourly samples to prevent partial days appearing complete.
        counts = h.notnull().resample({t: '1D'}).sum()
        maxima = h.resample({t: '1D'}).max(skipna=True)
        maxima = maxima.where(counts >= cfg['min_hours_per_day']).astype('float32')
        maxima = maxima.rename('hs_daily_max')
        result = xr.Dataset({'hs_daily_max': maxima, 'valid_hour_count': counts.astype('int16')})
        result.attrs['min_hours_per_day'] = cfg['min_hours_per_day']
        result.attrs['source_file'] = str(src)
        enc = {name: {'zlib': True, 'complevel': 2, 'chunksizes': (min(31, result.sizes[t]),
                      min(cfg['node_chunk'], result.sizes[n]))} for name in result.data_vars}
        tmp = dst.with_suffix('.tmp.nc')
        try:
            result.to_netcdf(tmp, engine='netcdf4', encoding=enc)
            tmp.replace(dst)
        finally:
            if tmp.exists():
                tmp.unlink()
    print(dst)


def load_daily(cfg, year, start, stop):
    path = daily_path(cfg, year)
    with xr.open_dataset(path) as ds:
        arr = ds['hs_daily_max'].isel({cfg['node_dim']: slice(start, stop)}).load()
    return arr


def thresholds(cfg, start, stop):
    dst = threshold_path(cfg, start, stop)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    years = sorted(manifest(cfg['manifest']))
    data = xr.concat([load_daily(cfg, y, start, stop) for y in years], dim=cfg['time_dim'])
    t = cfg['time_dim']; n = cfg['node_dim']
    period = data.sel({t: slice(f"{cfg['baseline_start']}-01-01", f"{cfg['baseline_end']}-12-31")})
    if period.sizes[t] == 0:
        raise ValueError('2001-2020 baseline has no data')
    result = xr.Dataset()
    for label, arr in [('full', data), ('2001_2020', period)]:
        for q, name in [(0.1, 'p10'), (0.9, 'p90')]:
            # Node blocks are small enough to fit in RAM; time is complete for each node.
            result[f'{name}_{label}'] = arr.quantile(q, dim=t, skipna=True).drop_vars('quantile', errors='ignore').astype('float32')
    result.attrs['baseline_20_year'] = f"{cfg['baseline_start']}-{cfg['baseline_end']}"
    result.attrs['percentiles_use'] = 'daily maximum Hs, all months combined'
    result.to_netcdf(dst, engine='netcdf4')
    print(dst)


def metrics(cfg, year, start, stop):
    dst = metrics_path(cfg, year, start, stop)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    t, n = cfg['time_dim'], cfg['node_dim']
    years = sorted(manifest(cfg['manifest']))
    if year not in years:
        raise ValueError(f'Year {year} absent from manifest')
    arr = load_daily(cfg, year, start, stop)
    # Add exactly one day of halo from adjacent files where available.
    pieces = []
    if year - 1 in years:
        pieces.append(load_daily(cfg, year - 1, start, stop).isel({t: slice(-1, None)}))
    pieces.append(arr)
    if year + 1 in years:
        pieces.append(load_daily(cfg, year + 1, start, stop).isel({t: slice(0, 1)}))
    joined = xr.concat(pieces, dim=t).sortby(t)
    # Explicit calendar-day reindexing ensures missing dates break spells.
    dates = joined[t].values.astype('datetime64[D]')
    calendar = np.arange(dates[0], dates[-1] + np.timedelta64(1, 'D'), np.timedelta64(1, 'D'))
    joined = joined.reindex({t: calendar.astype('datetime64[ns]')})
    with xr.open_dataset(threshold_path(cfg, start, stop)) as td:
        ps = [td[key].values for key in ['p10_full','p90_full','p10_2001_2020','p90_2001_2020']]
    values = joined.values
    output = monthly_metrics(values, joined[t].values, *ps, target_year=year)
    coords = {'month': np.arange(1,13), n: arr[n].values}
    result = xr.Dataset({key: (('month', n), val) for key, val in output.items()}, coords=coords)
    result.attrs.update(year=year, spell_definition='exceedance day with at least one adjacent exceedance day',
                        thresholds='node-specific, not month-specific; strict inequalities')
    result.to_netcdf(dst, engine='netcdf4', encoding={key: {'zlib': True, 'complevel': 2} for key in output})
    print(dst)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--config', default='config/hindcast.yaml')
    sub = p.add_subparsers(dest='command', required=True)
    for name in ['inspect','daily','thresholds','metrics']:
        q = sub.add_parser(name)
        if name in ['inspect','daily','metrics']:
            q.add_argument('--year', type=int, required=True)
        if name in ['thresholds','metrics']:
            q.add_argument('--node-start', type=int, required=True)
            q.add_argument('--node-stop', type=int, required=True)
    args = p.parse_args(); cfg = config(args.config)
    if args.command == 'inspect': inspect(cfg, args.year)
    elif args.command == 'daily': daily(cfg, args.year)
    elif args.command == 'thresholds': thresholds(cfg, args.node_start, args.node_stop)
    else: metrics(cfg, args.year, args.node_start, args.node_stop)

if __name__ == '__main__':
    main()
