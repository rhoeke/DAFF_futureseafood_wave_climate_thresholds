# Threshold-based wave climate analysis to support DAFF 

Daily and monthly wave climate metrics, 1981–2025, calculated from the hourly CCHaPS hindcast (SCHISM-WWMIII) at every node of its Australian mesh deeper than 1 m. Runs on NCI Gadi.

This work is based on the "Engineering specs/Generic-gear thresholds” table (the engineering specs summary word document) attached to an email on 14 Dec, 2026.

**Status:** the production run was completed and checked on 16 December 2026. `CLAUDE.md` is the authoritative scientific specification. `docs/scaffold-review.md` records how the code was reviewed, tested and run.

## Input

CCHaPS (https://data.csiro.au/collection/csiro:65669): hourly significant wave height **Hs (m)** and peak period **Tp (s)** at each mesh node, stored in yearly NetCDF files by variable.


## Output dataset

Location: `/g/data/v95/hoe01e/DAFF/wave-climate-output` (90 files, 88 GB)

| Files | Time steps per file | Metric units |
|---|---|---|
| `daily/waveclim_daily_YYYY.nc` | 365 or 366 (`day`) | `1` (fraction of a 24-hour day) |
| `monthly/waveclim_monthly_YYYY.nc` | 12 (`month`) | `day` (equivalent 24-hour days) |

Each file covers the whole mesh of 1,425,188 nodes (dimension `nSCHISM_hgrid_node`), in the same order as the CCHaPS files.

### Metrics
| Variable | Hourly condition |
|---|---|
| `hs_gt_1p1` | Hs > 1.1 m |
| `hs_gt_1p5` | Hs > 1.5 m |
| `hs_gt_2p5` | Hs > 2.5 m |
| `hs_gt_4p0` | Hs > 4 m |
| `hs_gt_7p0` | Hs > 7 m |
| `tp_gt_11_hs_gt_1` | Tp > 11 s **and** Hs > 1 m |
| `tp_gt_14_hs_gt_0p5` | Tp > 14 s **and** Hs > 0.5 m |
| `hs_lt_p10_full`, `hs_lt_p10_2001_2020` | Hs < node P10 |
| `hs_gt_p90_full`, `hs_gt_p90_2001_2020` | Hs > node P90 |

Both daily and monthly files also contain:

- `p10_full`, `p90_full`, `p10_2001_2020`, `p90_2001_2020`: the percentile thresholds (m)
- `depth`: static depth (m, positive down, below mean sea level)
- `SCHISM_hgrid_node_x`, `SCHISM_hgrid_node_y`: longitude and latitude

### Percentile thresholds
Four node-specific, **month-independent** thresholds are calculated from the distribution of **hourly Hs**:
- P10 and P90 for all available hindcast days.
- P10 and P90 for **2001–2020 inclusive** - used for comparison with CCHaPS 20-year timeslice projections.


### Example

```python
import xarray as xr

root = '/g/data/v95/hoe01e/DAFF/wave-climate-output'
ds = xr.open_dataset(f'{root}/monthly/waveclim_monthly_2001.nc')
annual_days = ds['hs_gt_2p5'].sum('month', skipna=False)  # NaN where depth <= 1 m
```

### Visual assessment notebooks

Two notebooks are provided in `notebooks/` for exploratory checks and map-based QA of the merged outputs:

- `notebooks/daily_output_assessment.ipynb`
- `notebooks/monthly_output_assessment.ipynb`

They target `/g/data/v95/hoe01e/wave-climate-output/daily` and `/g/data/v95/hoe01e/wave-climate-output/monthly` directly, and use Cartopy/Matplotlib map styling suited to the unstructured SCHISM node outputs.

Keep `skipna=False` in sums. Otherwise Xarray turns the masked nodes into zeros.


## Definitions

- **Inputs:** hourly significant wave height (Hs, m) and peak period (Tp, s).
- **Daily value:** the number of hours meeting the condition, divided by 24. Twelve hours with Hs > 4 m gives 0.5.
- **Monthly value:** the sum of the daily values in the month. It isn't a percentage or a count of days on which the condition occurred.
- **Percentiles:** P10 and P90 of *hourly* Hs at each node, over all months together, for two periods: 1981–2025 (`full`) and 2001–2020. Linear interpolation is used.
- **Comparisons:** all are strict (`>` or `<`). Thresholds are stored as float64 because rounding them would miscount hours exactly equal to a threshold.
- **Depth mask:** thresholds and metrics are calculated only where static depth is greater than 1 m, which is 899,062 nodes (63%). They are NaN everywhere else, including at exactly 1 m.
- **Missing values:** at nodes deeper than 1 m, missing hourly Hs or Tp counts as zero, including in the percentiles.
- **Missing timestamps:** these are never filled in. A gap in the hourly time axis stops the calculation. The source files have none.

### Known limitations

- Some nodes just deeper than 1 m still dry out at times. Those hours count as zero, which can lower P10 and raise the count of hours below P10. In one sampled block of 5036 nodes, 55 of the 4502 deeper than 1 m had missing hours in 2001.
- The depth mask is static and doesn't follow tide or surge.
- The files don't record how many hours were missing at each node.

## Workflow

```text
hourly Hs (1981-2025) ──> thresholds: P10/P90 per node ──┐
hourly Hs and Tp (one year) ─────────────────────────────┴─> daily fractions ──> monthly sums
                                                                    └──────┬──────────┘
static depth ──> mask applied to every stage                        merge all blocks
                                                                           │
                                                          one daily and one monthly file per year
```

The mesh is processed in 283 blocks of 5036 nodes, matching the node chunks in the source files. Block files go to `/scratch/v95/wave-climate-analysis` and are then merged.

### Set up

Run everything from the repository root. The shared environment has all the dependencies, so nothing needs installing:

```bash
module use /g/data/xp65/public/modules
module load conda/analysis3-26.11
export PYTHONPATH=$PWD/src
python3 -m pytest -q
```

You need membership of the NCI projects `v95`, `ia39` (source data) and `xp65` (shared environment).

Settings are in `config/hindcast.yaml`: paths, periods, depth limit and block size. The source file for each year is listed in `config/hs_manifest.csv` and `config/tp_manifest.csv`.

### Full run

Submit each job only after the previous one has succeeded.

```bash
# 1. Thresholds, daily and monthly block files (add -v BLOCKS=0-31 for a pilot)
qsub pbs/batch.pbs

# 2. Check every file exists, and compare samples with the raw data
python3 scripts/check_output.py --sample 60,139,200,282 --blocks 0-282

# 3. Merge the blocks into one daily and one monthly file per year
qsub -v OUT_DIR=/g/data/v95/hoe01e/wave-climate-output pbs/merge.pbs
```

| Step | Resources used in December 2026 |
|---|---|
| Batch | 72 min in total on 48 CPUs, 115 SU, up to 156 GB of memory (pilot plus full run) |
| Check | Login node; split `--blocks` into about four ranges to stay under the CPU limit |
| Merge | 18 min on 12 CPUs, 7 SU |

- **Resuming:** resubmit the same command. Finished files are skipped, and files appear under their final name only when complete. There is no automatic retry.
- **Changing settings:** files made with a different depth limit or percentile period are rejected, not reused. Use a new `output_root` and `OUT_DIR`.
- **Merging:** `merge` needs all 283 blocks. It checks node order and depth, and keeps the block files.
- **Storage:** `/scratch` is purged and not backed up, so merge to `/g/data` promptly. Block and merged files each take about 88 GB.

### One block or year

```bash
python3 -m waveclim.cli inspect --year 2001
python3 -m waveclim.cli thresholds --node-start 0 --node-stop 200
python3 -m waveclim.cli fractions --year 2001 --node-start 0 --node-stop 200
python3 -m waveclim.cli monthly-fractions --year 2001 --node-start 0 --node-stop 200
```

These write to `output_root`, so use `--config` (before the command name) with a copy of the config that has a different `output_root` when testing. Don't process large blocks on a login node.

### Reading the source files

The CCHaPS Hs and Tp files have an incorrect `valid_max` of 50 in packed units. Plain `netCDF4-python` therefore hides every Hs above 0.05 m unless you turn off its automatic masking. Xarray reads them correctly.

## Repository

| Path | Purpose |
|---|---|
| `src/waveclim/cli.py` | Commands and the threshold, daily and monthly stages |
| `src/waveclim/percentiles.py` | Percentiles from packed data, with limited memory |
| `src/waveclim/fractions.py` | Daily fractions and monthly sums |
| `src/waveclim/batch.py` | Running many blocks, resuming and merging |
| `src/waveclim/labels.py` | Units and descriptions of output variables |
| `src/waveclim/io.py` | Config, manifests, paths, depth and safe file writing |
| `scripts/check_output.py` | Checks block files against the raw data |
| `scripts/relabel_outputs.py` | Corrected the labels of merged files made before `labels.py`; not needed for new runs |
| `pbs/` | Job scripts; `batch.pbs` and `merge.pbs` are the production ones |
| `tests/` | Unit and end-to-end tests |

**Legacy, not for production:** the `daily` and `metrics` commands, `src/waveclim/core.py`, `tests/test_core.py`, `pbs/daily.pbs` and `pbs/monthly.pbs`. They calculate daily maxima and spell metrics that are no longer part of the specification.

The block files left on `/scratch` from the December 2026 run still have incorrect units and descriptions. Use the merged files.

