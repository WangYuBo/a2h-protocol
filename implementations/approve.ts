// The terminal signer uses a separate key. Never hold a lock across human input.
import { createPublicKey } from 'node:crypto'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { requireRequest } from './commands.ts'
import { check, fingerprint, locked, now, read, report, save, workspace } from './local.ts'

async function run() {
  const [role, dir, input, approval, output] = process.argv.slice(2)
  check((role === 'candidate' || role === 'recruiter') && output, 'usage')
  check(process.stdin.isTTY && process.stderr.isTTY, 'terminal_required')
  const engine = await import('./' + role + '/engine.ts')
  const snapshot = locked(dir, () => workspace(role, engine, dir, input))
  const field = requireRequest(snapshot)
  const secret = read(join(approval, 'secret.pem'))
  const pub = createPublicKey(secret).export({ type: 'spki', format: 'pem' })
  check(pub === snapshot.keys[role + '.approval'], 'wrong_approval_key')
  const { job, min, max } = snapshot.p
  const peer = snapshot.rows.at(-1)!.from
  const challenge = 'APPROVE ' + snapshot.rows.at(-1)!.id.slice(-8)
  const lines = createInterface({ input: process.stdin, terminal: false })
  try {
    console.error(
      [
        '仅用于虚构数据。请独立确认本次披露。',
        '岗位 ' + job + ' · 会话 ' + snapshot.rows[0].session,
        '收件方 ' + peer + ' · 公钥指纹 ' + fingerprint(snapshot.keys[peer]),
        field + ' · 税前年现金 CNY ' + min + ' 至 ' + max,
        '仅用于本次匹配 · 截止 ' + new Date(snapshot.rows[0].exp * 1000).toISOString(),
        '对方将收到上述区间。已交付的副本无法收回。输入 ' + challenge + ' 确认，其他输入取消。',
      ].join('\n'),
    )
    const answer = await lines[Symbol.asyncIterator]().next()
    check(!answer.done && answer.value === challenge, 'cancelled')
  } finally {
    lines.close()
  }
  locked(dir, () => {
    const w = workspace(role, engine, dir, input)
    check(
      w.log === snapshot.log &&
        JSON.stringify(w.keys) === JSON.stringify(snapshot.keys) &&
        JSON.stringify(w.p) === JSON.stringify(snapshot.p),
      'approval_context_changed',
    )
    const body = engine.next(
      w.log,
      'disclosure.respond',
      { decision: 'grant', mode: 'human', purpose: 'matching', field, min, max },
      now(),
      job,
    )
    check(body.at <= body.exp, 'expired')
    save(output, engine.signBody(body, secret) + '\n')
    console.log(JSON.stringify({ ok: true, receipt: body.id }))
  })
}
try {
  await run()
} catch (e) {
  report(e)
}
