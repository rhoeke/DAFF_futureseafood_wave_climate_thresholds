"""End-to-end checks on small packed files that mimic the CCHaPS sources."""
import csv
import re
import sys
from pathlib import Path

import numpy as np
import pytest
import xarray as xr
import yaml

from waveclim import cli
from waveclim.io import config, manifest
from waveclim.percentiles import packed_quantiles, read_packed

ROOT = Path(__file__).resolve().parents[1]
FILL = 65535
NODE = 'nSCHISM_hgrid_node'
HOURS = 31 * 24


def write(path, name, year, packed):
    time = np.datetime64(f'{year}-01-01T00', 'ns') + np.arange(HOURS) * np.timedelta64(1, 'h')
    ds = xr.Dataset({name: (('time', NODE), packed)}, coords={'time': time, NODE: np.arange(packed.shape[1])})
    # valid_max = 50 (packed) is present in the real files and must be ignored.
    ds[name].attrs = {'scale_factor': 0.001, '_FillValue': np.uint16(FILL), 'valid_max': np.uint16(50)}
    ds.to_netcdf(path, engine='netcdf4')


def write_depth(folder, depth):
    xr.Dataset({'depth': (NODE, depth, {'positive': 'down'})}, coords={NODE: np.arange(len(depth))}
               ).to_netcdf(folder / 'depth.nc', engine='netcdf4')


@pytest.fixture
def project(tmp_path):
    rng = np.random.default_rng(0)
    data = {'hs': {}, 'tp': {}}
    for name, low, high in [('hs', 300, 330), ('tp', 9000, 16000)]:
        rows = []
        for year in (2000, 2001, 2002):
            # Few distinct Hs values, so many hours equal a threshold exactly.
            packed = rng.integers(low, high, size=(HOURS, 40)).astype('uint16')
            if name == 'hs':
                packed += np.uint16(5 * (year - 2000))
                packed[:, 20:30] *= 5  # exercises the fixed Hs limits
                packed[:100, 1] = FILL
                packed[:, 2] = FILL
            path = tmp_path / f'{name}_{year}.nc'
            write(path, name, year, packed)
            data[name][year] = np.where(packed == FILL, 0, packed).astype(int)
            rows.append((year, path))
        with open(tmp_path / f'{name}.csv', 'w', newline='') as f:
            csv.writer(f).writerows([('year', 'path'), *rows])
    # Nodes 5-9 are land, 10 is exactly at the limit, 11 is shallow, 12 is just deep enough.
    depth = np.full(40, 20, dtype='float32')
    depth[5:10], depth[10], depth[11], depth[12] = -3, 1, 0.5, 1.01
    write_depth(tmp_path, depth)
    cfg = {'hs_variable': 'hs', 'hs_manifest': str(tmp_path / 'hs.csv'), 'tp_variable': 'tp',
           'tp_manifest': str(tmp_path / 'tp.csv'), 'time_dim': 'time', 'node_dim': NODE,
           'output_root': str(tmp_path / 'out'), 'min_hours_per_day': 24,
           'baseline_start': 2001, 'baseline_end': 2002, 'hindcast_start': 2000, 'hindcast_end': 2002,
           'depth_file': str(tmp_path / 'depth.nc'), 'depth_variable': 'depth', 'min_depth': 1.0, 'node_block': 16}
    (tmp_path / 'c.yaml').write_text(yaml.safe_dump(cfg))
    return tmp_path, data


def run(monkeypatch, tmp_path, *args):
    monkeypatch.setattr(sys, 'argv', ['waveclim', '--config', str(tmp_path / 'c.yaml'), *args])
    cli.main()


def test_cli_matches_integer_reference(project, monkeypatch):
    tmp_path, data = project
    block = ['--node-start', '0', '--node-stop', '40']
    run(monkeypatch, tmp_path, 'inspect', '--year', '2001')
    run(monkeypatch, tmp_path, 'thresholds', *block)
    run(monkeypatch, tmp_path, 'fractions', '--year', '2001', *block)
    run(monkeypatch, tmp_path, 'monthly-fractions', '--year', '2001', *block)
    out = tmp_path / 'out'
    th = xr.open_dataset(next((out / 'thresholds').glob('*.nc')))
    day = xr.open_dataset(next((out / 'daily').glob('*.nc')))
    month = xr.open_dataset(next((out / 'monthly').glob('*.nc')))
    hs, tp = data['hs'][2001], data['tp'][2001]
    expected = {f'hs_gt_{k}': hs > v for k, v in
                {'1p1': 1100, '1p5': 1500, '2p5': 2500, '4p0': 4000, '7p0': 7000}.items()}
    expected['tp_gt_11_hs_gt_1'] = (tp > 11000) & (hs > 1000)
    expected['tp_gt_14_hs_gt_0p5'] = (tp > 14000) & (hs > 500)
    shallow = np.r_[5:12]
    ties = 0
    for tag, years in [('full', (2000, 2001, 2002)), ('2001_2020', (2001, 2002))]:
        ref = np.concatenate([data['hs'][y] for y in years])
        # Interpolated percentiles in packed units; the margin only absorbs rounding.
        p10, p90 = np.quantile(ref, [0.1, 0.9], axis=0)
        p10[shallow] = p90[shallow] = np.nan
        for name, q in [('p10', p10), ('p90', p90)]:
            for ds in (th, day, month):
                assert ds[f'{name}_{tag}'].dtype == 'float64'
                np.testing.assert_allclose(ds[f'{name}_{tag}'], q / 1000, rtol=1e-12, atol=1e-12)
            ties += np.isclose(hs, q, atol=1e-6, rtol=0).sum()
        expected[f'hs_lt_p10_{tag}'] = hs < p10 - 1e-6
        expected[f'hs_gt_p90_{tag}'] = hs > p90 + 1e-6
    assert ties > 1000  # the strict-inequality check is meaningless without ties
    for name, mask in expected.items():
        want = mask.reshape(31, 24, -1).sum(1) / 24
        want[:, shallow] = np.nan
        np.testing.assert_allclose(day[name], want, atol=1e-6, err_msg=name)
        np.testing.assert_allclose(month[name][0], want.sum(0), atol=1e-5, err_msg=name)


