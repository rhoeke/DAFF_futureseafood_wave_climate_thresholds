"""CLI for inspection, yearly daily maxima, spatial-block thresholds and monthly metrics."""
import argparse
from pathlib import Path
import numpy as np
import xarray as xr
from .io import config, manifest, daily_path, threshold_path, metrics_path
from .core import monthly_metrics
from .fractions import daily_fractions, monthly_sums
from .io import fractions_path, monthly_fraction_path, tp_manifest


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
    """Node-wise P10/P90 of HOURLY Hs, with invalid values treated as zero.

    Memory-bound reference implementation: loads one node block across all years.
    Benchmark on a small block before using on the full mesh.
    """
    dst = threshold_path(cfg, start, stop)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    t, n = cfg['time_dim'], cfg['node_dim']
    years = sorted(manifest(cfg['manifest']))
    if not set(range(cfg['baseline_start'], cfg['baseline_end'] + 1)).issubset(years):
        raise ValueError('2001-2020 baseline years missing from manifest')
    pieces = []
    for year in years:
        path = manifest(cfg['manifest'])[year]
        with xr.open_dataset(path) as ds:
            v = ds[cfg['variable']].isel({n: slice(start, stop)}).transpose(t, n)
            # Include NaNs and CF-decoded fill values as zeros in the distribution.
            pieces.append(v.fillna(0).load())
    data = xr.concat(pieces, dim=t)
    period = data.sel({t: slice(f"{cfg['baseline_start']}-01-01",
                                 f"{cfg['baseline_end']}-12-31")})
    if period.sizes[t] == 0:
        raise ValueError('Empty 2001-2020 hourly baseline')
    result = xr.Dataset()
    for label, arr in [('full', data), ('2001_2020', period)]:
        for q, name in [(0.1, 'p10'), (0.9, 'p90')]:
            result[f'{name}_{label}'] = (arr.quantile(q, dim=t, skipna=False)
                                          .drop_vars('quantile', errors='ignore')
                                          .astype('float32'))
    result.attrs['percentile_reference'] = 'hourly Hs, all months combined'
    result.attrs['invalid_values'] = 'NaN/CF missing values replaced with 0'
    result.attrs['baseline_20_year'] = f"{cfg['baseline_start']}-{cfg['baseline_end']}"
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



def fraction_stage(cfg, year, start, stop):
    """Read one year's Hs and Tp for one node block; write daily fractions."""
    dst = fractions_path(cfg, year, start, stop)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    t, n = cfg['time_dim'], cfg['node_dim']
    hs_file = manifest(cfg['manifest'])[year]
    tp_file = tp_manifest(cfg)[year]
    with xr.open_dataset(hs_file) as hd, xr.open_dataset(tp_file) as pd:
        hs = hd[cfg['variable']].isel({n: slice(start, stop)}).transpose(t, n).fillna(0).load()
        tp = pd[cfg['tp_variable']].isel({n: slice(start, stop)}).transpose(t, n).fillna(0).load()
        if not hs[n].identical(tp[n]):
            raise ValueError('Hs and Tp node coordinates differ')
        with xr.open_dataset(threshold_path(cfg, start, stop)) as td:
            threshold = td.load()
        result = daily_fractions(hs, tp, threshold, time_dim=t,
                                 min_hours=cfg.get('min_hours_per_day', 24))
        result.attrs['hs_source'] = hs_file
        result.attrs['tp_source'] = tp_file
        result.to_netcdf(dst, engine='netcdf4', encoding={k: {'zlib': True, 'complevel': 2}
                                                            for k in result.data_vars})
    print(dst)


def monthly_fraction_stage(cfg, year, start, stop):
    src = fractions_path(cfg, year, start, stop)
    dst = monthly_fraction_path(cfg, year, start, stop)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    with xr.open_dataset(src) as ds:
        result = monthly_sums(ds).load()
    result.to_netcdf(dst, engine='netcdf4', encoding={k: {'zlib': True, 'complevel': 2}
                                                        for k in result.data_vars})
    print(dst)

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--config', default='config/hindcast.yaml')
    sub = p.add_subparsers(dest='command', required=True)
    for name in ['inspect','daily','thresholds','metrics','fractions','monthly-fractions']:
        q = sub.add_parser(name)
        if name in ['inspect','daily','metrics','fractions','monthly-fractions']:
            q.add_argument('--year', type=int, required=True)
        if name in ['thresholds','metrics','fractions','monthly-fractions']:
            q.add_argument('--node-start', type=int, required=True)
            q.add_argument('--node-stop', type=int, required=True)
    args = p.parse_args(); cfg = config(args.config)
    if args.command == 'inspect': inspect(cfg, args.year)
    elif args.command == 'daily': daily(cfg, args.year)
    elif args.command == 'thresholds': thresholds(cfg, args.node_start, args.node_stop)
    elif args.command == 'metrics': metrics(cfg, args.year, args.node_start, args.node_stop)
    elif args.command == 'fractions': fraction_stage(cfg, args.year, args.node_start, args.node_stop)
    else: monthly_fraction_stage(cfg, args.year, args.node_start, args.node_stop)

if __name__ == '__main__':
    main()
