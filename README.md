# Carbon Meter

A Claude Code plugin that counts the tokens your sessions use and turns them into a benchmark-based
estimate of energy, CO2e and water, shown as a share of one day of an average U.S. person's
greenhouse gas footprint. Every number has a named source; anything without one is reported as
not converted rather than guessed.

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

- **Status line**: `CO2e this session 0-4.2 g (0-0.0087% of a person's day) · today 0.3-5.2 g (0.00069-0.011%)`, refreshed when a session starts
  and after each response.
- **`/carbon-meter:footprint [session|today|week|all] [full]`**: a short summary of responses,
  output tokens, CO2e, energy and water. Add `full` for the token breakdown, what was not
  converted, and every source.
- **`/carbon-meter:history [days|all]`**: one line per day (last 30 days by default).

Every figure is a floor-to-ceiling range: each response is placed between two of the benchmark's
published prompt sizes.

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

## What the estimate leaves out

The energy figures come from a third-party benchmark of older Claude models (Jegham et al. 2025,
arXiv:2505.09598); no published benchmark covers Claude 4 or 5 models. Responses larger than the
benchmark's largest prompt (10,000 tokens in / 1,500 out) and all cache-read tokens have no
published figure, so they are listed as not converted and left out of the CO2e range. The real
footprint is therefore higher than the range shown. Scope is inference only: training, hardware,
networking and your own computer are not included.

The full method, with every figure, formula and a worked example, is in
[`plugins/carbon-meter/METHODOLOGY.md`](plugins/carbon-meter/METHODOLOGY.md).

## Settings

Run `claude plugin configure carbon-meter` to set:

| Setting | Default | What it does |
|---|---|---|
| `grid_region` | `US` | eGRID2023 subregion code (e.g. `CAMX`, `ERCT`, `NYCW`) for grid carbon intensity |
| `grid_g_per_kwh_custom` | empty | Your own g CO2e/kWh; overrides the region when above 0 |
| `baseline` | `US_GHG` | `US_GHG` (17.5 t CO2e/yr) or `US_CO2` (14.5 t CO2 only, reads high) |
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
