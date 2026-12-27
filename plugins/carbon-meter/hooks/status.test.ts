import { expect, test } from 'claude-code/testing'

const LINE = "CO2e ~1.2 g session (0.0025% of a person's day) · ~5.0 g today (0.01%) · est., 40% benchmarked"

test('shows the meter line in the status line when the session starts', async ($, on) => {
  let argv: readonly string[] = []
  let shown: string | undefined = 'unset'
  on('session.id', () => ({ value: 'abc' }))
  on('process.run', (_, e) => {
    argv = e.argv
    return { value: { exitCode: 0, stdout: LINE + '\n', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('ui.status', (_, e) => {
    shown = e.text
    return { value: undefined }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))

  await $.session.start({ cwd: '/tmp', surface: 'terminal', isInteractive: true })

  expect(argv[0]).toBe('python3')
  expect(argv[1]).toMatch(/scripts\/meter\.py$/)
  expect(argv.slice(2)).toEqual(['statusline', 'abc'])
  expect(shown).toBe(LINE)
})

test('clears the status line when meter.py fails', async ($, on) => {
  let shown: string | undefined = 'unset'
  on('session.id', () => ({ value: 'abc' }))
  on('process.run', () => ({ value: { exitCode: 1, stdout: '', stderr: 'boom', isStdoutTruncated: false, isStderrTruncated: false } }))
  on('ui.status', (_, e) => {
    shown = e.text
    return { value: undefined }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))

  await $.session.start({ cwd: '/tmp', surface: 'terminal', isInteractive: true })

  expect(shown).toBe(undefined)
})

test('passes the settings to meter.py', { options: { grid_region: 'CAMX', show_estimate: false } }, async ($, on) => {
  let env: Record<string, string> | undefined
  on('session.id', () => ({ value: 'abc' }))
  on('process.run', (_, e) => {
    env = e.init?.env
    return { value: { exitCode: 0, stdout: LINE, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('ui.status', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))

  await $.session.start({ cwd: '/tmp', surface: 'terminal', isInteractive: true })

  expect(env?.CLAUDE_PLUGIN_OPTION_GRID_REGION).toBe('CAMX')
  expect(env?.CLAUDE_PLUGIN_OPTION_SHOW_ESTIMATE).toBe('false')
  expect(env?.CLAUDE_PLUGIN_OPTION_CACHE_READ_FACTOR).toBe('0.1')
})
