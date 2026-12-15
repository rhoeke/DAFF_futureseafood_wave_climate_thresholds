"""Batch, restart and merge on the small packed files from test_pipeline."""
import os
import subprocess
import sys

import numpy as np
import pytest
import xarray as xr
import yaml

from test_pipeline import NODE, project, run  # noqa: F401  (fixture)
from waveclim.batch import parse_range


def files(folder):
    return {p.relative_to(folder): p.stat().st_mtime_ns for p in folder.rglob('*') if p.is_file()}


def test_batch_and_merge_match_single_block_run(project, monkeypatch):
    tmp_path, _ = project
    out, merged = tmp_path / 'out', tmp_path / 'merged'
    run(monkeypatch, tmp_path, 'batch', '--workers', '2')
    first = files(out)
    # Blocks 0-16, 16-32, 32-40; three threshold files, and daily + monthly for three years.
    assert len(first) == 3 + 3 * 3 * 2
    run(monkeypatch, tmp_path, 'merge', '--out-dir', str(merged))
    assert len(files(merged)) == 6

    cfg = yaml.safe_load((tmp_path / 'c.yaml').read_text())
    (tmp_path / 'c.yaml').write_text(yaml.safe_dump({**cfg, 'output_root': str(tmp_path / 'one'), 'node_block': 40}))
    run(monkeypatch, tmp_path, 'batch')
    for kind in ('daily', 'monthly'):
        for year in (2000, 2001, 2002):
            whole = xr.open_dataset(tmp_path / 'one' / kind / f'fractions_{year}_nodes_0000000_0000040.nc')
            joined = xr.open_dataset(merged / kind / f'waveclim_{kind}_{year}.nc')
            xr.testing.assert_identical(joined, whole)
            assert joined[NODE].values.tolist() == list(range(40))


def test_restart_makes_only_missing_files(project, monkeypatch):
    tmp_path, _ = project
    out = tmp_path / 'out'
    run(monkeypatch, tmp_path, 'batch', '--blocks', '0-1', '--years', '2001')
    for path in files(out):
        os.utime(out / path, (1, 1))  # file times may only have 1 s resolution
    before = files(out)
    assert len(before) == 6
    lost = out / 'daily' / 'fractions_2001_nodes_0000016_0000032.nc'
    lost.unlink()
    run(monkeypatch, tmp_path, 'batch', '--blocks', '0-1', '--years', '2001')
    after = files(out)
    assert after.keys() == before.keys()
    assert [k for k in after if after[k] != before[k]] == [lost.relative_to(out)]


def test_failure_is_reported_and_leaves_no_partial_file(project, monkeypatch, capsys):
    tmp_path, _ = project
    (tmp_path / 'tp_2001.nc').unlink()
    with pytest.raises(SystemExit, match='3 task'):
        run(monkeypatch, tmp_path, 'batch')
    assert capsys.readouterr().out.count('FAILED') == 3
    assert not list((tmp_path / 'out').rglob('.*'))
    merged = tmp_path / 'merged'
    with pytest.raises(SystemExit, match='task'):
        run(monkeypatch, tmp_path, 'merge', '--years', '2001', '--out-dir', str(merged))
    assert 'block files missing' in capsys.readouterr().out
    assert not files(merged)


def test_interrupted_write_is_cleaned_up(project, monkeypatch):
    tmp_path, _ = project

    def broken(self, path, **kwargs):
        path.write_bytes(b'partial')
        raise OSError('disk full')
    monkeypatch.setattr(xr.Dataset, 'to_netcdf', broken)
    with pytest.raises(OSError, match='disk full'):
        run(monkeypatch, tmp_path, 'thresholds', '--node-start', '0', '--node-stop', '4')
    assert not files(tmp_path / 'out')


def test_changed_settings_are_not_reused(project, monkeypatch, capsys):
    tmp_path, _ = project
    run(monkeypatch, tmp_path, 'batch', '--years', '2001')
    cfg = yaml.safe_load((tmp_path / 'c.yaml').read_text())
    (tmp_path / 'c.yaml').write_text(yaml.safe_dump({**cfg, 'baseline_start': 2000}))
    with pytest.raises(SystemExit):
        run(monkeypatch, tmp_path, 'batch', '--years', '2001')
    with pytest.raises(SystemExit):
        run(monkeypatch, tmp_path, 'merge', '--years', '2001', '--out-dir', str(tmp_path / 'merged'))
    assert 'different settings (baseline_20_year)' in capsys.readouterr().out


def test_merge_rejects_wrong_nodes(project, monkeypatch, capsys):
    tmp_path, _ = project
    run(monkeypatch, tmp_path, 'batch', '--years', '2001')
    daily = tmp_path / 'out' / 'daily'
    (daily / 'fractions_2001_nodes_0000016_0000032.nc').write_bytes(
        (daily / 'fractions_2001_nodes_0000000_0000016.nc').read_bytes())
    with pytest.raises(SystemExit, match='1 task'):
        run(monkeypatch, tmp_path, 'merge', '--years', '2001', '--out-dir', str(tmp_path / 'merged'))
    assert 'Nodes or depth do not match' in capsys.readouterr().out


def test_parse_range():
    assert parse_range(None, 0, 3) == [0, 1, 2, 3]
    assert parse_range('2', 0, 3) == [2] and parse_range('1-2', 0, 3) == [1, 2]
    for bad in ('2-9', '3-1', '1-2-3'):
        with pytest.raises(ValueError):
            parse_range(bad, 0, 3)


def test_reading_does_not_load_other_xarray_plugins(project):
    tmp_path, _ = project
    code = ('import sys; from waveclim.io import open_nc; from xarray.backends import plugins; '
            f'open_nc(r"{tmp_path / "hs_2000.nc"}").load(); '
            'sys.exit(plugins.list_engines.cache_info().currsize)')
    assert subprocess.run([sys.executable, '-c', code]).returncode == 0
