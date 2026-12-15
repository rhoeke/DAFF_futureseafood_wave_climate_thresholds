# Wave climate analysis: Gadi prototype scaffold

**Status:** Small-array tests implemented; Gadi source-file integration and HPC performance are **not yet validated**. Project already copied to `/g/data/v95/hoe01e/wave-climate-analysis`.

## Scientific definitions

Input: hourly significant wave height **Hs (m)** and peak period **Tp (s)** at each mesh node, stored in yearly NetCDF files by variable.

### Percentile thresholds
Four node-specific, **month-independent** thresholds are calculated from the distribution of **hourly Hs**:
- P10 and P90 for all available hindcast days.
- P10 and P90 for **2001–2020 inclusive**.

These four thresholds are included as node variables in **both daily and monthly output files**. They are applied to hourly Hs values when calculating the daily fractions. Daily maxima are **not used** for thresholds or final metrics.

### Final daily output: fraction of a 24-hour day

For each day and node, count the number of hourly samples satisfying each condition and divide by **24**. For example, 12 hours with Hs > 4 m gives **0.5**.

| Output variable | Strict hourly condition |
|---|---|
| `hs_gt_1p1` | Hs > 1.1 m |
| `hs_gt_1p5` | Hs > 1.5 m |
| `hs_gt_2p5` | Hs > 2.5 m |
| `hs_gt_4p0` | Hs > 4 m |
| `hs_gt_7p0` | Hs > 7 m |
| `tp_gt_11_hs_gt_1` | Tp > 11 s **and** Hs > 1 m |
| `tp_gt_14_hs_gt_0p5` | Tp > 14 s **and** Hs > 0.5 m |
| `hs_lt_p10_full`, `hs_lt_p10_2001_2020` | Hs < node P10 (two baselines) |
| `hs_gt_p90_full`, `hs_gt_p90_2001_2020` | Hs > node P90 (two baselines) |

There are **11 daily fraction variables** (5 absolute Hs, 2 combined Tp/Hs, 4 percentile). All comparisons are strict. NaN and CF-decoded missing-value placeholders in model Hs/Tp are replaced with **zero** before calculation. A complete day requires 24 hourly **time steps**; absent time steps are not silently invented. With fewer than 24 time steps, the daily result is NaN.

### Final monthly output

For every node, **sum the daily fractions** in each calendar month, separately for each of the 11 conditions. Monthly values are in **equivalent 24-hour days**, not percentages or counts of days with a daily-maximum exceedance. A month with no valid daily fractions is NaN. Partial months with some valid days are retained and should be flagged for coverage before scientific use.

The earlier rough/high-wave-day and consecutive-day spell metrics are **superseded** and are no longer part of the requested final output. Legacy code remains in the scaffold for now but should not be used for production.

## Data locations

- Repository: `/g/data/v95/hoe01e/wave-climate-analysis`
- Daily maxima: **not required**; old `/scratch/v95/wave-climate-analysis/daily_max/` files are legacy and can be removed after review
- Baseline thresholds: `/scratch/v95/wave-climate-analysis/thresholds/`
- Final daily fractions (prototype location): `/scratch/v95/wave-climate-analysis/daily/`
- Final monthly sums (prototype location): `/scratch/v95/wave-climate-analysis/monthly/`

**Archive final daily/monthly scientific outputs to persistent project storage.** NCI scratch is subject to purge and is not backed up.

## Set up on Gadi (repository already in place)

1. Edit `config/hindcast_manifest.csv` for yearly Hs files, `config/tp_manifest.csv` for yearly Tp files, and `config/hindcast.yaml` for actual variable/dimension names and paths.
2. Check `module avail python3`, select an available Python module, and create an environment on permitted project storage. Example: `python3 -m venv /g/data/v95/hoe01e/venvs/waveclim`; activate it and run `python -m pip install -e '.[test]'` where package installation is permitted.
3. Run `pytest -q` and `waveclim inspect --year 2001` after configuring inputs.
4. Validate Hs/Tp timestamps and node alignment, then benchmark one small node block before scaling. Replace `gdata/REPLACE_PROJECT` in PBS scripts with the source input storage project(s). `#PBS -P v95` assumes authorised compute allocation.

## Processing order (run from repository root)

```bash
waveclim inspect --year 2001
# After inspecting data, calculate hourly percentiles for each node block:
waveclim thresholds --node-start 0 --node-stop 1000
# After the matching threshold block exists, calculate hourly-based daily fractions:
waveclim fractions --year 2001 --node-start 0 --node-stop 1000
# Then sum daily fractions to monthly values:
waveclim monthly-fractions --year 2001 --node-start 0 --node-stop 1000
```

`thresholds` reads **hourly Hs** from all manifest years directly. Ensure the full 2001–2020 inventory is present before production. The old `waveclim metrics` command is legacy and does **not** produce the new scientific outputs.

PBS examples (replace Python path and input project in the PBS scripts):

```bash
qsub -v NODE_START=0,NODE_STOP=1000,ENV_PYTHON=/g/data/v95/hoe01e/venvs/waveclim/bin/python pbs/thresholds.pbs
qsub -v YEAR=2001,NODE_START=0,NODE_STOP=1000,ENV_PYTHON=/g/data/v95/hoe01e/venvs/waveclim/bin/python pbs/fractions.pbs
qsub -v YEAR=2001,NODE_START=0,NODE_STOP=1000,ENV_PYTHON=/g/data/v95/hoe01e/venvs/waveclim/bin/python pbs/monthly-fractions.pbs
```

Submit jobs **only after their dependencies succeed**. For production, partition nodes into disjoint blocks. Do not run concurrent writers to the same output file.

## Important pre-production checks

- Inspect actual yearly Hs and Tp NetCDF metadata: time units/calendar/time zone, units, coordinates, compression, chunking, fill values, duplicate/missing timestamps and mesh node order.
- Current daily-fraction implementation requires continuous, hourly, midnight-aligned NumPy `datetime64` timestamps. A missing hour currently raises an error; it must be handled explicitly before production rather than silently ignored. Non-Gregorian CF calendars require adaptation.
- NaN/CF missing-value model values become zero. Daily fractions use a fixed denominator of 24 hourly time steps; absent timestamps remain a separate calendar-integrity error. Validate full calendar-day coverage at yearly boundaries.
- P10/P90 thresholds are calculated from **hourly Hs**, with NaNs/CF missing values replaced by zero, and daily fractions count hourly threshold exceedances.
- The 2001–2020 threshold code currently checks only for a nonempty reference period; it does not yet enforce completeness of all 20 years.
- Full-period baseline is defined by the Hs manifest, not automatically by a hard-coded start/end year.
- Percentile calculation loads the complete **hourly** time axis for one node block; benchmark memory and use small node blocks (e.g. 100-500 nodes initially). Quantile interpolation uses Xarray/NumPy defaults; record versions.
- Final output presently consists of **per-year, per-node-block NetCDF files**, not consolidated mesh-wide files. A merge/archival workflow and monthly coverage flags remain to be implemented.
- Validate Tp variable units (seconds), Hs units (metres), matching hourly timestamps and node order. Check that non-NaN sentinel placeholders are decoded as missing by Xarray; otherwise explicitly configure them before replacing with zero.
- No automatic retry, checkpoint recovery, or PBS dependency manager is provided. Prototype PBS resource requests are illustrative and need benchmarking.
