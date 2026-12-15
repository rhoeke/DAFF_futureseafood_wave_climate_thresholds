import csv
import os
import socket
from pathlib import Path
import numpy as np
import xarray as xr
import yaml
from xarray.backends import NetCDF4BackendEntrypoint


REQUIRED_KEYS = ('hs_variable', 'hs_manifest', 'tp_variable', 'tp_manifest', 'time_dim',
                 'node_dim', 'output_root', 'baseline_start', 'baseline_end',
                 'hindcast_start', 'hindcast_end', 'depth_file', 'depth_variable', 'min_depth', 'node_block')


def open_nc(path, **kwargs):
    """Open NetCDF with an explicit backend.

    Otherwise Xarray loads every installed plugin; in the shared conda
    environment one of them tries to reach the internet, which is slow on
    compute nodes.
    """
    return xr.open_dataset(path, engine=NetCDF4BackendEntrypoint, **kwargs)


def temporary_path(dst):
    """Hidden name beside dst, unique to this process; rename to dst when complete."""
    return dst.with_name(f'.{dst.name}.{socket.gethostname()}.{os.getpid()}.tmp')


def save(ds, dst, **kwargs):
    """Write dst so that it only ever exists as a complete file."""
    tmp = temporary_path(dst)
    try:
        ds.to_netcdf(tmp, engine='netcdf4', **kwargs)
        tmp.replace(dst)
    finally:
        tmp.unlink(missing_ok=True)


def settings(cfg):
    """Settings that determine the results; stored as attributes of every output."""
    return {'min_depth_m': float(cfg['min_depth']),
            'full_hindcast': f"{cfg['hindcast_start']}-{cfg['hindcast_end']}",
            'baseline_20_year': f"{cfg['baseline_start']}-{cfg['baseline_end']}"}


def check_settings(cfg, path, attrs):
    """Stop rather than combine results made with different settings."""
    wrong = [k for k, v in settings(cfg).items() if attrs.get(k) != v]
    if wrong:
        raise ValueError(f'{path} was made with different settings ({", ".join(wrong)}); recreate it')


def config(path):
    with open(path) as f:
        cfg = yaml.safe_load(f) or {}
    missing = [key for key in REQUIRED_KEYS if key not in cfg]
    if missing:
        raise ValueError(f'{path} is missing: {", ".join(missing)}')
    return cfg


def manifest(path):
    with open(path, newline='') as f:
        rows = list(csv.DictReader(line for line in f if not line.lstrip().startswith('#')))
    result = {int(r['year']): r['path'] for r in rows}
    if not result:
        raise ValueError(f'Empty manifest: {path}')
    if len(result) != len(rows):
        raise ValueError('Duplicate years in manifest')
    return result


def daily_path(cfg, year):
    return Path(cfg['output_root']) / 'daily_max' / f'hs_daily_max_{year}.nc'


def threshold_path(cfg, start, stop):
    return Path(cfg['output_root']) / 'thresholds' / f'thresholds_nodes_{start:07d}_{stop:07d}.nc'


def metrics_path(cfg, year, start, stop):
    return Path(cfg['output_root']) / 'monthly' / f'metrics_{year}_nodes_{start:07d}_{stop:07d}.nc'


def fractions_path(cfg, year, start, stop):
    return Path(cfg['output_root']) / 'daily' / f'fractions_{year}_nodes_{start:07d}_{stop:07d}.nc'

def monthly_fraction_path(cfg, year, start, stop):
    return Path(cfg['output_root']) / 'monthly' / f'fractions_{year}_nodes_{start:07d}_{stop:07d}.nc'

def tp_manifest(cfg):
    return manifest(cfg['tp_manifest'])


def node_depth(cfg, start, stop):
    """Static depth (m, positive down) for one node block, with its coordinates."""
    n = cfg['node_dim']
    with open_nc(cfg['depth_file']) as ds:
        depth = ds[cfg['depth_variable']]
        if not 0 <= start < stop <= depth.sizes[n]:
            raise ValueError(f'Node block {start}:{stop} is outside the mesh')
        if depth.attrs.get('positive') != 'down':
            raise ValueError("Depth variable must have attribute positive = 'down'")
        return depth.isel({n: slice(start, stop)}).load()


def check_nodes(cfg, depth, nodes):
    """Stop if a file's node coordinate differs from that of the depth file."""
    if not np.array_equal(depth[cfg['node_dim']].values, nodes.values):
        raise ValueError('Depth and wave node coordinates differ')


def merged_path(out_dir, kind, year):
    return Path(out_dir) / kind / f'waveclim_{kind}_{year}.nc'
