import { join } from 'node:path'
import { check, init, locked, now, profile, read, report, trust, workspace } from './local.ts'
import type { Engine, Role, Workspace } from './local.ts'

export function requireRequest(w: Workspace) {
  const { rows, role, p, engine } = w
  const request = rows.at(-1)
  check(request?.type === 'disclosure.request' && request.to === role, 'no_request')
  if (role === 'candidate') {
    const budget = rows[4].data
    check(
      rows[0].data.onsite <= p.onsite && engine.overlaps(p, { min: budget.min, max: budget.max }),
      'local_mismatch',
    )
  } else check(rows[0].data.onsite === p.onsite, 'profile_changed')
  return request.data.field as string
}

// The normal agent has no approval key. Validate the exact approved record and
// the actual value from the current local profile before persisting/exporting.
function release(w: Workspace, receipt: string, output: string) {
  const field = requireRequest(w)
  const line = read(receipt)
  check(line.endsWith('\n') && line.split('\n').length === 2, 'one_receipt_required')
  const g = JSON.parse(line).body
  check(
    g.type === 'disclosure.respond' &&
      g.data.decision === 'grant' &&
      g.from === w.role &&
      g.data.field === field &&
      g.data.min === w.p.min &&
      g.data.max === w.p.max,
    'approval_mismatch',
  )
  const signed = w.issue(w.log + line, 'evidence.share', {
    grant: g.id,
    field,
    min: w.p.min,
    max: w.p.max,
  })
  w.validate(signed)
  const final = profile(join(w.dir, 'profile.json'))
  check(JSON.stringify(final) === JSON.stringify(w.p), 'profile_changed')
  const log =
    w.role === 'recruiter'
      ? w.issue(signed, 'disclosure.request', { field: 'compensation.expected', purpose: 'matching' })
      : signed
  return w.deliver(log, output)
}

export function cli(
  role: Role,
  engine: Engine,
  unique: string,
  act: (w: Workspace, output: string) => object,
) {
  const [command, dir, ...args] = process.argv.slice(2)
  if (!command || ['help', '--help', '-h'].includes(command)) {
    console.log('A2H M1 · ' + (role === 'candidate' ? '求职端' : '招聘端') + ' · 离线虚构数据演示')
    console.log('init DIR PROFILE APPROVER_DIR   建立本地会话与独立审批密钥')
    console.log('trust DIR PEER_PUBLIC PIN       核对对方公钥文件及带外指纹')
    console.log(
      role === 'recruiter'
        ? 'start DIR OUT                   发起匹配'
        : 'respond DIR IN OUT              核对到岗要求，通过才请求预算',
    )
    console.log('review DIR IN                   接收并检查，结果仅供本地决策')
    console.log('release DIR IN RECEIPT OUT      凭单次审批回执发送')
    console.log('deny DIR IN OUT                 拒绝披露')
    console.log('close DIR IN OUT                结束协商，停止新使用')
    console.log('verify DIR IN                   只验证签名和语义，不更新本地状态')
    console.log('独立审批命令  node implementations/approve.ts ' + role + ' DIR IN APPROVER_DIR RECEIPT')
    return
  }
  try {
    check(dir, 'missing_directory')
    const run = () => {
      if (command === 'init' && args.length === 2) return init(role, dir, args[0], args[1])
      if (command === 'trust' && args.length === 2) return trust(role, dir, args[0], args[1])
      if (command === 'verify' && args.length === 1) {
        const rows = engine.verify(read(args[0]), JSON.parse(read(join(dir, 'trust.json'))), now())
        check(rows[0].job === profile(join(dir, 'profile.json')).job, 'wrong_job')
        return {
          verified: true,
          lines: rows.length,
          approvals: rows.filter((r) => r.data.mode === 'human').length,
        }
      }
      const counts: Record<string, number> = {
        review: 1,
        deny: 2,
        close: 2,
        release: 3,
        [unique]: unique === 'start' ? 1 : 2,
      }
      check(counts[command] === args.length, 'usage')
      const w = workspace(role, engine, dir, command === 'start' ? undefined : args[0])
      if (command === unique) return act(w, args.at(-1)!)
      const { rows, log, p } = w
      const last = rows.at(-1)!
      const ended = last.type === 'session.close' || ['decline', 'deny'].includes(last.data.decision)
      if (command === 'review') {
        if (ended) return { status: 'closed' }
        const peer = rows.find((r) => r.from !== role && r.type === 'evidence.share')?.data
        const onsite = rows[0].data.onsite
        if (engine.plan) {
          const plan = engine.plan(rows, p.onsite, p)
          return {
            job: p.job,
            onsite,
            salaryOverlap: plan.match ?? null,
            next: plan.action === 'approve' ? 'approve_or_deny' : plan.action,
          }
        }
        const fit = onsite <= p.onsite
        if (rows.length === 1) return { job: p.job, onsite, onsiteFits: fit, next: 'respond' }
        const salary = peer ? engine.overlaps(p, { min: peer.min, max: peer.max }) : null
        return {
          job: p.job,
          onsite,
          salaryOverlap: salary,
          next:
            !fit || salary === false
              ? 'close'
              : last.type === 'disclosure.request' && last.to === role
                ? 'approve_or_deny'
                : 'wait',
        }
      }
      check(!ended, 'closed')
      if (command === 'release') return release(w, args[1], args[2])
      if (command === 'deny') {
        check(last.type === 'disclosure.request' && last.to === role, 'no_request')
        return w.deliver(w.issue(log, 'disclosure.respond', { decision: 'deny' }), args[1])
      }
      check(rows.length >= 2, 'match_response_required')
      return w.deliver(w.issue(log, 'session.close', { reason: 'other' }), args[1])
    }
    const result = command === 'init' || command === 'verify' ? run() : locked(dir, run)
    console.log(JSON.stringify({ ok: true, ...result }))
  } catch (e) {
    report(e)
  }
}
