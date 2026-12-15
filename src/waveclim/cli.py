"""CLI for inspection, yearly daily maxima, spatial-block thresholds and monthly metrics."""
import argparse
from pathlib import Path
import numpy as np
import xarray as xr
from .io import config, manifest, daily_path, threshold_path, metrics_path
from .core import monthly_metrics
from .labels import relabel
from .percentiles import packed_quantiles, read_packed
from .fractions import daily_fractions, monthly_sums
from .io import (check_nodes, check_settings, fractions_path, monthly_fraction_path, node_depth,
                 open_nc, save, settings, tp_manifest)


def inspect(cfg, year):
    path = manifest(cfg['hs_manifest'])[year]
    with open_nc(path, decode_times=True) as ds:
        print('PATH:', path)
        print(ds)
        var = ds[cfg['hs_variable']]
        print('SHAPE:', var.shape, 'DTYPE:', var.dtype)
        print('CHUNKS:', var.encoding.get('chunksizes'))
        print('COMPRESSION:', {k: var.encoding.get(k) for k in ['zlib','complevel','shuffle']})
        print('TIME FIRST/LAST:', ds[cfg['time_dim']].values[[0,-1]])


def daily(cfg, year):
    src = manifest(cfg['hs_manifest'])[year]
    dst = daily_path(cfg, year)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    t, n = cfg['time_dim'], cfg['node_dim']
    with open_nc(src, chunks={n: cfg['node_chunk']}) as ds:
        h = ds[cfg['hs_variable']].transpose(t, n)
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
    with open_nc(path) as ds:
        arr = ds['hs_daily_max'].isel({cfg['node_dim']: slice(start, stop)}).load()
    return arr


def depth_attrs(cfg):
    return {'depth_mask': 'calculated only where static depth > min_depth_m; NaN elsewhere',
            'depth_source': str(cfg['depth_file'])}


def thresholds(cfg, start, stop):
    """Node-wise P10/P90 of HOURLY Hs, with invalid values treated as zero.

    Nodes no deeper than min_depth are not calculated and are NaN.
    Hourly values stay in the source's packed dtype (uint16 for CCHaPS) and are
    decoded a few nodes at a time, so peak memory is about
    hours * nodes * 2 bytes, plus one decoded sub-block.
    """
    dst = threshold_path(cfg, start, stop)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    n = cfg['node_dim']
    sources = manifest(cfg['hs_manifest'])
    wanted = range(cfg['hindcast_start'], cfg['hindcast_end'] + 1)
    absent = [y for y in wanted if y not in sources]
    if absent:
        raise ValueError(f'Hindcast years missing from manifest: {absent}')
    if not (cfg['hindcast_start'] <= cfg['baseline_start'] <= cfg['baseline_end'] <= cfg['hindcast_end']):
        raise ValueError('Baseline period must lie within the hindcast period')
    depth = node_depth(cfg, start, stop)
    deep = depth.values > cfg['min_depth']
    out = {f'{p}_{tag}': np.full(stop - start, np.nan)
           for tag in ('full', '2001_2020') for p in ('p10', 'p90')}
    if deep.any():
        packed, scale, years, nodes = read_packed(
            [sources[y] for y in wanted], cfg['hs_variable'], cfg['time_dim'], n, start, stop, deep)
        check_nodes(cfg, depth, nodes)
        if set(np.unique(years)) != set(wanted):
            raise ValueError('Years in the Hs files do not match the hindcast period')
        in_baseline = (years >= cfg['baseline_start']) & (years <= cfg['baseline_end'])
        for tag, take in [('full', None), ('2001_2020', in_baseline)]:
            # Keep float64: rounding to float32 breaks strict comparison with equal Hs.
            p10, p90 = packed_quantiles(packed, scale, (0.1, 0.9), take)
            out[f'p10_{tag}'][deep] = p10
            out[f'p90_{tag}'][deep] = p90
    result = xr.Dataset({name: (n, values) for name, values in out.items()}, coords=depth.coords)
    result['depth'] = depth
    result.attrs['percentile_reference'] = 'hourly Hs, all months combined'
    result.attrs['invalid_values'] = 'NaN/CF missing values replaced with 0'
    result.attrs.update(settings(cfg))
    result.attrs.update(depth_attrs(cfg))
    save(relabel(result, 'thresholds'), dst)
    print(dst)


