// Local files only. No wire signing, matching, or replay rules live here.
import { createHash, createPublicKey, generateKeyPairSync, randomUUID } from 'node:crypto'
import {
  closeSync,
  existsSync,
  mkdirSync,
  openSync,
  readFileSync,
  renameSync,
  statSync,
  unlinkSync,
  writeFileSync,
} from 'node:fs'
import { join } from 'node:path'
import type { Body } from './candidate/engine.ts'

export type Role = 'candidate' | 'recruiter'
export type Engine = {
  verify(log: string, keys: Record<string, string>, now: number): Body[]
  signBody(body: Body, pem: string): string
  next(log: string, type: string, data: Body['data'], now: number, job: string): Body
  plan?(
    rows: Body[],
    onsite: number,
    range: Range,
  ): {
    action: 'propose' | 'approve' | 'close' | 'done' | 'wait'
    match?: boolean
  }
  overlaps(a: Range, b: Range): boolean
}
export type Range = { min: number; max: number }
export type Profile = Range & { job: string; onsite: number }
export function check(ok: unknown, code: string): asserts ok {
  if (!ok) throw Error(code)
}
export function read(path: string) {
  check(statSync(path).isFile() && statSync(path).size <= 16384, 'file_limit')
  return new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(readFileSync(path))
}
export function save(path: string, data: string) {
  writeFileSync(path, data, { mode: 0o600, flag: 'wx' })
}
export function now() {
  return Math.floor(Date.now() / 1000)
}
export function profile(path: string): Profile {
  const p = JSON.parse(read(path))
  check(
    p &&
      Object.keys(p).sort().join() === 'job,max,min,onsite' &&
      typeof p.job === 'string' &&
      /^[A-Za-z0-9_-]{1,40}$/.test(p.job) &&
      Number.isInteger(p.onsite) &&
      p.onsite >= 0 &&
      p.onsite <= 7 &&
      Number.isInteger(p.min) &&
      Number.isInteger(p.max) &&
      p.min > 0 &&
      p.min <= p.max &&
      p.max <= 100000000,
    'invalid_profile',
  )
  return p
}
export function fingerprint(s: string) {
  return createHash('sha256').update(s).digest('hex')
}
function makeKey(dir: string) {
  const { privateKey, publicKey } = generateKeyPairSync('ed25519')
  save(join(dir, 'secret.pem'), privateKey.export({ type: 'pkcs8', format: 'pem' }).toString())
  return publicKey.export({ type: 'spki', format: 'pem' }).toString()
}
export function init(role: Role, dir: string, source: string, approval: string) {
  const p = profile(source)
  check(!existsSync(dir) && !existsSync(approval), 'new_directories_required')
  mkdirSync(dir, { mode: 0o700 })
  mkdirSync(approval, { mode: 0o700 })
  const card = JSON.stringify({ role, job: p.job, public: makeKey(dir), approval: makeKey(approval) })
  save(join(dir, 'public.json'), card)
  save(join(dir, 'profile.json'), JSON.stringify(p))
  return { role, job: p.job, fingerprint: fingerprint(card) }
}
export function trust(role: Role, dir: string, file: string, pin: string) {
  const peer = read(file)
  check(fingerprint(peer) === pin, 'fingerprint_mismatch')
  const keys: Record<string, string> = {}
  const self = read(join(dir, 'public.json'))
  const { job } = profile(join(dir, 'profile.json'))
  for (const text of [self, peer]) {
    const card = JSON.parse(text)
    check(
      card.job === job &&
        card.role === (text === self ? role : role === 'candidate' ? 'recruiter' : 'candidate'),
      'wrong_peer',
    )
    for (const [suffix, pem] of [
      ['', card.public],
      ['.approval', card.approval],
    ]) {
      const key = createPublicKey(pem)
      check(
        key.asymmetricKeyType === 'ed25519' && key.export({ type: 'spki', format: 'pem' }) === pem,
        'invalid_public_key',
      )
      keys[card.role + suffix] = pem
    }
  }
  check(new Set(Object.values(keys)).size === 4, 'key_reuse')
  save(join(dir, 'trust.json'), JSON.stringify(keys))
  return { role, job, trusted: true }
}

export function locked<T>(dir: string, fn: () => T) {
  const lock = join(dir, '.lock')
  closeSync(openSync(lock, 'wx', 0o600))
  try {
    return fn()
  } finally {
    unlinkSync(lock)
  }
}

// One log per local workspace. Persist before export; retry by copying state.jsonl.
export function workspace(role: Role, engine: Engine, dir: string, input?: string) {
  const p = profile(join(dir, 'profile.json'))
  const card = JSON.parse(read(join(dir, 'public.json')))
  const keys = JSON.parse(read(join(dir, 'trust.json')))
  check(
    card.role === role &&
      card.job === p.job &&
      keys[role] === card.public &&
      keys[role + '.approval'] === card.approval,
    'wrong_workspace',
  )
  const path = join(dir, 'state.jsonl')
  const old = existsSync(path) ? read(path) : ''
  const log = input ? read(input) : ''
  check(log.startsWith(old) && (!input || log.length), 'rollback_or_fork')
  const validate = (text: string) => {
    const rows = engine.verify(text, keys, now())
    check(rows[0].job === p.job, 'wrong_job')
    return rows
  }
  const rows = log ? validate(log) : []
  const seen = old ? old.split('\n').length - 1 : 0
  check(
    rows.slice(seen).every((r) => r.from !== role),
    'unexpected_local_history',
  )
  function persist(text: string) {
    const tmp = path + '.' + randomUUID()
    save(tmp, text)
    renameSync(tmp, path)
  }
  if (log !== old) persist(log)
  function issue(text: string, type: string, data: Body['data']) {
    const b = engine.next(text, type, data, now(), p.job)
    return text + engine.signBody(b, read(join(dir, 'secret.pem'))) + '\n'
  }
  function deliver(text: string, out: string) {
    check(!existsSync(out), 'output_exists')
    const complete = validate(text)
    check(
      text.startsWith(log) &&
        complete.length > rows.length &&
        complete.slice(rows.length).every((r) => r.from === role),
      'wrong_sender',
    )
    persist(text)
    save(out, text)
    return { role, lines: complete.length, last: complete.at(-1)!.type }
  }
  return { role, dir, p, keys, rows, log, issue, deliver, engine, validate }
}
export type Workspace = ReturnType<typeof workspace>

export function report(error: unknown) {
  const code =
    error instanceof Error && /^[a-zA-Z0-9_-]{1,64}$/.test(error.message)
      ? error.message
      : 'invalid_input_or_file'
  console.error(JSON.stringify({ ok: false, code }))
  process.exitCode = 1
}
