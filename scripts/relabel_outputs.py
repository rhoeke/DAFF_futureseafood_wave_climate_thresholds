"""Correct variable attributes in existing merged files, in place. Safe to rerun.

    PYTHONPATH=src python3 scripts/relabel_outputs.py /path/to/merged/daily/*.nc ...

Only attributes change. The table of compressed data chunks (position and size in
the file) is compared before and after, to confirm that no data was rewritten.
"""
import sys
from pathlib import Path

import h5py
import netCDF4
import numpy as np

from waveclim.labels import variable_attrs


def chunk_table(path):
    table = {}
    with h5py.File(path, 'r') as f:
        for name, v in f.items():
            if isinstance(v, h5py.Dataset) and v.chunks:
                rows = []
                v.id.chunk_iter(lambda c: rows.append((c.chunk_offset, c.byte_offset, c.size)))
                table[name] = sorted(rows)
    return table


def main(paths):
    for path in paths:
        kind = Path(path).parent.name
        if kind not in ('daily', 'monthly'):
            raise SystemExit(f'Expected a daily/ or monthly/ folder: {path}')
        before = chunk_table(path)
        changed = 0
        with netCDF4.Dataset(path, 'a') as ds:
            for name, v in ds.variables.items():
                old = {k: x for k, x in v.__dict__.items() if k != '_FillValue'}
                new = variable_attrs(name, old, ds.__dict__, kind)
                for k in old.keys() - new.keys():
                    v.delncattr(k)
                    changed += 1
                for k, x in new.items():
                    if k not in old or not np.array_equal(old[k], x):
                        v.setncattr(k, x)
                        changed += 1
        if chunk_table(path) != before:
            raise SystemExit(f'DATA LAYOUT CHANGED: {path}')
        print(path, changed, 'attributes changed', flush=True)


if __name__ == '__main__':
    main(sys.argv[1:])
