import type { EngineInterface, PluginOptions, Register } from 'claude-code'

// Keeps this session's and today's CO2e in the status line, refreshed after each turn.
// Slash commands and modules get no CLAUDE_PLUGIN_OPTION_* variables, so pass the settings along.
async function refresh($: EngineInterface, options: PluginOptions) {
  const env: Record<string, string> = {}
  for (const [key, value] of Object.entries(options)) {
    if (value !== undefined && value !== null) env[`CLAUDE_PLUGIN_OPTION_${key.toUpperCase()}`] = String(value)
  }
  const sid = await $.session.id()
  const { exitCode, stdout } = await $.process.run(
    ['python3', `${$.plugin.root}/scripts/meter.py`, 'statusline', sid],
    { env },
  )
  $.ui.status(exitCode === 0 && stdout.trim() ? stdout.trim() : undefined)
}

export const register: Register = (on, options) => {
  on('session.start', async ($, e, next) => {
    const result = await next(e)
    await refresh($, options)
    return result
  })

  on('turn.complete', async ($, e, next) => {
    const result = await next(e)
    await refresh($, options)
    return result
  })
}
