# Wave climate analysis: Gadi prototype scaffold

**Status: tested small-array numerical kernel; Gadi integration is NOT yet validated.**

## Scientific outputs
- Monthly rough-wave days: daily maximum Hs strictly > 2.5 m.
- Monthly high-wave days: daily maximum Hs strictly > 6.0 m.
- Monthly low-decile frequency (% of valid days): daily maximum strictly < node P10.
- Monthly top-decile frequency (%): daily maximum strictly > node P90.
- Monthly wave-spell days: daily maximum > node P90 and at least one immediately adjacent calendar day also > P90.
- Both percentile metrics and spell days are output for two **season-independent** baselines: all hindcast days and 2001-2020 inclusive.
- Output per (year, month, node-block). Valid-day counts included. Missing data break spells. First/last month retained.

## Scratch layout
`/scratch/v95/wave-climate-analysis/{daily_max,thresholds,monthly}`.
NCI scratch is subject to purge and is not backed up; archive final scientific products elsewhere.

## Set up on Gadi
1. Clone/unzip the repository somewhere accessible to compute nodes, preferably project `/g/data` (not the 10 GiB home quota).
2. Edit `config/hindcast_manifest.csv` to give **one explicit year,path row per file**, and `config/hindcast.yaml` to match variable and dimension names. Remove commented example lines if desired.
3. Inspect `module avail python3`; load an available pinned Python module. Create an environment on permitted project storage with the required packages. Example: `python3 -m venv /g/data/PROJECT/USER/venvs/waveclim` then activate it and `python -m pip install -e '.[test]'`. Install dependencies only where network/package access is permitted; compute nodes generally have no internet.
4. `pytest -q`; `waveclim inspect --year 2001` (after config edit).
5. Benchmark one yearly daily job before submitting many. Edit PBS `#PBS -l storage=` to include the actual input gdata project; `#PBS -P v95` assumes v95 compute allocation is authorised.

## Commands (run in repo root)
```
waveclim inspect --year 2001
waveclim daily --year 2001
waveclim thresholds --node-start 0 --node-stop 1000
waveclim metrics --year 2001 --node-start 0 --node-stop 1000
```
`thresholds` requires daily files for **all manifest years**; `metrics` requires matching threshold block. Start with a **small test manifest** and complete daily files for those years. The 2001-2020 threshold will use only years present in the manifest, so production must verify all 20 years are present.

PBS examples (replace `/g/data/PROJECT/USER/venvs/waveclim/bin/python`):
```
qsub -v YEAR=2001,ENV_PYTHON=/g/data/PROJECT/USER/venvs/waveclim/bin/python pbs/daily.pbs
qsub -v NODE_START=0,NODE_STOP=1000,ENV_PYTHON=/g/data/PROJECT/USER/venvs/waveclim/bin/python pbs/thresholds.pbs
qsub -v YEAR=2001,NODE_START=0,NODE_STOP=1000,ENV_PYTHON=/g/data/PROJECT/USER/venvs/waveclim/bin/python pbs/monthly.pbs
```
Submit only after dependencies finish successfully. For production, partition nodes into disjoint blocks and run thresholds before monthly jobs. Do not run concurrent jobs writing the same output file.

## Important pre-production checks
- Source file metadata, time coordinate (UTC or local), daily boundaries, regular hourly sampling, CF calendar, and node coordinates have not been inspected. Current prototype assumes NumPy-compatible Gregorian datetimes and midnight-aligned hourly samples.
- `min_hours_per_day=24` marks partial days missing. Validate duplicate/missing hourly timestamps; `resample` count alone does not detect duplicate hours.
- **Do not use full baseline results until the complete 2001-2020 inventory is verified.** The prototype only rejects an entirely empty 20-year subset.
- Full-period baseline is computed from the years in the manifest, not automatically from a specified start/end year.
- Threshold calculation loads the entire time axis for one node block into RAM; size block to available memory and benchmark. Each threshold block reads all yearly daily files.
- A 1-day halo is loaded from adjacent yearly daily files for event continuity. Missing yearly files are not silently synthesised.
- NetCDF daily-max writing is single-writer per year and may be I/O-bound. Benchmark and profile before scaling.
- For 360-day or noleap CF calendars, adapt `datetime64` calendar code and tests.
- Percentile interpolation uses xarray/NumPy default linear quantile; record versions for reproducibility.
- Validate coordinate equality and node ordering across yearly inputs before production; this prototype assumes consistent node order.
- No automatic retry, checkpoint recovery, output merger, or batch dependency manager yet.
