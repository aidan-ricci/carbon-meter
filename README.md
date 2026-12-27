# Carbon Meter

A Claude Code plugin that counts the tokens your sessions use and turns them into energy, CO2e
and water, shown as a share of one day of an average U.S. person's greenhouse gas footprint.

It gives two figures, always labeled apart:

- a **benchmark range** from published figures only, for the responses the benchmark covers, with
  the share of your output it covers;
- an **estimate** for every response, extrapolated from the same benchmark. It is not a published
  figure and can be turned off.

## Install

In Claude Code:

```
/plugin marketplace add <this repo: a local path, or owner/repo on GitHub>
/plugin install carbon-meter@carbon-meter
```

Restart Claude Code afterwards. To try it for one session without installing:

```
claude --plugin-dir path/to/carbon-meter/plugins/carbon-meter
```

Requires `python3` on your PATH. The script makes no network calls and stores no prompt or
response text.

## What you get

- **Status line**, refreshed when a session starts and after each response:
  `CO2e ~166 g session (0.35% of a person's day) · ~545 g today (1.1%) · est., 0% benchmarked`.
  "0% benchmarked" means none of today's output fit the benchmark's range (see below). With the
  estimate turned off, the line shows the benchmark range instead.
- **`/carbon-meter:footprint [session|today|week|all] [full]`**: a short summary with the estimate
  and the benchmark range. Add `full` for the token breakdown, the method and every source.
- **`/carbon-meter:history [days|all]`**: one line per day (last 30 days by default), with
  coverage, the benchmark range and the estimate.

## How history is counted

Carbon Meter reads the session logs Claude Code keeps in `~/.claude/projects/`, the same files
tools like ccusage read, and counts each API response once by its message id. So:

- **Sessions from before you installed the plugin are counted**, as long as their logs are still on
  disk. So are sessions where the plugin was disabled.
- **Logs older than 30 days are usually gone.** Claude Code deletes session logs after
  `cleanupPeriodDays` (30 by default), and nothing can recover those sessions. To keep more
  history from now on, raise it in `~/.claude/settings.json`, for example
  `"cleanupPeriodDays": 365`.
- **Sessions recorded by the plugin outlive their logs.** While installed, the plugin's hooks
  (`Stop`, `SubagentStop`, `SessionEnd`) save each session's token counts to the plugin's data
  folder, so those sessions stay in your history after Claude Code deletes the log.
- **Only this computer is counted.** Sessions run on another machine or in the cloud are not in
  your local logs.

## How confident to be

The token counts are measured and exact. The energy is not: it comes from a third-party benchmark
of older Claude models (Jegham et al. 2025, arXiv:2505.09598), itself an estimate from public
speed data and assumed hardware. No published benchmark covers Claude 4 or 5 models.

- **The benchmark range** covers only responses up to 10,000 tokens of context (cache reads
  included) and 1,500 output tokens. Claude Code sessions usually carry far more context, so the
  range often covers little or none of your usage, and reports say how much. What it covers is
  sourced; what it leaves out makes it an understatement.
- **The estimate** covers every response by extending the benchmark along a per-token line, with
  cache reads at 10% of a fresh input token (`cache_read_factor`). Neither step has a published
  source. Long sessions are mostly cache reads, so the estimate moves a lot with that setting:
  setting it to 1 can multiply the estimate several times. Treat it as an order of magnitude.

Scope is inference only: training, hardware, networking and your own computer are not included.

The full method, with every figure, formula and a worked example, is in
[`plugins/carbon-meter/METHODOLOGY.md`](plugins/carbon-meter/METHODOLOGY.md).

## Settings

Run `claude plugin configure carbon-meter` to set:

| Setting | Default | What it does |
|---|---|---|
| `grid_region` | `US` | eGRID2023 subregion code (e.g. `CAMX`, `ERCT`, `NYCW`) for grid carbon intensity |
| `grid_g_per_kwh_custom` | empty | Your own g CO2e/kWh; overrides the region when above 0 |
| `baseline` | `US_GHG` | `US_GHG` (17.5 t CO2e/yr) or `US_CO2` (14.5 t CO2 only, reads high) |
| `show_estimate` | on | Show the extrapolated estimate next to the benchmark range |
| `cache_read_factor` | `0.1` | Energy of a cache-read token as a fraction of a fresh input token (0 to 1), for the estimate |
| `show_each_turn` | off | Print a one-line footprint message after each response |

## Development

Run the tests:

```
python3 -m unittest discover tests            # meter.py: counting, conversion, formatting
claude plugin test plugins/carbon-meter       # the status line module
claude plugin validate plugins/carbon-meter
```

**Releasing an update:** Claude Code keeps installed plugins by version, so a change reaches
people who already installed it only when the version goes up. Bump `version` in both
`plugins/carbon-meter/.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`, commit,
and push. Users then run `/plugin marketplace update carbon-meter` and restart Claude Code.

## License

MIT. See [LICENSE](LICENSE).
