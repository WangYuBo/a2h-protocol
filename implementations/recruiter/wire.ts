import { createHash, randomBytes, sign, verify } from 'node:crypto'

export interface Body {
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

export function canonical(o: unknown): string {
  return JSON.stringify(o, (_, value) => {
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      return Object.fromEntries(Object.entries(value).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)))
    }
    return value
  })
}

function token(b: Body) {
  const kid = b.data.decision === 'grant' ? b.from + '.approval' : b.from
  const h = Buffer.from(canonical({ alg: 'EdDSA', kid, typ: 'a2h-m1' })).toString('base64url')
  const input = Buffer.from(h + '.' + Buffer.from(canonical(b)).toString('base64url'))
  return { kid, h, input }
}

export function signBody(body: Body, pem: string) {
  const { h, input } = token(body)
  return canonical({ body, sig: h + '..' + sign(null, input, pem).toString('base64url') })
}

export function checkSig(b: Body, sig: string, keys: Record<string, string>) {
  const { kid, h, input } = token(b)
  const raw = Buffer.from(sig.split('..')[1], 'base64url')
  if (
    raw.length !== 64 ||
    sig !== h + '..' + raw.toString('base64url') ||
    !verify(null, input, keys[kid], raw)
  )
    throw Error('signature')
}

export function next(log: string, type: string, data: Body['data'], at: number, job: string): Body {
  const last = log.trimEnd().split('\n').pop()!
  const prior = last && JSON.parse(last).body
  return {
    protocol: 'a2h/0.2-m1',
    session: prior ? prior.session : randomBytes(16).toString('hex'),
    job,
    prev: last ? createHash('sha256').update(last).digest('hex') : '-',
    id: randomBytes(16).toString('hex'),
    from: 'recruiter',
    to: 'candidate',
    at,
    exp: prior ? prior.exp : at + 86400,
    type,
    data,
  }
}

type Range = { min: number; max: number }
export function overlaps(a: Range, b: Range) {
  return Math.max(a.min, b.min) <= Math.min(a.max, b.max)
}
