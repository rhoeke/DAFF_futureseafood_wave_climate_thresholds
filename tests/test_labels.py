"""Output variables must describe themselves, not the Hs/Tp arrays they came from."""
import runpy
from pathlib import Path

import netCDF4
import numpy as np
import xarray as xr

from test_pipeline import project, run  # noqa: F401  (fixture)
from waveclim.labels import CONDITIONS, THRESHOLDS

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/relabel_outputs.py'
SOURCE = {'units': 'metre', 'long_name': 'Significant wave height', 'SCHISM_WWM3_name': 'WWM_1',
          'standard_name': 'sea_surface_wave_significant_height'}


def check(path, kind):
    ds = xr.open_dataset(path)
    metrics = [] if kind == 'thresholds' else list(CONDITIONS)
    assert set(ds.data_vars) == {*metrics, *THRESHOLDS, 'depth'}
    for name in [*metrics, *THRESHOLDS]:
        attrs = ds[name].attrs
        assert set(attrs) == {'long_name', 'units', 'mesh', 'location'}, name
        assert attrs['units'] == ('m' if name in THRESHOLDS else {'daily': '1', 'monthly': 'day'}[kind])
        assert ds[name].dtype.kind == 'f'  # not decoded to a time difference
    assert ds['p10_full'].attrs['long_name'] == '10th percentile of hourly Hs, 2000-2002'
    if metrics:
        assert ds['hs_gt_p90_2001_2020'].attrs['long_name'].endswith('hourly Hs > node P90 of 2001-2002')
        assert 'base_date' not in ds['day' if kind == 'daily' else 'month'].attrs
    ds.close()


def test_labels_everywhere_and_relabel_script(project, monkeypatch):
    tmp_path, _ = project
    for source in tmp_path.glob('[ht][sp]_*.nc'):
        with netCDF4.Dataset(source, 'a') as ds:
            ds[source.name[:2]].setncatts(SOURCE)
            ds['time'].setncattr('base_date', '1999-12-01')
    merged = tmp_path / 'merged'
    run(monkeypatch, tmp_path, 'batch', '--years', '2001')
    run(monkeypatch, tmp_path, 'merge', '--years', '2001', '--out-dir', str(merged))
    for kind in ('thresholds', 'daily', 'monthly'):
        for path in (tmp_path / 'out' / kind).glob('*.nc'):
            check(path, kind)
    for kind in ('daily', 'monthly'):
        path = merged / kind / f'waveclim_{kind}_2001.nc'
        check(path, kind)
        with netCDF4.Dataset(path, 'a') as ds:  # bring back the old fault
            values = {k: v[:].filled(np.nan) for k, v in ds.variables.items()}
            for name in CONDITIONS:
                ds[name].setncatts({**SOURCE, 'valid_max': np.uint16(50)})
            ds['p10_full'].delncattr('units')
        relabel = runpy.run_path(str(SCRIPT))['main']
        relabel([str(path)])
        check(path, kind)
        with netCDF4.Dataset(path) as ds:
            for name, want in values.items():
                np.testing.assert_array_equal(ds[name][:].filled(np.nan), want)
