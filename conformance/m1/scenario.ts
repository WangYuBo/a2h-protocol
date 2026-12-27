// Isolated fixtures only. Each front end is a separate process. There is no
// unattended approval option in either real CLI.
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import assert from 'node:assert/strict'
import { read, now, profile, save, type Role } from '../../implementations/local.ts'
import * as R from '../../implementations/recruiter/engine.ts'
import * as C from '../../implementations/candidate/engine.ts'

export function sandbox() {
  const root = mkdtempSync(join(tmpdir(), 'a2h-m1-'))
  const f = (name: string) => join(root, name)
  function run(role: Role, command: string, ...args: string[]) {
    return spawnSync(
      process.execPath,
      ['implementations/' + role + '/cli.ts', command, f(role), ...args],
      {
        encoding: 'utf8',
        timeout: 10000,
      },
    )
  }
  function ok(role: Role, command: string, ...args: string[]) {
    const r = run(role, command, ...args)
    assert.equal(r.status, 0, command + ' ' + r.stderr)
    return JSON.parse(r.stdout)
  }
  const candidate = ok('candidate', 'init', 'examples/m1/candidate.json', f('candidate-approval'))
  const recruiter = ok('recruiter', 'init', 'examples/m1/recruiter.json', f('recruiter-approval'))
  ok('candidate', 'trust', f('recruiter/public.json'), recruiter.fingerprint)
  ok('recruiter', 'trust', f('candidate/public.json'), candidate.fingerprint)
  const r = (cmd: string, ...args: string[]) => ok('recruiter', cmd, ...args.map(f))
  const c = (cmd: string, ...args: string[]) => ok('candidate', cmd, ...args.map(f))
  function mock(role: Role, name: string, receipt: string) {
    const engine = role === 'candidate' ? C : R
    const text = read(f(name))
    const rows = engine.verify(text, JSON.parse(read(f(role + '/trust.json'))), now())
    const { job, min, max } = profile(f(role + '/profile.json'))
    const field = rows.at(-1)!.data.field
    const body = engine.next(
      text,
      'disclosure.respond',
      {
        decision: 'grant',
        field,
        mode: 'human',
        purpose: 'matching',
        min,
        max,
      },
      now(),
      job,
    )
    save(f(receipt), engine.signBody(body, read(f(role + '-approval/secret.pem'))) + '\n')
  }
  function change(role: Role, changes: object) {
    const path = f(role + '/profile.json')
    writeFileSync(path, JSON.stringify({ ...profile(path), ...changes }))
  }
  const dispose = () => rmSync(root, { recursive: true, force: true })
  return { f, c, r, run, mock, change, dispose }
}