def metrics(cfg, year, start, stop):
    dst = metrics_path(cfg, year, start, stop)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    t, n = cfg['time_dim'], cfg['node_dim']
    years = sorted(manifest(cfg['hs_manifest']))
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
    with open_nc(threshold_path(cfg, start, stop)) as td:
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
    """Read one year's Hs and Tp for one node block; write daily fractions.

    Nodes no deeper than min_depth are not calculated and are NaN.
    """
    dst = fractions_path(cfg, year, start, stop)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    t, n = cfg['time_dim'], cfg['node_dim']
    hs_file = manifest(cfg['hs_manifest'])[year]
    tp_file = tp_manifest(cfg)[year]
    depth = node_depth(cfg, start, stop)
    deep = np.flatnonzero(depth.values > cfg['min_depth'])
    # With no deep node, read only the time axis.
    block = slice(start, stop) if deep.size else slice(start, start)
    with open_nc(hs_file) as hd, open_nc(tp_file) as pd:
        hs = hd[cfg['hs_variable']].isel({n: block}).transpose(t, n).load()
        tp = pd[cfg['tp_variable']].isel({n: block}).transpose(t, n).load()
        if not hs[n].identical(tp[n]):
            raise ValueError('Hs and Tp node coordinates differ')
        with open_nc(threshold_path(cfg, start, stop)) as td:
            check_settings(cfg, threshold_path(cfg, start, stop), td.attrs)
            threshold = td.drop_vars('depth').load()
        if deep.size:
            check_nodes(cfg, depth, hs[n])
        result = daily_fractions(hs.isel({n: deep}), tp.isel({n: deep}), threshold.isel({n: deep}),
                                 time_dim=t, min_hours=cfg.get('min_hours_per_day', 24))
        # Put shallow nodes back as NaN.
        result = result.reindex({n: depth[n]}).assign_coords(depth.coords)
        result['depth'] = depth
        result.attrs.update(settings(cfg))
        result.attrs.update(depth_attrs(cfg))
        result.attrs['hs_source'] = hs_file
        result.attrs['tp_source'] = tp_file
        save(relabel(result, 'daily'), dst,
             encoding={k: {'zlib': True, 'complevel': 2} for k in result.data_vars})
    print(dst)


def monthly_fraction_stage(cfg, year, start, stop):
    src = fractions_path(cfg, year, start, stop)
    dst = monthly_fraction_path(cfg, year, start, stop)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    with open_nc(src) as ds:
        check_settings(cfg, src, ds.attrs)
        result = monthly_sums(ds).load()
    save(relabel(result, 'monthly'), dst,
         encoding={k: {'zlib': True, 'complevel': 2} for k in result.data_vars})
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
    q = sub.add_parser('batch', help='thresholds, daily and monthly files for many node blocks')
    q.add_argument('--blocks', help='inclusive range of block numbers, e.g. 0-9 (default: whole mesh)')
    q.add_argument('--years', help='inclusive range of output years (default: whole hindcast)')
    q.add_argument('--workers', type=int, default=1, help='blocks processed at once')
    q = sub.add_parser('merge', help='join all node blocks into one daily and one monthly file per year')
    q.add_argument('--years', help='inclusive range of years (default: whole hindcast)')
    q.add_argument('--out-dir', required=True)
    q.add_argument('--workers', type=int, default=1, help='files written at once')
    args = p.parse_args(); cfg = config(args.config)
    if args.command == 'inspect': inspect(cfg, args.year)
    elif args.command == 'daily': daily(cfg, args.year)
    elif args.command == 'thresholds': thresholds(cfg, args.node_start, args.node_stop)
    elif args.command == 'metrics': metrics(cfg, args.year, args.node_start, args.node_stop)
    elif args.command == 'fractions': fraction_stage(cfg, args.year, args.node_start, args.node_stop)
    elif args.command == 'monthly-fractions':
        monthly_fraction_stage(cfg, args.year, args.node_start, args.node_stop)
    else:
        from . import batch
        if args.command == 'batch':
            failed = batch.run_batch(cfg, args.blocks, args.years, args.workers)
        else:
            failed = batch.run_merge(cfg, args.out_dir, args.years, args.workers)
        if failed:
            raise SystemExit(f'{failed} task(s) failed; rerun the same command to resume')

if __name__ == '__main__':
    main()
