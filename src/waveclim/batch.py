"""Restartable processing of many node blocks, and merging of the results."""
import multiprocessing
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed

import netCDF4
import numpy as np

from . import cli
from .labels import variable_attrs
from .io import (check_settings, fractions_path, merged_path, monthly_fraction_path, node_depth,
                 open_nc, temporary_path, threshold_path)


def parse_range(text, first, last):
    """Inclusive 'A-B' or 'A' as a list, limited to first..last; None means all."""
    if text is None:
        return list(range(first, last + 1))
    ends = [int(x) for x in text.split('-')]
    low, high = ends[0], ends[-1]
    if len(ends) > 2 or not first <= low <= high <= last:
        raise ValueError(f'Range {text} is not within {first}-{last}')
    return list(range(low, high + 1))


def node_blocks(cfg):
    """Every (start, stop) node block of the mesh, in order."""
    with open_nc(cfg['depth_file']) as ds:
        nodes = ds.sizes[cfg['node_dim']]
    size = cfg['node_block']
    return [(i, min(i + size, nodes)) for i in range(0, nodes, size)]


def needed(cfg, path):
    """True if path must be made. A finished file is reused only if its settings match."""
    if not path.exists():
        return True
    with netCDF4.Dataset(path) as ds:
        check_settings(cfg, path, ds.__dict__)
    return False


def process_block(cfg, start, stop, years):
    """Make whichever files are missing for one block; returns how many were made."""
    made = 0
    if needed(cfg, threshold_path(cfg, start, stop)):
        cli.thresholds(cfg, start, stop)
        made += 1
    for year in years:
        if needed(cfg, fractions_path(cfg, year, start, stop)):
            cli.fraction_stage(cfg, year, start, stop)
            made += 1
        if needed(cfg, monthly_fraction_path(cfg, year, start, stop)):
            cli.monthly_fraction_stage(cfg, year, start, stop)
            made += 1
    return made


def run_tasks(function, tasks, workers):
    """Run {label: args}; report each result, carry on after failures, return their number."""
    began = time.time()
    failed = done = 0

    def report(label, call):
        nonlocal failed, done
        done += 1
        try:
            message = f'ok, {call()} file(s) made'
        except Exception:
            failed += 1
            message = 'FAILED\n' + traceback.format_exc()
        print(f'[{done}/{len(tasks)}, {time.time() - began:.0f} s] {label}: {message}', flush=True)

    if workers == 1:
        for label, args in tasks.items():
            report(label, lambda: function(*args))
    else:
        # spawn: HDF5 state must not be shared with the parent process.
        with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context('spawn')) as pool:
            futures = {pool.submit(function, *args): label for label, args in tasks.items()}
            for future in as_completed(futures):
                report(futures[future], future.result)
    return failed


def run_batch(cfg, blocks=None, years=None, workers=1):
    every = node_blocks(cfg)
    years = parse_range(years, cfg['hindcast_start'], cfg['hindcast_end'])
    tasks = {f'block {b} (nodes {every[b][0]}-{every[b][1]})': (cfg, *every[b], years)
             for b in parse_range(blocks, 0, len(every) - 1)}
    return run_tasks(process_block, tasks, workers)


def run_merge(cfg, out_dir, years=None, workers=1):
    tasks = {f'{kind} {year}': (cfg, out_dir, kind, year)
             for year in parse_range(years, cfg['hindcast_start'], cfg['hindcast_end'])
             for kind in ('daily', 'monthly')}
    return run_tasks(merge_year, tasks, workers)


def merge_year(cfg, out_dir, kind, year):
    """Join one year's block files into a whole-mesh file, copying stored values unchanged."""
    dst = merged_path(out_dir, kind, year)
    if not needed(cfg, dst):
        return 0
    block_path = fractions_path if kind == 'daily' else monthly_fraction_path
    sources = {b: block_path(cfg, year, *b) for b in node_blocks(cfg)}
    absent = [str(p) for p in sources.values() if not p.exists()]
    if absent:
        raise FileNotFoundError(f'{len(absent)} of {len(sources)} block files missing, first: {absent[0]}')
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = temporary_path(dst)
    try:
        with netCDF4.Dataset(tmp, 'w') as out:
            copy_blocks(cfg, sources, out, kind)
        tmp.replace(dst)
    finally:
        tmp.unlink(missing_ok=True)
    return 1


def copy_blocks(cfg, sources, out, kind):
    n = cfg['node_dim']
    total = max(stop for _, stop in sources)
    depth = node_depth(cfg, 0, total)
    template = None
    for (start, stop), path in sources.items():
        with netCDF4.Dataset(path) as ds:
            ds.set_auto_maskandscale(False)
            check_settings(cfg, path, ds.__dict__)
            if template is None:
                template = {name: (v.dimensions, v.dtype, v.__dict__) for name, v in ds.variables.items()}
                fixed = {name: v[:] for name, v in ds.variables.items() if n not in v.dimensions}
                out.setncatts(ds.__dict__)
                for name, dim in ds.dimensions.items():
                    out.createDimension(name, total if name == n else len(dim))
                for name, v in ds.variables.items():
                    # One node block per chunk, so no chunk is ever rewritten.
                    chunks = [min(cfg['node_block'], total) if d == n else min(31, len(ds.dimensions[d]))
                              for d in v.dimensions]
                    attrs = dict(v.__dict__)
                    new = out.createVariable(name, v.dtype, v.dimensions, zlib=True, complevel=2, shuffle=True,
                                             chunksizes=chunks, fill_value=attrs.pop('_FillValue', None))
                    # Relabel here too: block files made before labels.py have wrong attributes.
                    new.setncatts(variable_attrs(name, attrs, ds.__dict__, kind))
                    if name in fixed:
                        new.set_auto_maskandscale(False)
                        new[:] = fixed[name]
                out.set_auto_maskandscale(False)
            if {name: v.dimensions for name, v in ds.variables.items()} != {k: t[0] for k, t in template.items()}:
                raise ValueError(f'Variables differ between block files: {path}')
            for name, values in fixed.items():
                v = ds[name]
                if (v.__dict__.get('units') != template[name][2].get('units')
                        or not np.array_equal(v[:], values)):
                    raise ValueError(f'{name} differs between block files: {path}')
            here = depth.isel({n: slice(start, stop)})
            if not (np.array_equal(ds[n][:], here[n].values) and np.array_equal(ds['depth'][:], here.values)):
                raise ValueError(f'Nodes or depth do not match the depth file: {path}')
            for name, v in ds.variables.items():
                if n in v.dimensions:
                    out[name][tuple(slice(start, stop) if d == n else slice(None) for d in v.dimensions)] = v[:]
