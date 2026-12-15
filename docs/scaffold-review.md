# Scaffold review

2026-12-15. Reviewed against `CLAUDE.md`. No source, config or PBS file was changed and no PBS job was submitted.

## Status update, 2026-12-15

The five "Must fix" items below are now fixed and tested, uncommitted. The rest of this report describes the scaffold **before** those fixes. On the same 200 nodes, thresholds and all four P10/P90 fractions now match the independent calculation with no nodes affected. Threshold memory measured 0.7 GB for 200 nodes and 1.5 GB for 1259, which extrapolates to about 4.4 GB for 5036. No PBS job has been submitted; the extraction and housekeeping items remain open.

Decisions since made and implemented:

- **Full hindcast** is fixed as 1981-2025; `thresholds` stops if a year is missing.
- **Depth mask** instead of a valid-hours count: nodes with static depth of 1 m or less are NaN in every threshold and metric. 899,062 of 1,425,188 nodes (63%) are deeper than 1 m; 478 are exactly 1 m and are masked. Validated on nodes 704252-704552 (150 deep, 150 masked): all 11 daily and monthly metrics matched the independent calculation.
- **Remaining effect:** some nodes just deeper than 1 m still dry out at times. In the sampled 5036-node column, 54 of 4502 deep nodes had missing hours in part of 2001 and one had them all year. Those hours still count as zero.

## Production run, 2026-12-15 to 16

| Job | Work | Result |
|---|---|---|
| 186936321 | Benchmark, one block | 0.5 SU |
| 186937325 | Pilot, blocks 0-31 | 13 SU, 8 min |
| 186938323 | Remaining 251 blocks | 102 SU, 64 min |
| 186954791 | Merge, 45 years | 7 SU, 18 min |

Final files: `/g/data/v95/hoe01e/wave-climate-output/{daily,monthly}/waveclim_{daily,monthly}_YYYY.nc`, 1981-2025, 88 GB.

- `scripts/check_output.py` matched raw Hs/Tp for 300 nodes in each of blocks 60, 139, 200 and 282 (1988 and 2025), and found no range, NaN or monthly-total problems in any block for 1981, 2004 and 2025.
- Merged files matched the block files in all 354 block comparisons.
- The fractions first carried the Hs labels (metres, "Significant wave height"). `scripts/relabel_outputs.py` corrected the merged files on 2026-12-16 without changing data, and `src/waveclim/labels.py` sets correct labels in future runs. Block files on `/scratch` still have the old labels.

## Verdict

The hourly Hs/Tp pipeline (`thresholds` -> `fractions` -> `monthly-fractions`) is scientifically sound apart from one small rounding bug. It is not ready to run: the shipped config and PBS scripts fail, and the threshold stage needs a more memory-efficient implementation for full-mesh use.

## Must fix before any production run

1. **Config and code disagree.** `config/hindcast.yaml` defines `hs_variable` and `hs_manifest`; `cli.py` (lines 13, 17, 25, 32, 71, 76, 78, 105, 141, 144) reads `variable` and `manifest`. Every command except `monthly-fractions` fails; `inspect` was confirmed to stop with `KeyError: 'manifest'`. Change the code to the new names, which are clearer.
2. **Manifests are empty.** `hs_manifest.csv` and `tp_manifest.csv` contain only comments. Each needs 45 rows (1981-2025).
3. **P10/P90 comparisons are not strictly strict.** `cli.py:91` stores thresholds as float32, but Hs decodes to float64. Hs is quantised to 0.001 m, so many hours equal the threshold exactly, and rounding makes some of them count as `<` or `>`. Store thresholds as float64 here and in `fractions.py:38`.

   | 2001, 200 nodes | Nodes affected (float32) | Largest annual error | Nodes affected (float64) |
   |---|---|---|---|
   | Hs < P10, full | 101 | 0.50 days | 0 |
   | Hs > P90, full | 73 | 0.21 days | 0 |
   | Hs < P10, 2001-2020 | 87 | 0.58 days | 0 |
   | Hs > P90, 2001-2020 | 75 | 0.21 days | 0 |

   The mean annual totals are about 29-40 days, so the error is small, but it is avoidable.
4. **PBS storage is wrong.** All scripts have `gdata/REPLACE_PROJECT`. They need `gdata/ia39` (input), `gdata/v95` (this repository) and `gdata/xp65` (if using the shared environment below).
5. **Threshold memory.** `thresholds` holds 45 years as float64 and concatenates a second copy: 2.3 GB peak for 200 nodes. Scaled linearly, a 5036-node block would need roughly 50 GB, above the 48 GB requested in `thresholds.pbs`. Holding the packed uint16 values and calculating quantiles in node sub-blocks needs about 4 GB for the data.

## Scientific decisions for you

