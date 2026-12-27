import type { EngineInterface, Register } from 'claude-code'

// Keeps this session's and today's CO2e range in the status line, refreshed after each turn.
async function refresh($: EngineInterface) {
  const sid = await $.session.id()
  const { exitCode, stdout } = await $.process.run([
    'python3', `${$.plugin.root}/scripts/meter.py`, 'statusline', sid,
  ])
  $.ui.status(exitCode === 0 && stdout.trim() ? stdout.trim() : undefined)
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const result = await next(e)
    await refresh($)
    return result
  })

  on('turn.complete', async ($, e, next) => {
    const result = await next(e)
    await refresh($)
    return result
  })
}
