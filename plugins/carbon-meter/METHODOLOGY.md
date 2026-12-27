# Carbon Meter methodology (v0.3.1)

Carbon Meter measures token counts and converts them with published figures only. Every number
it uses is in `scripts/sources.json` with its citation; anything without a published figure is
reported as not converted rather than estimated. Scope is inference only: model training,
hardware manufacture, networking and your own computer are not included.

## 1. What is measured

Claude Code writes a log for each session to `~/.claude/projects/<project>/<session id>.jsonl`,
and one per subagent to `<session id>/subagents/agent-*.jsonl`. Each API response appears as an
`assistant` record whose `message.usage` holds four counters:

| Counter | Meaning |
|---|---|
| `input_tokens` | Input not read from or written to the prompt cache |
| `cache_creation_input_tokens` | Input written to the prompt cache |
| `cache_read_input_tokens` | Input read from the prompt cache |
| `output_tokens` | Output, thinking included |

When the log has `usage.output_tokens_details.thinking_tokens`, the thinking part of the output
is shown separately. It is already inside `output_tokens` and is not added again.

Counting rules:

- **Once per response.** A streamed response can be written on several lines with the same
  `message.id`; the largest value of each counter is kept.
- **Once across logs.** Resuming or forking a session can copy earlier responses into a new log.
  Each message id is counted once, in the session where it first appeared (by the session's
  first timestamp).
- **All logs on disk.** Reports read every session log, so sessions from before the plugin was
  installed are counted. Claude Code deletes logs after `cleanupPeriodDays` (30 by default). The
  plugin's `Stop`, `SubagentStop` and `SessionEnd` hooks save each session's counts in the
  plugin's data folder, which keeps that session after its log is deleted.
- **Dates.** Each response is dated by its first timestamp, in your local time zone.

No prompt or response text is stored, and the script makes no network calls.

## 2. Energy

Source: Jegham et al. (2025), *How Hungry is AI? Benchmarking Energy, Water, and Carbon Footprint
of LLM Inference*, arXiv:2505.09598v6, Table 4. These are third-party estimates per query, built
from public latency and throughput data and assumed hardware (DGX H100/H200 on AWS). They include
AWS's PUE of 1.14. They are not measurements by Anthropic, and no published benchmark covers
Claude 4 or 5 models.

Published prompt classes and Wh per query:

| Reference row | short (100 in / 300 out) | medium (1,000 / 1,000) | long (10,000 / 1,500) |
|---|---|---|---|
| Claude-3.7 Sonnet | 0.95 | 2.989 | 5.671 |
| Claude-3.5 Haiku | 0.975 | 4.464 | 8.01 |

A model whose id contains `haiku` uses the Claude-3.5 Haiku row; every other model uses
Claude-3.7 Sonnet, the newest Claude model the paper benchmarks.

Each response is placed between two classes, using **processed input** = `input_tokens` +
`cache_creation_input_tokens`, and `output_tokens`:

- **Ceiling**: the smallest class at least as large as the response in both input and output.
- **Floor**: the largest class no larger than the response in both (0 Wh if the response is
  smaller than every class).

The benchmark-equivalent energy of the response lies between the two. A session's floor and
ceiling are the sums over its responses.

**Not converted:**

- Responses larger than the long class (more than 10,000 processed input or 1,500 output tokens).
- All `cache_read_input_tokens`, for which no published per-token figure exists.

Both are counted and reported under "not converted". They are left out of every energy, CO2e,
water and share figure, so those figures are lower than the real footprint.

## 3. CO2e

    g CO2e = kWh × grid intensity (g CO2e/kWh)

Grid intensity comes from US EPA eGRID2023 (data year 2023, Revision 2, June 12, 2025), Summary
Tables, Table 1, total output emission rate, CO2e in lb/MWh:

    g CO2e/kWh = lb/MWh × 453.59237 g/lb ÷ 1,000 kWh/MWh

The default is the U.S. average, 770.9 lb/MWh = 349.7 g CO2e/kWh. The `grid_region` setting picks
any eGRID subregion (for example `CAMX`, 430.0 lb/MWh = 195.0 g/kWh). The
`grid_g_per_kwh_custom` setting, when above 0, uses your own value instead.

## 4. Water

Source: Jegham et al. 2025, Table 1 (AWS row) and Equation 4:

    water L = (kWh ÷ PUE) × WUE on-site + kWh × WUE off-site

with PUE 1.14, on-site WUE 0.18 L/kWh and off-site WUE 5.11 L/kWh.

## 5. Share of a person's day

The CO2e range is also shown as a share of one day of an average person's footprint:

    g per day = t per person per year × 1,000,000 g/t ÷ 365
    share %   = g CO2e ÷ g per day × 100

| `baseline` | Annual value | Per day | Source |
|---|---|---|---|
| `US_GHG` (default) | 17.5 t CO2e, all greenhouse gases incl. land use, GWP100 (AR6), 2024 | 47,945 g CO2e | Our World in Data, United States profile, from Jones et al. (2025), *National contributions to climate change* 2025.1 |
| `US_CO2` | 14.5 t CO2, fossil fuels and industry only, 2025 | 39,726 g CO2 | Our World in Data, United States profile, from the Global Carbon Budget (2026) |

`US_GHG` matches the plugin's CO2e output. `US_CO2` counts CO2 only, so the share it gives reads
high; reports say so when it is selected.

Shares are shown with two significant figures and are never rounded down to 0% when non-zero.
Because they leave out everything not converted, they are a floor on your real share.

## 6. Worked example

Three responses from a Claude Opus model, U.S. average grid, `US_GHG` baseline:

| Response | Processed input / output | Floor | Ceiling |
|---|---|---|---|
| A | 50 / 100 | 0 Wh (below short) | 0.95 Wh (short) |
| B | 1,000 / 1,000 (plus 9,999 cache reads) | 2.989 Wh (medium) | 2.989 Wh (medium) |
| C | 20,000 / 100 | not converted | not converted |

- Energy: 2.989 to 3.939 Wh.
- CO2e: 0.002989 kWh × 349.67 = 1.05 g, to 0.003939 kWh × 349.67 = 1.38 g.
- Water: 0.016 to 0.021 L.
- Share of a day: 1.05 ÷ 47,945 × 100 = 0.0022%, to 1.38 ÷ 47,945 × 100 = 0.0029%.
- Not converted: 1 response, and 9,999 cache-read tokens.

`tests/test_meter.py` in the repository checks this example.
