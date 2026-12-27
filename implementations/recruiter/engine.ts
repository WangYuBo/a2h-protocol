import { createHash, createPublicKey } from 'node:crypto'
import { type Body, canonical, checkSig, overlaps } from './wire.ts'
export * from './wire.ts'

function must(ok: unknown, code: string): asserts ok {
  if (!ok) throw new Error(code)
}
function same(a: unknown, b: unknown) {
  must(canonical(a) === canonical(b), 'unexpected_data')
}
const R = 'recruiter',
  C = 'candidate'
export function verify(log: string, keys: Record<string, string>, now: number): Body[] {
  const ids = new Set<string>()
  const pins = [R, C, R + '.approval', C + '.approval'].map((k) => {
    const pk = createPublicKey(keys[k])
    must(pk.asymmetricKeyType === 'ed25519', 'key')
    return pk.export({ format: 'der', type: 'spki' }).toString('hex')
  })
  must(new Set(pins).size === 4, 'duplicate_key')
  must(log.endsWith('\n') && log.length <= 16384 && Number.isSafeInteger(now), 'log')
  let prev = '-'
  const rows: Body[] = []
  const lines = log.slice(0, -1).split('\n')
  for (const [i, s] of lines.entries()) {
    const { body: b, sig }: { body: Body; sig: string } = JSON.parse(s)
    must(canonical({ body: b, sig }) === s && typeof sig === 'string', 'canonical')
    const { type, session, job, id, from, at, exp, data: d } = b
    same(b, {
      type,
      session,
      job,
      id,
      from,
      to: from === R ? C : R,
      at,
      exp,
      data: d,
      prev,
      protocol: 'a2h/0.2-m1',
    })
    must(
      [session, id].every((x) => typeof x === 'string' && /^[0-9a-f]{32}$/.test(x)) && !ids.has(id),
      'nonce',
    )
    must(
      (from === R || from === C) && typeof job === 'string' && /^[a-zA-Z0-9_-]{1,40}$/.test(job),
      'binding',
    )
    must(
      Number.isSafeInteger(at) && Number.isSafeInteger(exp) && at > 0 && at <= now && now <= exp,
      'expired',
    )
    if (i)
      must(
        at >= rows[i - 1].at &&
          session === rows[0].session &&
          exp === rows[0].exp &&
          job === rows[0].job,
        'session',
      )
    else must(exp > at && exp - at <= 86400, 'ttl')
    checkSig(b, sig, keys)
    validateStep(rows, b, i === lines.length - 1)
    ids.add(id)
    rows.push(b)
    prev = createHash('sha256').update(s).digest('hex')
  }
  return rows
}
export function plan(
  rows: Body[],
  onsite: number,
  range: { min: number; max: number },
): { action: 'propose' | 'approve' | 'close' | 'done' | 'wait'; match?: boolean } {
  for (const row of rows) {
    if (
      row.type === 'session.close' ||
      (row.type === 'match.respond' && row.data?.decision === 'decline') ||
      (row.type === 'disclosure.respond' && row.data?.decision === 'deny')
    ) {
      return { action: 'done' }
    }
  }

  if (rows.length === 0) return { action: 'propose' }
  if (rows[0].data.onsite !== onsite) return { action: 'close', match: false }
  if (rows.length === 3) return { action: 'approve' }

  if (rows.length === 8) {
    const budget = rows[4].data
    const expected = rows[7].data
    const current = range.min === budget.min && range.max === budget.max
    const match =
      current && overlaps({ min: budget.min, max: budget.max }, { min: expected.min, max: expected.max })
    return { action: 'close', match }
  }
  return { action: 'wait' }
}

