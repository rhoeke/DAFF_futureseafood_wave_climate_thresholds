"""Daily fractions of hourly Hs/Tp conditions, and their monthly sums."""
import numpy as np
import xarray as xr

HS_LIMITS = (1.1, 1.5, 2.5, 4.0, 7.0)


def daily_fractions(hs, tp, thresholds, time_dim='time', min_hours=24):
    """Fractions of hourly model conditions, with NaNs replaced by zero.

    Missing timestamps are different from missing *values*: this routine requires
    24 hourly time steps per complete day. A partial day is NaN, not zero.
    """
    if not hs[time_dim].identical(tp[time_dim]):
        raise ValueError('Hs and Tp time coordinates differ')
    times = hs[time_dim].values.astype('datetime64[ns]')
    if len(times) == 0 or len(np.unique(times)) != len(times):
        raise ValueError('Empty or duplicate timestamps')
    if np.any(times != times.astype('datetime64[h]').astype('datetime64[ns]')):
        raise ValueError('Non-hour-aligned timestamps')
    if len(times) > 1 and np.any(np.diff(times) != np.timedelta64(1, 'h')):
        raise ValueError('Missing or irregular hourly timestamps')
    hs = hs.fillna(0)
    tp = tp.fillna(0)
    specs = {f'hs_gt_{str(lim).replace(".", "p")}': hs > lim for lim in HS_LIMITS}
    specs['tp_gt_11_hs_gt_1'] = (tp > 11) & (hs > 1)
    specs['tp_gt_14_hs_gt_0p5'] = (tp > 14) & (hs > 0.5)
    for tag in ('full', '2001_2020'):
        specs[f'hs_lt_p10_{tag}'] = hs < thresholds[f'p10_{tag}']
        specs[f'hs_gt_p90_{tag}'] = hs > thresholds[f'p90_{tag}']
    # Use count of time steps, not valid data values, to distinguish absent hours.
    step_count = xr.ones_like(hs, dtype='int8').resample({time_dim: '1D'}).sum()
    result = xr.Dataset({name: (mask.resample({time_dim: '1D'}).sum() / 24.0)
                         .where(step_count == 24).astype('float32')
                         for name, mask in specs.items()})
    result = result.rename({time_dim: 'day'})
    for name, threshold in thresholds.data_vars.items():
        # float64, so stored thresholds reproduce the strict comparisons above.
        result[name] = threshold.astype('float64')
    result.attrs['fraction_denominator'] = '24 model hourly time steps'
    result.attrs['percentile_reference'] = 'hourly Hs, all months combined'
    result.attrs['invalid_values'] = 'NaN/CF missing values replaced with 0'
    result.attrs['inequalities'] = 'strict'
    return result


def monthly_sums(daily):
    """Sum daily fractions; zero-valid-day months are NaN, not zero."""
    metrics = [k for k in daily.data_vars if k.startswith(('hs_gt_', 'hs_lt_', 'tp_gt_'))]
    monthly = daily[metrics].resample(day='MS').sum(min_count=1).rename({'day': 'month'})
    for key in daily.data_vars:
        if key == 'depth' or key.startswith(('p10_', 'p90_')):
            monthly[key] = daily[key]
    monthly.attrs['aggregation'] = 'sum of daily fractions, units equivalent 24-hour days'
    return monthly
