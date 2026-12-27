# Carbon Meter v0.3 draft: what changed from v0.2

The plan is in PLAN.md beside this file.

This folder holds only the files that change. Everything else (plugin.json, marketplace.json,
commands/footprint.md, README.md, METHODOLOGY.md) stays as in v0.2 in the datacenter-tracking
channel's `datacenter-tracker/carbon-meter-plugin/`.

## Changed files

- `plugins/carbon-meter/scripts/sources.json`: new `baseline` block. Default `US_GHG`, 17.5 t CO2e
  per person per year (U.S., 2024, Our World in Data from Jones et al. 2025.1), which matches the
  plugin's CO2e output. Option `US_CO2`, 14.5 t CO2 (U.S., 2025, Global Carbon Budget), labeled as
  CO2 only. Day = annual / 365.
- `plugins/carbon-meter/scripts/meter.py`:
  - share of one day of the baseline, floor and ceiling, in the report and the per-turn message;
  - cache-read share of all tokens shown in the Measured section;
  - thinking tokens counted from `usage.output_tokens_details.thinking_tokens` when the transcript
    has it (they are already inside `output_tokens`; this only shows the split);
  - rows gain a sixth column; v0.2 rows still read correctly;
  - the per-turn message prints only on `Stop`, not on `SubagentStop` or `SessionEnd`.
- `plugins/carbon-meter/commands/history.md` (new) and `meter.py history [days|all]`: one line per
  local day with responses, tokens, CO2e floor to ceiling and share of that day, then totals.
  Rows gain a seventh column, the response's first timestamp.
- `plugins/carbon-meter/hooks/hooks.json`: `SubagentStop` and `SessionEnd` also run `record`, so the
  last turn is caught even though the transcript is written asynchronously. SessionEnd timeout 2 s
  (Claude Code gives SessionEnd hooks a shared 1.5 s budget).

## Still to do before merging

- Add a `baseline` setting (`US_GHG` | `US_CO2`) to plugin.json's user config, next to grid region.
- Add a section to METHODOLOGY.md for the baseline and the share-of-day arithmetic:
  share % = CO2e g / (t per year x 1,000,000 / 365) x 100.
- Run inside a live Claude Code session once and confirm the transcript layout, the subagent
  transcript path, whether `output_tokens_details` appears in transcripts, and the SessionEnd timing.

## Tested here (synthetic transcript, the v0.2 worked example plus a thinking count)

- 4 responses, 3 covered; floor 2.989 Wh, ceiling 9.635 Wh; CO2e 1.05 g and 3.37 g at 349.67 g/kWh.
- Share of a day: 0.0022% to 0.0070% of 47,945 g CO2e (US_GHG); 0.0026% to 0.0085% of 39,726 g CO2 (US_CO2).
- Duplicate streaming lines counted once, malformed line skipped, bad hook input exits 0.