function validateStep(rows: Body[], b: Body, last: boolean): void {
  must(Array.isArray(rows), 'ROWS')
  must(b !== null && typeof b === 'object', 'BODY')

  const isObj = (v: unknown): v is Record<string, any> =>
    v !== null && typeof v === 'object' && !Array.isArray(v)

  const exactKeys = (v: unknown, expected: string[], code: string): Record<string, any> => {
    must(isObj(v), code)
    const o = v as Record<string, any>
    const actual = Object.keys(o)
    must(actual.length === expected.length, code)
    for (const k of expected) {
      must(Object.prototype.hasOwnProperty.call(o, k), code)
    }
    return o
  }

  const isInt = (v: unknown): v is number => typeof v === 'number' && Number.isSafeInteger(v)

  const checkRange = (min: unknown, max: unknown): void => {
    must(isInt(min) && isInt(max), 'RANGE')
    const lo = min as number
    const hi = max as number
    must(lo >= 1 && lo <= hi && hi <= 100000000, 'RANGE')
  }

  const roles = (from: string, to: string): void => {
    must(b.from === from && b.to === to, 'ROLE')
  }

  const validateRespond = (field: string): void => {
    must(isObj(b.data), 'DATA')
    const raw = b.data
    must(typeof raw.decision === 'string', 'DECISION')
    if (raw.decision === 'deny') {
      const d = exactKeys(raw, ['decision'], 'DATA')
      must(d.decision === 'deny', 'DECISION')
      return
    }
    must(raw.decision === 'grant', 'DECISION')
    const d = exactKeys(raw, ['decision', 'field', 'purpose', 'mode', 'min', 'max'], 'DATA')
    must(d.decision === 'grant', 'DECISION')
    must(d.field === field, 'FIELD')
    must(d.purpose === 'matching', 'PURPOSE')
    must(d.mode === 'human', 'MODE')
    checkRange(d.min, d.max)
  }

  const validateEvidence = (field: string, grantIndex: number): void => {
    const d = exactKeys(b.data, ['grant', 'field', 'min', 'max'], 'DATA')
    must(d.field === field, 'FIELD')
    checkRange(d.min, d.max)
    const g = rows[grantIndex]
    must(g !== undefined, 'GRANT')
    const grant = g as Body
    must(grant.type === 'disclosure.respond' && isObj(grant.data), 'GRANT')
    const gd = grant.data
    must(gd.decision === 'grant', 'GRANT')
    must(gd.field === field, 'FIELD')
    must(gd.purpose === 'matching', 'PURPOSE')
    must(gd.mode === 'human', 'MODE')
    checkRange(gd.min, gd.max)
    must(d.grant === grant.id, 'GRANT_REF')
    must(d.field === gd.field, 'EVIDENCE')
    must(d.min === gd.min && d.max === gd.max, 'EVIDENCE')
  }

  // Terminal decisions cannot precede any more rows. A grant must
  // be accompanied by its exact evidence in this delivery.
  const n = rows.length
  must(n <= 8, 'SEQ')
  if (b.data?.decision === 'deny' || b.data?.decision === 'decline') must(last, 'NOT_LAST')
  if (b.data?.decision === 'grant') must(!last, 'GRANT_INCOMPLETE')

  if (b.type === 'session.close') {
    must(n >= 2, 'SEQ')
    const prev = rows[n - 1]
    const prevGrant =
      prev !== undefined &&
      prev.type === 'disclosure.respond' &&
      isObj(prev.data) &&
      prev.data.decision === 'grant'
    must(!prevGrant, 'SPLIT')
    const d = exactKeys(b.data, ['reason'], 'DATA')
    must(d.reason === 'other', 'REASON')
    must((b.from === R && b.to === C) || (b.from === C && b.to === R), 'ROLE')
    must(last, 'NOT_LAST')
    return
  }

  if (n === 0) {
    must(b.type === 'match.propose', 'TYPE')
    roles(R, C)
    const d = exactKeys(b.data, ['onsite'], 'DATA')
    must(isInt(d.onsite), 'ONSITE')
    must(d.onsite >= 0 && d.onsite <= 7, 'ONSITE')
  } else if (n === 1) {
    must(b.type === 'match.respond', 'TYPE')
    roles(C, R)
    const d = exactKeys(b.data, ['decision'], 'DATA')
    must(d.decision === 'accept' || d.decision === 'decline', 'DECISION')
  } else if (n === 2) {
    must(b.type === 'disclosure.request', 'TYPE')
    roles(C, R)
    const d = exactKeys(b.data, ['field', 'purpose'], 'DATA')
    must(d.field === 'compensation.budget', 'FIELD')
    must(d.purpose === 'matching', 'PURPOSE')
  } else if (n === 3) {
    must(b.type === 'disclosure.respond', 'TYPE')
    roles(R, C)
    validateRespond('compensation.budget')
  } else if (n === 4) {
    must(b.type === 'evidence.share', 'TYPE')
    roles(R, C)
    validateEvidence('compensation.budget', 3)
  } else if (n === 5) {
    must(b.type === 'disclosure.request', 'TYPE')
    roles(R, C)
    const d = exactKeys(b.data, ['field', 'purpose'], 'DATA')
    must(d.field === 'compensation.expected', 'FIELD')
    must(d.purpose === 'matching', 'PURPOSE')
  } else if (n === 6) {
    must(b.type === 'disclosure.respond', 'TYPE')
    roles(C, R)
    validateRespond('compensation.expected')
  } else if (n === 7) {
    must(b.type === 'evidence.share', 'TYPE')
    roles(C, R)
    validateEvidence('compensation.expected', 6)
  } else {
    throw Error('SEQ')
  }
}
