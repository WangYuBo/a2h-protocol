import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { sandbox } from './scenario.ts'
import { now, read } from '../../implementations/local.ts'
import * as R from '../../implementations/recruiter/engine.ts'
import * as C from '../../implementations/candidate/engine.ts'

type Challenge = { line: number; patch: Partial<C.Body>; valid: boolean; why: string }

test('双方各留五例，再签名后由三个校验器交叉判断', () => {
  const { r, c, f, mock, dispose } = sandbox()
  try {
    r('start', 'one')
    c('respond', 'one', 'three')
    mock('recruiter', 'three', 'budget')
    r('release', 'three', 'budget', 'six')
    mock('candidate', 'six', 'ask')
    c('release', 'six', 'ask', 'eight')
    r('close', 'eight', 'nine')
    const keys = JSON.parse(read(f('candidate/trust.json')))
    const rows = C.verify(read(f('nine')), keys, now())
    const logs: string[] = []
    const expected: boolean[] = []
    for (const name of ['codex', 'deepseek']) {
      const cases: Challenge[] = JSON.parse(
        readFileSync(new URL('./' + name + '.json', import.meta.url), 'utf8'),
      )
      assert.equal(cases.length, 5)
      for (const { line, patch, valid, why } of cases) {
        let prev = '-'
        const log = rows
          .map((row, i) => {
            const b = { ...row, prev, ...(i === line - 1 ? patch : {}) }
            const signer = b.from + (b.data.decision === 'grant' ? '-approval' : '')
            const engine = b.from === 'recruiter' ? R : C
            const signed = engine.signBody(b, read(f(signer + '/secret.pem')))
            prev = createHash('sha256').update(signed).digest('hex')
            return signed + '\n'
          })
          .join('')
        for (const api of [R, C]) {
          const check = () => api.verify(log, keys, now())
          if (valid) assert.doesNotThrow(check, why)
          else assert.throws(check, why)
        }
        logs.push(log)
        expected.push(valid)
      }
    }
    const witness = spawnSync(
      'uv',
      [
        'run',
        '--offline',
        '--frozen',
        'python',
        '-c',
        [
          'import json,sys',
          'from a2h.m1_verify import verify_m1',
          'logs,keys=json.load(sys.stdin)',
          'for log in logs:',
          '    try: verify_m1(log.encode(),json.dumps(keys).encode(),"payments-01")',
          '    except ValueError: print("reject")',
          '    else: print("accept")',
        ].join('\n'),
      ],
      { input: JSON.stringify([logs, keys]), encoding: 'utf8' },
    )
    assert.equal(witness.status, 0, witness.stderr)
    assert.deepEqual(
      witness.stdout.trim().split('\n'),
      expected.map((ok) => (ok ? 'accept' : 'reject')),
    )
  } finally {
    dispose()
  }
})
