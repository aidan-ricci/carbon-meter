# Carbon Meter v0.3 plan (December 27, 2026; status updated for v0.3.1)

Carbon Meter v0.3 shows your Claude Code usage as a share of one day of an average U.S. person's
greenhouse gas footprint, and adds a day-by-day history report. It keeps v0.2's rule: every number
has a named source, and anything without one is shown as not converted.

## Goal

For any period, answer: "My Claude Code inference today equals X% of one day of an average person's
footprint." Inference only; training, hardware, network and your own computer stay out of scope.

## 1. Starting figures, checked

| Figure | Verdict | Used in v0.3 |
|---|---|---|
| 16 tons per person per year (14,512 kg, 40 kg/day) | The Nature Conservancy states "16 tons" with no source, year or unit; 14,512 kg implies short tons. | Replaced by 17.5 t CO2e per U.S. person per year (2024), Our World in Data from Jones et al. 2025.1, all greenhouse gases incl. land use = 47,945 g CO2e per day. CO2-only option: 14.5 t (2025, Global Carbon Budget) = 39,726 g per day, labeled as reading high. |
| 190 g CO2 per 1M input tokens | No source found. | Not used. |
| 1,140 g CO2 per 1M output tokens | No source found. | Not used. |
| 70% less for Claude Code | No source found; Anthropic's pricing page has no 70% figure, and a price is not energy. | Not used. |
| 500 to 1,500 tokens per quick question | No source found. | Not needed: every request is measured. |
| 5 to 50,000 tokens for coding, RAG and thinking | No source found. | Not needed: every request is measured. |
| Inference cost only | Holds. | Kept as the scope. |
| 1/100th | Dropped (your answer, Dec 27): the report shows only the share of a day. | Not used. |

## 2. Data capture

- Hooks: `Stop`, `SubagentStop` and `SessionEnd` run `meter.py record`. No hook receives token
  counts, so `record` reads the session transcript at `transcript_path` plus subagent transcripts.
  The transcript is written asynchronously and can lag, so each pass re-reads the whole file and
  `SessionEnd` catches the last turn (Claude Code docs, hooks reference).
- Per API response it stores the model id, `input_tokens`, `cache_creation_input_tokens`,
  `cache_read_input_tokens`, `output_tokens`, the thinking part of output when the transcript
  reports `output_tokens_details.thinking_tokens`, and the response's first timestamp. No prompt or
  response text, and no network calls.
- Optional cross-check: Claude Code's OpenTelemetry `claude_code.api_request` events carry the same
  four counters per request (Claude Code docs, monitoring usage).

## 3. Conversion (unchanged from v0.2)

1. Processed input = uncached input + cache writes; output = output tokens (thinking included, per
   Anthropic's thinking pricing docs).
2. Floor and ceiling Wh by bracketing each response between Jegham et al. 2025 (arXiv:2505.09598v6)
   Table 4 sizes: 100/300, 1,000/1,000, 10,000/1,500 tokens. Claude 3.7 Sonnet row, or 3.5 Haiku for
   Haiku models.
3. g CO2e = kWh x eGRID2023 rate (U.S. default 349.7 g/kWh; any subregion or your own value).
4. Share of a day (%) = g CO2e / (17.5 x 1,000,000 / 365) x 100, shown as a floor-to-ceiling range
   with two significant figures, never rounded to 0%.

Not converted, and always shown next to the share: cache-read tokens (no published Claude figure)
and responses above 10,000 processed input or 1,500 output tokens. The real share is higher than the
range shown.

## 4. Commands

- `/carbon-meter:footprint [session|today|week|all]`: measured tokens, energy, CO2e, water, share of
  a day, what was not converted, and sources.
- `/carbon-meter:history [days|all]` (new): one line per day, newest first, for the last 30 days by
  default: responses, output tokens, cache-read tokens, CO2e floor to ceiling, share of that day, and
  responses not converted. Ends with totals and the average active day. Days are local calendar days
  by each response's timestamp; v0.2 rows, which have none, fall on their session's last day.

Example from the test data:

```
Day        Responses   Output tok Cache-read tok  CO2e floor-ceiling          Share of day Not conv.
2026-12-26         4        1,930        100,000         1.0 g-3.4 g        0.0022%-0.007%         1
2026-12-20         2        1,100         50,000         0.3 g-2.1 g      0.00069%-0.0044%         0
```

## 5. Build steps

1. Done: `sources.json` baseline block; share-of-a-day line in the report and per-turn message;
   cache-read share; thinking split; per-response timestamps; `history` subcommand and
   `/carbon-meter:history`; `SubagentStop` and `SessionEnd` hooks.
2. Done: `baseline` setting (`US_GHG` | `US_CO2`) in `plugin.json` user config, next to grid region.
3. Done: `METHODOLOGY.md` in the plugin folder, with the baseline and share-of-day arithmetic.
4. Done (Dec 27, live run with Claude Code 2.1.358): transcript layout as expected; subagent logs at
   `<session id>/subagents/agent-*.jsonl`; `output_tokens_details.thinking_tokens` present;
   `Stop` and `SubagentStop` hooks ran in about 0.1 s each.
5. Optional: compare a day's totals with OpenTelemetry `api_request` events.

v0.4.0: the ceiling brackets by full context (cache reads included) and the floor by fresh input;
responses over 10,000 tokens of context are outside the range, and every report shows coverage
(share of output in range). An extrapolated estimate covers every response (per-token line through
the benchmark, cache reads at `cache_read_factor`, default 0.1), labeled as not a published figure.

Added after the draft (v0.3.1): reports read every session log on disk, not only hook-recorded
sessions, with each message id counted once across logs; a short default report (`full` for
detail); a status line showing this session's and today's CO2e and share of a day.

## 6. Tested (synthetic transcripts)

- v0.2 worked example: floor 2.989 Wh, ceiling 9.635 Wh; 1.05 g to 3.37 g CO2e; 0.0022% to 0.0070%
  of a day.
- History across three days, including a v0.2-format session; per-day values checked by hand.
- Duplicate streaming lines counted once, malformed lines skipped, bad hook input exits 0.

## Sources

- The Nature Conservancy, carbon footprint calculator: https://www.nature.org/en-us/get-involved/how-to-help/carbon-footprint-calculator/
- Our World in Data, United States CO2 and greenhouse gas profile: https://ourworldindata.org/co2/country/united-states
- Jegham et al. 2025, arXiv:2505.09598v6: https://arxiv.org/abs/2505.09598v6
- US EPA eGRID2023 Summary Tables, Revision 2: https://www.epa.gov/system/files/documents/2025-06/summary_tables_rev2.pdf
- Claude Code docs, hooks reference: https://code.claude.com/docs/en/hooks
- Claude Code docs, status line: https://code.claude.com/docs/en/statusline
- Claude Code docs, monitoring usage: https://code.claude.com/docs/en/monitoring-usage
- Claude API docs, thinking pricing: https://platform.claude.com/docs/en/build-with-claude/thinking/pricing
- Claude API docs, pricing: https://platform.claude.com/docs/en/about-claude/pricing
- Full research write-up: https://claude.ai/artifact/4sKe7haLPURe1TfxjsMFhr
