"""Pure numerical kernels. A qualifying spell day has an adjacent exceedance day."""
import numpy as np


def spell_membership(exceed, valid=None):
    """Boolean array (time, nodes); caller supplies one-day halos at boundaries.

    Missing days break spells. Never join over missing dates or missing values.
    """
    x = np.asarray(exceed, dtype=bool)
    if x.ndim == 1:
        x = x[:, None]
        squeeze = True
    else:
        squeeze = False
    if valid is not None:
        x = x & np.asarray(valid, dtype=bool).reshape(x.shape)
    prev = np.zeros_like(x)
    nxt = np.zeros_like(x)
    prev[1:] = x[:-1]
    nxt[:-1] = x[1:]
    result = x & (prev | nxt)
    return result[:, 0] if squeeze else result


def monthly_metrics(values, dates, p10_full, p90_full, p10_20, p90_20, target_year):
    """Small in-memory reference kernel; values include adjacent-year halo days.

    values: float array (days, nodes), dates: numpy datetime64[D] array.
    Missing calendar dates are forbidden: caller must reindex to daily frequency.
    """
    v = np.asarray(values)
    d = np.asarray(dates, dtype='datetime64[D]')
    if v.ndim != 2 or len(d) != len(v):
        raise ValueError('values must be (days,nodes) and match dates')
    if len(d) > 1 and not np.all(np.diff(d) == np.timedelta64(1, 'D')):
        raise ValueError('dates must be consecutive daily dates (reindex gaps first)')
    valid = np.isfinite(v)
    years = d.astype('datetime64[Y]').astype(int) + 1970
    months = (d.astype('datetime64[M]').astype(int) % 12) + 1
    results = {}
    for tag, p10, p90 in [('full', p10_full, p90_full), ('2001_2020', p10_20, p90_20)]:
        p10 = np.asarray(p10); p90 = np.asarray(p90)
        low = valid & (v < p10[None, :])
        top = valid & (v > p90[None, :])
        spell = spell_membership(top)
        results[tag] = (low, top, spell)
    out = {k: [] for k in ['valid_days','rough_days','high_days','low_pct_full','top_pct_full',
                              'spell_days_full','low_pct_2001_2020','top_pct_2001_2020','spell_days_2001_2020']}
    for month in range(1, 13):
        take = (years == target_year) & (months == month)
        count = valid[take].sum(axis=0).astype('int16')
        out['valid_days'].append(count)
        out['rough_days'].append((valid[take] & (v[take] > 2.5)).sum(axis=0).astype('int16'))
        out['high_days'].append((valid[take] & (v[take] > 6.0)).sum(axis=0).astype('int16'))
        for tag, (low, top, spell) in results.items():
            with np.errstate(divide='ignore', invalid='ignore'):
                low_pct = np.where(count > 0, 100 * low[take].sum(axis=0) / count, np.nan)
                top_pct = np.where(count > 0, 100 * top[take].sum(axis=0) / count, np.nan)
            out[f'low_pct_{tag}'].append(low_pct.astype('float32'))
            out[f'top_pct_{tag}'].append(top_pct.astype('float32'))
            out[f'spell_days_{tag}'].append(spell[take].sum(axis=0).astype('int16'))
    return {k: np.stack(v) for k, v in out.items()}
