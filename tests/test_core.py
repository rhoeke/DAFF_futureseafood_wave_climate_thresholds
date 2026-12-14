import numpy as np
import pytest
from waveclim.core import spell_membership, monthly_metrics


def test_spells():
    assert spell_membership([False,True,False,True,True,True,False]).tolist() == [False,False,False,True,True,True,False]


def test_month_boundary_and_strict_thresholds():
    dates = np.arange('2001-01-30','2001-02-04', dtype='datetime64[D]')
    v = np.array([0, 7, 7, 6, np.nan], dtype=float)[:, None]
    out = monthly_metrics(v, dates, np.array([1]), np.array([6]), np.array([1]), np.array([6]), 2001)
    assert out['spell_days_full'][0,0] == 1
    assert out['spell_days_full'][1,0] == 1
    assert out['top_pct_full'][1,0] == 50
    assert out['high_days'][1,0] == 1
    assert out['valid_days'][1,0] == 2


def test_missing_breaks_spell():
    assert spell_membership([True,False,True]).sum() == 0


def test_nonconsecutive_dates_rejected():
    with pytest.raises(ValueError):
        monthly_metrics(np.ones((2,1)), np.array(['2001-01-01','2001-01-03'],dtype='datetime64[D]'),
                        *([np.array([1])] * 4), 2001)
