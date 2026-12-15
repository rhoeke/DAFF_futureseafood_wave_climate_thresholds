"""Descriptive attributes of the output variables.

Arithmetic on the source arrays carries their Hs/Tp attributes along (units,
standard_name, packed valid_max, ...), which are wrong for fractions of a day.
"""
CONDITIONS = {
    'hs_gt_1p1': 'Hs > 1.1 m', 'hs_gt_1p5': 'Hs > 1.5 m', 'hs_gt_2p5': 'Hs > 2.5 m',
    'hs_gt_4p0': 'Hs > 4 m', 'hs_gt_7p0': 'Hs > 7 m',
    'tp_gt_11_hs_gt_1': 'Tp > 11 s and Hs > 1 m',
    'tp_gt_14_hs_gt_0p5': 'Tp > 14 s and Hs > 0.5 m',
    'hs_lt_p10_full': 'Hs < node P10 of {full}', 'hs_gt_p90_full': 'Hs > node P90 of {full}',
    'hs_lt_p10_2001_2020': 'Hs < node P10 of {base}', 'hs_gt_p90_2001_2020': 'Hs > node P90 of {base}',
}
THRESHOLDS = {
    'p10_full': '10th percentile of hourly Hs, {full}', 'p90_full': '90th percentile of hourly Hs, {full}',
    'p10_2001_2020': '10th percentile of hourly Hs, {base}', 'p90_2001_2020': '90th percentile of hourly Hs, {base}',
}


def variable_attrs(name, old, dataset_attrs, kind):
    """Correct attributes for one variable; old ones are kept only where still true.

    kind is 'thresholds', 'daily' or 'monthly'; dataset_attrs supplies the periods.
    """
    if name in ('day', 'month'):
        return {k: v for k, v in old.items() if k != 'base_date'}
    if name in CONDITIONS:
        # 'day', not 'days': Xarray would decode 'days' to a time difference.
        prefix, units = {'daily': ('Fraction of the day with', '1'),
                         'monthly': ('Equivalent 24-hour days in the month with', 'day')}[kind]
        text = f'{prefix} hourly {CONDITIONS[name]}'
    elif name in THRESHOLDS:
        text, units = THRESHOLDS[name], 'm'
    else:
        return dict(old)
    new = {'long_name': text.format(full=dataset_attrs['full_hindcast'], base=dataset_attrs['baseline_20_year']),
           'units': units, 'mesh': 'SCHISM_hgrid', 'location': 'node'}
    if 'coordinates' in old:
        new['coordinates'] = old['coordinates']
    return new


def relabel(ds, kind):
    """Apply variable_attrs to every variable of an Xarray dataset, in place."""
    for name, var in ds.variables.items():
        var.attrs = variable_attrs(name, var.attrs, ds.attrs, kind)
    return ds
