# Carbon Meter methodology (v0.4.0)

Carbon Meter measures token counts and converts them in two ways, always shown separately:

- **Benchmark range** (section 2): published figures only. Every number it uses is in
  `scripts/sources.json` with its citation. It covers only responses that fit the benchmark's
  prompt sizes, and every report shows what share of output tokens that is.
- **Estimate** (section 3): every response, extrapolated from the same benchmark along a fitted
  per-token line, with cache reads at an assumed fraction of fresh input. It is not a published
  figure. Turn it off with the `show_estimate` setting. Scope is inference only: model training,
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

## 2. Benchmark range (energy)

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

Each response is placed between two classes:

- **Ceiling**: the smallest class at least as large as the response's **full context**
  (`input_tokens` + `cache_creation_input_tokens` + `cache_read_input_tokens`) and its
  `output_tokens`. This treats cache reads as if they were processed like fresh input.
- **Floor**: the largest class no larger than the response's **fresh input**
  (`input_tokens` + `cache_creation_input_tokens`) and its output; 0 Wh if the response is smaller
  than every class. This treats cache reads as free.

The benchmark-equivalent energy of the response lies between the two. A session's floor and
ceiling are the sums over its covered responses.

**Outside the range:** a response whose full context is above 10,000 tokens, or whose output is
above 1,500, has no published ceiling and is left out of the range. Claude Code sessions usually
carry far more context than that (often over 100,000 tokens, mostly cache reads), so the range
often covers few responses, or none. Reports show **coverage**: the share of output tokens that
is in covered responses.

## 3. Estimate (extrapolated, not a published figure)

For every response:

    Wh = a × (input_tokens + cache_creation_input_tokens + f × cache_read_input_tokens) + b × output_tokens

- `a` and `b` are the least-squares line through the origin and the three published classes of the
  response's reference row. For Claude-3.7 Sonnet, a = 0.135 Wh and b = 2.88 Wh per 1,000 tokens.
  The line is within 8% of each published Sonnet value; for the Haiku row it is within 3% at medium
  and long and 31% above the short class.
- `f` is the `cache_read_factor` setting, the energy of a cache-read token as a fraction of a fresh
  input token: default 0.1, allowed 0 to 1. No published figure exists. A cache read skips most of
  the work of processing that input again but is not free, and the true value is unknown.
- Context beyond the benchmark's 10,000 tokens is extrapolated along the same line. Real energy
  per token may rise with context length, which the line does not capture.

CO2e, water and share of a day follow from the estimated Wh exactly as for the range (sections 4
to 6). Because cache reads dominate long sessions, the estimate is sensitive to `f`: with long
contexts, raising `f` from 0.1 to 1 can multiply it several times.

## 4. CO2e

    g CO2e = kWh × grid intensity (g CO2e/kWh)

Grid intensity comes from US EPA eGRID2023 (data year 2023, Revision 2, June 12, 2025), Summary
Tables, Table 1, total output emission rate, CO2e in lb/MWh:

    g CO2e/kWh = lb/MWh × 453.59237 g/lb ÷ 1,000 kWh/MWh

The default is the U.S. average, 770.9 lb/MWh = 349.7 g CO2e/kWh. The `grid_region` setting picks
any eGRID subregion (for example `CAMX`, 430.0 lb/MWh = 195.0 g/kWh). The
`grid_g_per_kwh_custom` setting, when above 0, uses your own value instead.

## 5. Water

Source: Jegham et al. 2025, Table 1 (AWS row) and Equation 4:

    water L = (kWh ÷ PUE) × WUE on-site + kWh × WUE off-site

with PUE 1.14, on-site WUE 0.18 L/kWh and off-site WUE 5.11 L/kWh.

## 6. Share of a person's day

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
The range's share leaves out every response outside the range, so it understates your share.

## 7. Worked example

Three responses from a Claude Opus model, U.S. average grid, `US_GHG` baseline, default
`cache_read_factor` 0.1:

| Response | Fresh input / cache reads / output | Floor | Ceiling | Estimate |
|---|---|---|---|---|
| A | 50 / 0 / 100 | 0 Wh (below short) | 0.95 Wh (short) | 0.295 Wh |
| B | 1,000 / 500 / 1,000 | 2.989 Wh (medium, by fresh 1,000) | 5.671 Wh (long, by full 1,500) | 3.020 Wh |
| C | 20,000 / 0 / 100 | outside | outside | 2.992 Wh |

- Range (A and B, 1,100 of 1,200 output tokens, coverage 92%): 2.989 to 6.621 Wh;
  1.05 to 2.32 g CO2e; 0.016 to 0.035 L; 0.0022% to 0.0048% of a day.
- Estimate (all three): 6.306 Wh; 0.006306 kWh × 349.67 = 2.21 g CO2e; 0.033 L; 0.0046% of a day.

`tests/test_meter.py` in the repository checks these numbers.