def test_threshold_memory_layout(project):
    tmp_path, data = project
    packed, scale, years, _ = read_packed([tmp_path / f'hs_{y}.nc' for y in (2000, 2001)], 'hs', 'time', NODE, 5, 25)
    assert packed.dtype == 'uint16' and packed.shape == (20, 2 * HOURS)
    assert years.tolist() == [2000] * HOURS + [2001] * HOURS
    whole = packed_quantiles(packed, scale, (0.1, 0.9), nodes_per_block=20)
    np.testing.assert_array_equal(whole, packed_quantiles(packed, scale, (0.1, 0.9), nodes_per_block=3))
    with pytest.raises(ValueError, match='outside the mesh'):
        read_packed([tmp_path / 'hs_2000.nc'], 'hs', 'time', NODE, 30, 50)


def test_missing_hindcast_year_rejected(project, monkeypatch):
    tmp_path, _ = project
    lines = (tmp_path / 'hs.csv').read_text().splitlines()
    (tmp_path / 'hs.csv').write_text('\n'.join(lines[:-1]) + '\n')
    with pytest.raises(ValueError, match=r'Hindcast years missing from manifest: \[2002\]'):
        run(monkeypatch, tmp_path, 'thresholds', '--node-start', '0', '--node-stop', '4')


def test_old_config_keys_rejected(tmp_path):
    (tmp_path / 'old.yaml').write_text('variable: hs\nmanifest: x.csv\n')
    with pytest.raises(ValueError, match='hs_variable, hs_manifest'):
        config(tmp_path / 'old.yaml')


@pytest.mark.parametrize('name', ['hs', 'tp'])
def test_shipped_config_and_manifests(name):
    cfg = config(ROOT / 'config/hindcast.yaml')
    assert (cfg['hindcast_start'], cfg['hindcast_end'], cfg['min_depth'], cfg['node_block']) == (1981, 2025, 1.0, 5036)
    rows = manifest(ROOT / cfg[f'{name}_manifest'])
    assert sorted(rows) == list(range(1981, 2026))
    for year, path in rows.items():
        assert f'/1hr/{name}/{name}_' in path and f'_{year}01010000-{year}12312300.nc' in path


@pytest.mark.parametrize('path', sorted((ROOT / 'pbs').glob('*.pbs')), ids=lambda p: p.name)
def test_pbs_storage(path):
    storage = re.search(r'^#PBS -l storage=(\S+)$', path.read_text(), re.M).group(1).split('+')
    assert set(storage) == {'scratch/v95', 'gdata/v95', 'gdata/ia39', 'gdata/xp65'}


def test_block_without_deep_nodes(project, monkeypatch):
    tmp_path, _ = project
    block = ['--node-start', '5', '--node-stop', '11']
    run(monkeypatch, tmp_path, 'thresholds', *block)
    run(monkeypatch, tmp_path, 'fractions', '--year', '2001', *block)
    run(monkeypatch, tmp_path, 'monthly-fractions', '--year', '2001', *block)
    for folder, names in [('thresholds', 4), ('daily', 15), ('monthly', 15)]:
        ds = xr.open_dataset(next((tmp_path / 'out' / folder).glob('*.nc')))
        metrics = [v for v in ds.data_vars if v != 'depth']
        assert len(metrics) == names and ds.sizes[NODE] == 6
        assert all(ds[v].isnull().all() for v in metrics)
        assert ds['depth'].notnull().all()


def test_changed_depth_limit_needs_new_thresholds(project, monkeypatch):
    tmp_path, _ = project
    block = ['--node-start', '0', '--node-stop', '4']
    run(monkeypatch, tmp_path, 'thresholds', *block)
    cfg = yaml.safe_load((tmp_path / 'c.yaml').read_text())
    (tmp_path / 'c.yaml').write_text(yaml.safe_dump({**cfg, 'min_depth': 2.0}))
    with pytest.raises(ValueError, match=r'different settings \(min_depth_m\)'):
        run(monkeypatch, tmp_path, 'fractions', '--year', '2001', *block)
