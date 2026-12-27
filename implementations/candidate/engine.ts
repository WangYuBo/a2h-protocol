// Candidate-side implementation. No recruiter or shared protocol code.
import { createHash, createPublicKey, randomBytes, sign, verify as verifySig } from 'node:crypto'
import { isDeepStrictEqual } from 'node:util'

export type Body = {
  protocol: string
  session: string
  job: string
  id: string
  prev: string
  from: string
  to: string
  at: number
  exp: number
  type: string
  data: Record<string, any>
}
type Range = { min: number; max: number }
const C = 'candidate',
  R = 'recruiter'
const protocol = 'a2h/0.2-m1'

function requireThat(ok: unknown, code: string): asserts ok {
  if (!ok) throw Error(code)
}

// JCS subset: only closed objects, ASCII strings and safe integers.
function encode(x: any): string {
  if (typeof x === 'string' || Number.isSafeInteger(x)) return JSON.stringify(x)
  requireThat(x && typeof x === 'object' && !Array.isArray(x), 'bad_json')
  return (
    '{' +
    Object.keys(x)
      .sort()
      .map((k) => JSON.stringify(k) + ':' + encode(x[k]))
      .join(',') +
    '}'
  )
}
function b64(s: string) {
  return Buffer.from(s).toString('base64url')
}
function hash(s: string) {
  return createHash('sha256').update(s).digest('hex')
}
function kid(b: Body) {
  return b.from + (b.type === 'disclosure.respond' && b.data.decision === 'grant' ? '.approval' : '')
}
function header(b: Body) {
  return b64(encode({ alg: 'EdDSA', kid: kid(b), typ: 'a2h-m1' }))
}

export function signBody(body: Body, pem: string) {
  const h = header(body)
  const signature = sign(null, Buffer.from(h + '.' + b64(encode(body))), pem)
  return encode({ body, sig: h + '..' + signature.toString('base64url') })
}

export function next(log: string, type: string, data: Body['data'], now: number, job: string): Body {
  const lines = log.trimEnd().split('\n')
  const first = JSON.parse(lines[0]).body
  return {
    protocol,
    session: first.session,
    job,
    id: randomBytes(16).toString('hex'),
    prev: hash(lines.at(-1)!),
    from: C,
    to: R,
    at: now,
    exp: first.exp,
    type,
    data,
  }
}

function equals(actual: unknown, expected: unknown) {
  requireThat(isDeepStrictEqual(actual, expected), 'scope_or_value')
}

function checkStep(b: Body, rows: Body[]): boolean {
  const i = rows.length + 1
  const d = b.data
  if (i >= 3 && i !== 5 && i !== 8 && b.type === 'session.close') {
    equals(d, { reason: 'other' })
    return true
  }
  const order = [
    'match.propose',
    'match.respond',
    'disclosure.request',
    'disclosure.respond',
    'evidence.share',
    'disclosure.request',
    'disclosure.respond',
    'evidence.share',
  ]
  requireThat(order[i - 1] === b.type && b.from === ([2, 3, 7, 8].includes(i) ? C : R), 'step')
  const field = i <= 5 ? 'compensation.budget' : 'compensation.expected'
  switch (b.type) {
    case 'match.propose':
      equals(d, { onsite: d.onsite })
      requireThat(Number.isInteger(d.onsite) && d.onsite >= 0 && d.onsite <= 7, 'days')
      break
    case 'match.respond':
      if (isDeepStrictEqual(d, { decision: 'decline' })) return true
      equals(d, { decision: 'accept' })
      break
    case 'disclosure.request':
      equals(d, { field, purpose: 'matching' })
      break
    case 'disclosure.respond':
      if (isDeepStrictEqual(d, { decision: 'deny' })) return true
      equals(d, { decision: 'grant', mode: 'human', field, purpose: 'matching', min: d.min, max: d.max })
      requireThat(
        Number.isInteger(d.min) &&
          Number.isInteger(d.max) &&
          d.min > 0 &&
          d.min <= d.max &&
          d.max <= 100000000,
        'range',
      )
      break
    case 'evidence.share': {
      const g = rows.at(-1)!
      equals(d, { field, grant: g.id, min: g.data.min, max: g.data.max })
    }
  }
  return false
}

export function verify(log: string, keys: Record<string, string>, now: number): Body[] {
  requireThat(log.endsWith('\n') && log.length <= 16384 && Number.isSafeInteger(now), 'format')
  const trust = new Map<string, ReturnType<typeof createPublicKey>>()
  const pins = new Set<string>()
  for (const k of [R, C, R + '.approval', C + '.approval']) {
    const pub = createPublicKey(keys[k])
    requireThat(pub.asymmetricKeyType === 'ed25519', 'key_type')
    pins.add(pub.export({ format: 'der', type: 'spki' }).toString('hex'))
    trust.set(k, pub)
  }
  requireThat(pins.size === 4, 'key_reuse')
  const rows: Body[] = []
  const ids = new Set<string>()
  let previous = '-',
    closed = false
  for (const line of log.slice(0, -1).split('\n')) {
    requireThat(!closed && line.length > 0, 'closed_or_empty')
    const { body: b, sig }: { body: Body; sig: string } = JSON.parse(line)
    requireThat(line === encode({ body: b, sig }) && typeof sig === 'string', 'noncanonical')
    const { session, job, id, from, at, exp, type, data } = b
    requireThat(from === R || from === C, 'role')
    equals(b, {
      protocol,
      session,
      job,
      id,
      prev: previous,
      from,
      to: from === R ? C : R,
      at,
      exp,
      type,
      data,
    })
    for (const x of [session, id]) requireThat(typeof x === 'string' && /^[a-f0-9]{32}$/.test(x), 'id')
    requireThat(typeof job === 'string' && /^[A-Za-z0-9_-]{1,40}$/.test(job), 'job')
    requireThat(!ids.has(id), 'replay')
    ids.add(id)
    requireThat(
      Number.isSafeInteger(at) && Number.isSafeInteger(exp) && at > 0 && at <= now && now <= exp,
      'expired_or_future',
    )
    const start = rows[0]
    if (start) {
      requireThat(session === start.session && job === start.job && exp === start.exp, 'binding')
      requireThat(at >= rows.at(-1)!.at, 'causality')
    } else requireThat(at < exp && exp - at <= 86400, 'ttl')
    const h = header(b)
    const signature = Buffer.from(sig.slice(h.length + 2), 'base64url')
    requireThat(
      signature.length === 64 &&
        sig === h + '..' + signature.toString('base64url') &&
        verifySig(null, Buffer.from(h + '.' + b64(encode(b))), trust.get(kid(b))!, signature),
      'signature',
    )
    closed = checkStep(b, rows)
    rows.push(b)
    previous = hash(line)
  }
  requireThat(rows.at(-1)?.data.decision !== 'grant', 'missing_evidence')
  return rows
}

export function overlaps(a: Range, b: Range) {
  return a.max >= b.min && b.max >= a.min
}
