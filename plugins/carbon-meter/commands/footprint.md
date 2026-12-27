---
description: Show measured token counts, an estimated and a benchmark-sourced CO2e, energy and water, and their share of an average person's day
argument-hint: "[session|today|week|all] [full]"
allowed-tools: Bash(python3:*)
---
Run this command and show its output to the user exactly as printed, in a code block, with no commentary unless they ask a question:

`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/meter.py" report $ARGUMENTS`
