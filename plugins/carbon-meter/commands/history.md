---
description: Show your Claude Code usage day by day, with benchmark coverage, the sourced CO2e range and the estimate
argument-hint: "[days|all]"
allowed-tools: Bash(python3:*)
---
Run this command and show its output to the user exactly as printed, in a code block, with no commentary unless they ask a question:

`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/meter.py" history $ARGUMENTS`
