import { expect, test } from 'claude-code/testing'

const LINE = "CO2e this session 0-4.2 g (0-0.0087% of a person's day) · today 0.3-5.2 g (0.00069-0.011%)"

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
