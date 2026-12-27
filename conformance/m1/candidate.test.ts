import { test } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { spawnSync } from 'node:child_process'
import { sandbox } from './scenario.ts'
import * as C from '../../implementations/candidate/engine.ts'
import * as R from '../../implementations/recruiter/engine.ts'
import { now, read, save } from '../../implementations/local.ts'

test('终端闭区间比较，边界相等可继续', () => {
  for (const api of [R, C]) {
    assert(api.overlaps({ min: 10, max: 20 }, { min: 20, max: 21 }))
    assert(!api.overlaps({ min: 10, max: 19 }, { min: 20, max: 21 }))
  }
})

test('two CLIs, two independent issuers, Python witness and adversarial edits', () => {
  const { f, c, r, mock, run, dispose } = sandbox()
  try {
    r('start', 'one')
    c('respond', 'one', 'three')
    mock('recruiter', 'three', 'budget')
    r('release', 'three', 'budget', 'six')
    assert.equal(c('review', 'six').salaryOverlap, true)
    mock('candidate', 'six', 'expectation')
    c('release', 'six', 'expectation', 'eight')
    assert.equal(r('review', 'eight').salaryOverlap, true)
    r('close', 'eight', 'nine')
    assert.deepEqual(r('verify', 'nine'), c('verify', 'nine'))
    assert.equal(c('review', 'nine').status, 'closed')
    const trust = JSON.parse(read(f('candidate/trust.json')))
    const log = read(f('nine'))
    const lines = log.trimEnd().split('\n')
    const rows = C.verify(log, trust, now())
    const witness = (name: string) =>
      spawnSync(
        'uv',
        [
          'run',
          '--offline',
          '--frozen',
          'a2h',
          'verify-m1',
          f(name),
          '--trust',
          f('candidate/trust.json'),
          '--job',
          'payments-01',
        ],
        { encoding: 'utf8' },
      )
    const verified = witness('nine')
    assert.equal(verified.status, 0, verified.stderr)
    assert.deepEqual(JSON.parse(verified.stdout), { ok: true, lines: 9, approvals: 2, closed: true })
    // Re-sign an otherwise intact, terminal evidence step to distinguish
    // invalid authorization from mere transport corruption.
    const last = (data: object, pem = 'candidate/secret.pem') =>
      lines.slice(0, 7).join('\n') + '\n' + C.signBody({ ...rows[7], data }, read(f(pem))) + '\n'
    const cases = [
      log.replace('"onsite":2', '"onsite":1'),
      log.replace('a2h/0.2-m1', 'a2h/0.1'),
      log.replace('"decision":"grant"', '"decision":"grant","decision":"grant"'),
      log.replace('"human"', '"policy"'),
      log.replace('"at":', '"ignored":1,"at":'),
      log.replace('"sig":', '"other":'),
      last({ ...rows[7].data, email: 'canary@example.test' }),
      last({ ...rows[7].data, min: 2 }),
      last(rows[7].data, 'candidate-approval/secret.pem'),
      lines.slice(0, 6).join('\n') +
        '\n' +
        C.signBody(rows[6], read(f('candidate/secret.pem'))) +
        '\n' +
        lines[7] +
        '\n',
    ]
    for (const [index, bad] of cases.entries()) {
      for (const api of [R, C]) assert.throws(() => api.verify(bad, trust, now()), 'case ' + index)
    }
    save(f('bad'), cases[6])
    assert.equal(witness('bad').status, 1)
    for (const api of [R, C]) {
      assert.throws(() => api.verify(log, { ...trust, candidate: trust.recruiter }, now()))
      assert.throws(() => api.verify(log, trust, rows[0].at - 1))
      assert.equal(api.verify(log, trust, rows[0].exp).length, 9)
    }
    for (const name of ['one', 'six', 'eight']) {
      assert.notEqual(run('candidate', 'review', f(name)).status, 0)
    }
    assert.notEqual(run('candidate', 'release', f('six'), f('expectation'), f('again')).status, 0)
    assert(!existsSync(f('again')))
  } finally {
    dispose()
  }
})

