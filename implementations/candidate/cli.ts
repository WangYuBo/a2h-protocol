import { cli } from '../commands.ts'
import { check } from '../local.ts'
import * as engine from './engine.ts'

cli('candidate', engine, 'respond', ({ rows, p, log, issue, deliver }, output) => {
  check(rows.length === 1, 'proposal_required')
  const accept = rows[0].data.onsite <= p.onsite
  const reply = issue(log, 'match.respond', { decision: accept ? 'accept' : 'decline' })
  return deliver(
    accept
      ? issue(reply, 'disclosure.request', { field: 'compensation.budget', purpose: 'matching' })
      : reply,
    output,
  )
})
