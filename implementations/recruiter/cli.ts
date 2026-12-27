import { cli } from '../commands.ts'
import { check } from '../local.ts'
import * as engine from './engine.ts'

cli('recruiter', engine, 'start', ({ rows, p, log, issue, deliver }, output) => {
  check(engine.plan(rows, p.onsite, p).action === 'propose', 'proposal_exists')
  return deliver(issue(log, 'match.propose', { onsite: p.onsite }), output)
})