test('审批后改价、替换审批回执、绕过审批、非交互审批均不产生交付文件', () => {
  const { f, c, r, change, mock, run, dispose } = sandbox()
  try {
    r('start', 'one')
    c('respond', 'one', 'three')
    const signer = spawnSync(
      process.execPath,
      [
        'implementations/approve.ts',
        'recruiter',
        f('recruiter'),
        f('three'),
        f('recruiter-approval'),
        f('forged'),
      ],
      { input: 'APPROVE\n' },
    )
    assert.notEqual(signer.status, 0)
    assert(!existsSync(f('forged')))
    mock('recruiter', 'three', 'approved')
    save(f('fake'), read(f('approved')).replace('450000', '460000'))
    change('recruiter', { min: 460000 })
    for (const name of ['approved', 'fake', 'missing']) {
      const attempt = run('recruiter', 'release', f('three'), f(name), f('out'))
      assert.notEqual(attempt.status, 0)
      assert(!existsSync(f('out')))
      assert(!/450000|460000|650000/.test(attempt.stderr + attempt.stdout))
    }
    r('deny', 'three', 'denied')
    assert.equal(c('review', 'denied').status, 'closed')
    assert(!read(f('denied')).includes('460000'))
  } finally {
    dispose()
  }
})

test('到岗不符立即拒绝，无薪资、联系方式、密钥', () => {
  const { change, f, r, c, run, dispose } = sandbox()
  try {
    change('candidate', { onsite: 0 })
    r('start', 'one')
    assert.equal(c('review', 'one').next, 'respond')
    assert.notEqual(run('candidate', 'close', f('one'), f('too-soon')).status, 0)
    assert(!existsSync(f('too-soon')))
    c('respond', 'one', 'two')
    assert.equal(r('review', 'two').status, 'closed')
    assert.doesNotMatch(readFileSync(f('two'), 'utf8'), /compensation|@|PRIVATE KEY|"min"|"max"/)
  } finally {
    dispose()
  }
})

test('企业先报价，求职方不匹配禁止回传底价，即使存在签名', () => {
  const { change, f, r, c, run, mock, dispose } = sandbox()
  try {
    change('candidate', { min: 687123 })
    r('start', 'one')
    c('respond', 'one', 'three')
    mock('recruiter', 'three', 'grant')
    r('release', 'three', 'grant', 'six')
    assert.equal(c('review', 'six').next, 'close')
    mock('candidate', 'six', 'unused')
    assert.notEqual(run('candidate', 'release', f('six'), f('unused'), f('eight')).status, 0)
    assert(!existsSync(f('eight')))
    c('close', 'six', 'end')
    assert.equal(r('review', 'end').status, 'closed')
    assert(!read(f('end')).includes('687123'))
  } finally {
    dispose()
  }
})

test('审批绑定此前会话，不能移用另一会话的有效签名或重复交付', () => {
  const a = sandbox(),
    b = sandbox()
  try {
    for (const s of [a, b]) {
      s.r('start', 'one')
      s.c('respond', 'one', 'three')
      s.mock('recruiter', 'three', 'approved')
    }
    const result = a.run('recruiter', 'release', a.f('three'), b.f('approved'), a.f('leak'))
    assert.notEqual(result.status, 0)
    assert(!existsSync(a.f('leak')))
    a.r('release', 'three', 'approved', 'six')
    assert.notEqual(a.run('recruiter', 'release', a.f('three'), a.f('approved'), a.f('again')).status, 0)
    assert(!existsSync(a.f('again')))
    a.c('deny', 'six', 'denied')
    assert.equal(a.r('review', 'denied').status, 'closed')
    assert.doesNotMatch(read(a.f('denied')), /720000|600000/)
    assert.notEqual(b.run('candidate', 'verify', a.f('denied')).status, 0)
  } finally {
    a.dispose()
    b.dispose()
  }
})

test('同一签名者换会话、字段超集、跨角色密钥、时间倒序、非法期限均被拒绝', () => {
  const { f, c, r, dispose } = sandbox()
  try {
    r('start', 'one')
    c('respond', 'one', 'three')
    const trust = JSON.parse(read(f('candidate/trust.json')))
    const rows = C.verify(read(f('three')), trust, now())
    const pem = read(f('candidate/secret.pem'))
    const at = rows[0].at
    const variants = [
      { session: 'a'.repeat(32) },
      { from: 'recruiter', to: 'candidate' },
      { at: at - 1 },
      { exp: at + 86401 },
      { id: rows[0].id },
      { data: { ...rows[2].data, scope: 'compensation.*' } },
      { data: { ...rows[2].data, field: 'contact.email' } },
    ]
    for (const patch of variants) {
      const log =
        read(f('three')).split('\n').slice(0, 2).join('\n') +
        '\n' +
        C.signBody({ ...rows[2], ...patch }, pem) +
        '\n'
      for (const engine of [C, R]) assert.throws(() => engine.verify(log, trust, now()))
    }
  } finally {
    dispose()
  }
})
