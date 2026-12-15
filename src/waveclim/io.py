import csv
from pathlib import Path
import yaml


def config(path):
    with open(path) as f:
        return yaml.safe_load(f)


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
