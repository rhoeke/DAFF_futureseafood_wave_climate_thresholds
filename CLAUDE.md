# Wave climate analysis: authoritative scientific specification
Project location: /g/data/v95/hoe01e/wave-climate-analysis. Do not redo repository copying.
- Inputs: yearly hourly Hs and Tp NetCDF files, by variable, on a common node/time grid.
- Depth mask: calculate metrics and thresholds only at nodes with static depth > 1 m (CCHaPS fx/depth file, positive down, below mean sea level). At all other nodes, including depth exactly 1 m, every metric and threshold is NaN. The zero replacement below applies only at nodes deeper than 1 m.
- No daily-maximum intermediate is required for this workflow.
- P10/P90: node-specific, month-independent quantiles of HOURLY Hs for full hindcast (fixed as 1981-2025; stop if a year is missing) and 2001-2020 inclusive. Replace NaN/CF missing values with zero before percentile calculation. Include thresholds in daily/monthly outputs.
- Final DAILY output: fractions of a 24-hour day satisfying hourly Hs > 1.1, 1.5, 2.5, 4, 7 m; (Tp > 11 s AND Hs > 1 m); (Tp > 14 s AND Hs > 0.5 m); Hs < P10; Hs > P90 (both baseline versions).
- Final MONTHLY output: sum of respective daily fractions for each month/node, units equivalent 24-hour days.
- Strict inequalities. Replace NaN/CF missing model values with zero. A complete calendar day has 24 hourly time steps; missing timestamps must be flagged, not imputed.
- Both percentile thresholds and daily fractions are derived from hourly Hs.
- Never process full dataset on login nodes. First inspect real source metadata and benchmark a small node block. Do not submit PBS jobs without approval.
- Existing older spell/rough/high metric code is legacy and not part of final scientific outputs; do not use old `metrics` command for production.
- Opus: scientific architecture/review; Sonnet: implementation; Copilot: targeted edits and independent review.