- **Wet/dry nodes.** Missing values become zero, as specified. In the sampled 5036-node column for 2001, 383 nodes were always missing and 206 intermittently missing. For these, zeros lower P10, dry hours can count as `Hs < P10`, and where P10 is 0 that metric is always 0. Permanently dry nodes look the same as calm ones. *Recommendation:* keep the rule, but add a daily count of valid hours so these nodes can be masked later.
- **"Full hindcast" period.** It currently means whatever years are in the manifest. *Recommendation:* set 1981-2025 explicitly and stop if any year is absent.
- **Partial months.** They are summed without a flag. The source has no gaps, so this does not affect current data. *Recommendation:* add a valid-day count per month.

## Source data

| Item | Finding |
|---|---|
| Files | 45 Hs (551 GB) and 45 Tp (249 GB), 1981-2025 |
| Time | Exact hourly calendar years in all 90 files; 394,464 steps |
| Mesh | 1,425,188 nodes (`nSCHISM_hgrid_node`), identical in all files |
| Packing | uint16, scale 0.001, fill 65535; Hs in metres, Tp in seconds |
| Chunks | 1464 times x 5036 nodes, deflate 5 + shuffle; exactly 283 node columns |
| Missing values | Hs and Tp masks matched in the column-years sampled |

**Reading hazard:** the files carry `valid_max = 50` in packed units. Plain `netCDF4-python` therefore masks every Hs above 0.05 m (and every Tp above 0.05 s). Xarray ignores the attribute and is correct. Do not read these files with netCDF4 auto-masking on.

## What was tested

The unmodified commands were run with a temporary config on nodes 700100-700300, using all 45 years for thresholds and 2001 for fractions and monthly sums. An independent calculation on the packed integers gave:

- thresholds equal to within float32 precision (1.2e-7 m);
- all five absolute Hs metrics and both Tp/Hs metrics equal to within float32 precision;
- percentile metrics equal except for the rounding in item 3;
- monthly sums equal to the daily total to within 1e-4 days for `hs_gt_1p1`, the one metric checked.

The six unit tests pass, but four of them cover only legacy code. None covers config loading, the CLI, a value exactly equal to a threshold, or missing timestamps in the fraction stage.

This is one block and one output year. It does not validate the full mesh.

## Extraction strategy

Use node blocks of **5036, aligned to the source chunks** (`start = k * 5036`, k = 0-282). Blocks of 1000, as in the README, would decompress each chunk about five or six times. The config's `node_chunk: 10000` is also misaligned, though only the legacy `daily` command uses it.

| Step | Measured | Full-mesh estimate |
|---|---|---|
| Read one Hs column, 45 years | 66 s | |
| Quantiles, 1259 nodes, full period | 6.4 s | |
| Thresholds, optimised | about 2 min per column (estimate) | about 9-10 core-hours |
| Fractions, one column-year | 6 s CPU, 40 s elapsed, 2.2 GB | 21 core-hours CPU, up to 140 hours elapsed if serial |
| Daily output, one column-year | 2.7 MB | about 35 GB |

These were timed on a busy login node, so treat them as order-of-magnitude until repeated in one PBS job. Elapsed time is dominated by I/O; run several columns per job.

One file per block and year would produce about 12,700 daily and 12,700 monthly files. Merge them into one file per year, and archive from scratch to `/g/data`. Stages should also write to a temporary name and rename, as legacy `daily` already does: at present an interrupted job leaves a partial file that blocks the rerun.

## Environment

No virtual environment needs to be built. The shared one has every dependency, and the unit tests pass in it (Python 3.12.13, xarray 2026.1.0):

```bash
module use /g/data/xp65/public/modules
module load conda/analysis3-26.11
export PYTHONPATH=$PWD/src
```

The repository's `.venv` is Python 3.6.8 and unusable; the project needs 3.10 or later. The end-to-end run used a separate temporary environment with xarray 2026.12.0.

## Housekeeping

- Remove or quarantine the legacy `daily` and `metrics` commands, `core.py`, `test_core.py`, `daily.pbs` and `monthly.pbs`. `monthly.pbs` runs the superseded `metrics` command, so it is easy to submit by mistake.
- `config/.hindcast.yaml.swp` is tracked in git. Remove it and ignore `*.swp`.
- `hs_manifest.csv` and `monthly-fractions.pbs` are not yet committed.
- README: step 1 names the deleted `hindcast_manifest.csv`, and line 87 wrongly says baseline years are not checked (`cli.py:72` checks them).
- `.claude/agents/scientific-reviewer.md` still asks for spell-membership review.

## Suggested order and model choice

1. Sonnet: items 1-4, manifests and the missing tests.
2. Sonnet: rewrite the threshold stage and add coverage counts, aligned blocks and safe writes.
3. Opus: review that change against an independent calculation.
4. With your approval: one PBS benchmark on a single 5036-node column.
5. With your approval: full run, then merge and archive.
