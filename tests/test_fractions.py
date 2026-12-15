import numpy as np
import xarray as xr
from waveclim.fractions import daily_fractions, monthly_sums


def test_fraction_and_month_sum():
    t = np.arange('2001-01-31T00','2001-02-02T00', dtype='datetime64[h]')
    h = np.full((48, 1), 2.0)
    h[:12] = 5.0
    h[24:36] = 8.0
    hs = xr.DataArray(h, dims=('time','node'), coords={'time': t, 'node':[0]})
    tp = xr.full_like(hs, 12.)
    ps = xr.Dataset({k: ('node', [val]) for k,val in {'p10_full':1.,'p90_full':4.,'p10_2001_2020':1.,'p90_2001_2020':7.}.items()})
    daily = daily_fractions(hs,tp,ps)
    assert daily['hs_gt_4p0'].values[:,0].tolist() == [0.5, 0.5]
    assert daily['hs_gt_p90_full'].values[:,0].tolist() == [0.5,0.5]
    assert daily['hs_gt_p90_2001_2020'].values[:,0].tolist() == [0.,0.5]
    assert daily['tp_gt_11_hs_gt_1'].values[:,0].tolist() == [1.,1.]
    monthly = monthly_sums(daily)
    assert monthly['hs_gt_4p0'].values[:,0].tolist() == [0.5,0.5]
    assert float(monthly['p90_full'].values[0]) == 4.


def test_nan_tp_treated_as_zero():
    t = np.arange('2001-01-01T00','2001-01-02T00', dtype='datetime64[h]')
    hs = xr.DataArray(np.full((24,1), 5.), dims=('time','node'), coords={'time':t,'node':[0]})
    tp = xr.full_like(hs, 12.)
    tp[0,0] = np.nan
    ps = xr.Dataset({k: ('node',[v]) for k,v in {'p10_full':1.,'p90_full':4.,'p10_2001_2020':1.,'p90_2001_2020':4.}.items()})
    out = daily_fractions(hs,tp,ps)
    assert float(out['hs_gt_4p0'].values[0,0]) == 1.
    assert np.isclose(float(out['tp_gt_11_hs_gt_1'].values[0,0]), 23 / 24)
