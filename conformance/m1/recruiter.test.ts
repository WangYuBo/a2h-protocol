import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createHash, generateKeyPairSync, randomBytes } from 'node:crypto'
import * as R from '../../implementations/recruiter/engine.ts'
import * as C from '../../implementations/candidate/engine.ts'

type Body = {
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

type Sender = 'recruiter' | 'candidate'

type Step = {
  from: Sender
  to: Sender
  type: string
  data: Record<string, any>
  id?: string
  at?: number
  session?: string
  job?: string
  exp?: number
}

type BuildOptions = {
  session?: string
  job?: string
  exp?: number
  baseAt?: number
}

function randomHex(): string {
  return randomBytes(16).toString('hex')
}

function sha256Hex(input: string): string {
  return createHash('sha256').update(input, 'utf8').digest('hex')
}

function makeKeyPair(): { publicKey: string; privateKey: string } {
  const pair = generateKeyPairSync('ed25519', {
    publicKeyEncoding: { type: 'spki', format: 'pem' },
    privateKeyEncoding: { type: 'pkcs8', format: 'pem' },
  })
  return {
    publicKey: String(pair.publicKey),
    privateKey: String(pair.privateKey),
  }
}

const PROTOCOL = 'a2h/0.2-m1'
const BASE_AT = 1_800_000_000
const LIFETIME = 3_600
const EXP = BASE_AT + LIFETIME
const NOW = BASE_AT + 120
const SESSION = randomHex()
const JOB = 'job_m1_adversarial'
const IDS = Array.from({ length: 12 }, () => randomHex())

const BUDGET_MIN = 300_000
const BUDGET_MAX = 500_000
const EXPECTED_MIN = 280_000
const EXPECTED_MAX = 420_000

const recruiterPair = makeKeyPair()
const candidatePair = makeKeyPair()
const recruiterApprovalPair = makeKeyPair()
const candidateApprovalPair = makeKeyPair()

const TRUST: Record<string, string> = {
  recruiter: recruiterPair.publicKey,
  candidate: candidatePair.publicKey,
  'recruiter.approval': recruiterApprovalPair.publicKey,
  'candidate.approval': candidateApprovalPair.publicKey,
}

function privateKeyFor(body: Body): string {
  const isGrant = body.type === 'disclosure.respond' && body.data.decision === 'grant'
  if (body.from === 'recruiter') {
    return isGrant ? recruiterApprovalPair.privateKey : recruiterPair.privateKey
  }
  if (body.from === 'candidate') {
    return isGrant ? candidateApprovalPair.privateKey : candidatePair.privateKey
  }
  throw new Error('unknown_sender')
}

function buildLog(steps: Step[], options: BuildOptions = {}): string {
  const chunks: string[] = []
  let prev = '-'

  for (let i = 0; i < steps.length; i += 1) {
    const step = steps[i]
    if (!step) throw new Error('missing_step')

    const body: Body = {
      protocol: PROTOCOL,
      session: step.session ?? options.session ?? SESSION,
      job: step.job ?? options.job ?? JOB,
      id: step.id ?? IDS[i] ?? randomHex(),
      prev,
      from: step.from,
      to: step.to,
      at: step.at ?? (options.baseAt ?? BASE_AT) + i,
      exp: step.exp ?? options.exp ?? EXP,
      type: step.type,
      data: step.data,
    }

    const line = R.signBody(body, privateKeyFor(body))
    chunks.push(line)
    prev = sha256Hex(line)
  }

  return chunks.length === 0 ? '' : `${chunks.join('\n')}\n`
}

const BASE_STEPS: Step[] = [
  {
    from: 'recruiter',
    to: 'candidate',
    type: 'match.propose',
    data: { onsite: 3 },
  },
  {
    from: 'candidate',
    to: 'recruiter',
    type: 'match.respond',
    data: { decision: 'accept' },
  },
  {
    from: 'candidate',
    to: 'recruiter',
    type: 'disclosure.request',
    data: { field: 'compensation.budget', purpose: 'matching' },
  },
  {
    from: 'recruiter',
    to: 'candidate',
    type: 'disclosure.respond',
    data: {
      decision: 'grant',
      field: 'compensation.budget',
      purpose: 'matching',
      mode: 'human',
      min: BUDGET_MIN,
      max: BUDGET_MAX,
    },
  },
  {
    from: 'recruiter',
    to: 'candidate',
    type: 'evidence.share',
    data: {
      grant: IDS[3]!,
      field: 'compensation.budget',
      min: BUDGET_MIN,
      max: BUDGET_MAX,
    },
  },
  {
    from: 'recruiter',
    to: 'candidate',
    type: 'disclosure.request',
    data: { field: 'compensation.expected', purpose: 'matching' },
  },
  {
    from: 'candidate',
    to: 'recruiter',
    type: 'disclosure.respond',
    data: {
      decision: 'grant',
      field: 'compensation.expected',
      purpose: 'matching',
      mode: 'human',
      min: EXPECTED_MIN,
      max: EXPECTED_MAX,
    },
  },
  {
    from: 'candidate',
    to: 'recruiter',
    type: 'evidence.share',
    data: {
      grant: IDS[6]!,
      field: 'compensation.expected',
      min: EXPECTED_MIN,
      max: EXPECTED_MAX,
    },
  },
  {
    from: 'recruiter',
    to: 'candidate',
    type: 'session.close',
    data: { reason: 'other' },
  },
]

function freshSteps(): Step[] {
  return BASE_STEPS.map((step) => ({
    ...step,
    data: { ...step.data },
  }))
}

function setStep(steps: Step[], index: number, update: (step: Step) => Step): void {
  const current = steps[index]
  if (!current) throw new Error('bad_step_index')
  steps[index] = update(current)
}

const VALID_LOG = buildLog(freshSteps())

const EXPECTED_TYPES = [
  'match.propose',
  'match.respond',
  'disclosure.request',
  'disclosure.respond',
  'evidence.share',
  'disclosure.request',
  'disclosure.respond',
  'evidence.share',
  'session.close',
]

function rejectsBoth(log: string, now: number = NOW): void {
  assert.throws(() => R.verify(log, TRUST, now), Error)
  assert.throws(() => C.verify(log, TRUST, now), Error)
}

test('合法完整 9 行日志由 R.verify 与 C.verify 同时接受', () => {
  const recruiterVerified = R.verify(VALID_LOG, TRUST, NOW)
  const candidateVerified = C.verify(VALID_LOG, TRUST, NOW)

  assert.equal(recruiterVerified.length, 9)
  assert.equal(candidateVerified.length, 9)
  assert.deepEqual(
    recruiterVerified.map((body) => body.type),
    EXPECTED_TYPES,
  )
  assert.deepEqual(
    candidateVerified.map((body) => body.type),
    EXPECTED_TYPES,
  )
})

test('反例：越权，候选人签发预算 grant', () => {
  const steps = freshSteps()
  setStep(steps, 3, (step) => ({
    ...step,
    from: 'candidate',
    to: 'recruiter',
  }))
  rejectsBoth(buildLog(steps))
})

test('反例：目的不符，请求目的不是 matching', () => {
  const steps = freshSteps()
  setStep(steps, 2, (step) => ({
    ...step,
    data: { ...step.data, purpose: 'analytics' },
  }))
  rejectsBoth(buildLog(steps))
})

test('反例：重放，复用已有行 id 作为 nonce', () => {
  const steps = freshSteps()
  setStep(steps, 5, (step) => ({
    ...step,
    id: IDS[2]!,
  }))
  rejectsBoth(buildLog(steps))
})

test('反例：关联错误，evidence 引用错误的 grant id', () => {
  const steps = freshSteps()
  setStep(steps, 4, (step) => ({
    ...step,
    data: { ...step.data, grant: IDS[10]! },
  }))
  rejectsBoth(buildLog(steps))
})

test('反例：跨岗位，同一会话中途更换 job', () => {
  const steps = freshSteps()
  setStep(steps, 5, (step) => ({
    ...step,
    job: 'other-job_2',
  }))
  rejectsBoth(buildLog(steps))
})

test('反例：过期，验证时间晚于 exp', () => {
  rejectsBoth(VALID_LOG, EXP + 1)
})

test('反例：过期，重新签发一份 exp 已过期的完整链', () => {
  const expiredAt = NOW - 1
  const steps = freshSteps().map((step) => ({
    ...step,
    exp: expiredAt,
  }))
  rejectsBoth(buildLog(steps), NOW)
})

test('反例：单独导出 grant，前缀以 grant 结尾', () => {
  const grantOnlyPrefix = freshSteps().slice(0, 4)
  rejectsBoth(buildLog(grantOnlyPrefix))
})

test('反例：关联错误，evidence 与 grant 区间不一致', () => {
  const steps = freshSteps()
  setStep(steps, 4, (step) => ({
    ...step,
    data: { ...step.data, min: BUDGET_MIN + 1 },
  }))
  rejectsBoth(buildLog(steps))
})

test('反例：关联错误，evidence 字段与对应 grant 不一致', () => {
  const steps = freshSteps()
  setStep(steps, 7, (step) => ({
    ...step,
    data: { ...step.data, field: 'compensation.budget' },
  }))
  rejectsBoth(buildLog(steps))
})

test('反例：session.close 终止后继续追加操作', () => {
  const steps = freshSteps()
  steps.push({
    from: 'recruiter',
    to: 'candidate',
    type: 'session.close',
    data: { reason: 'other' },
  })
  rejectsBoth(buildLog(steps))
})

test('反例：grant 被 deny 终止后仍继续证据交换', () => {
  const steps = freshSteps()
  setStep(steps, 3, (step) => ({
    ...step,
    data: { decision: 'deny' },
  }))
  rejectsBoth(buildLog(steps))
})

test('反例：match.respond 为 decline 终止后仍继续协商', () => {
  const steps = freshSteps()
  setStep(steps, 1, (step) => ({
    ...step,
    data: { decision: 'decline' },
  }))
  rejectsBoth(buildLog(steps))
})
test('提前退出边界与双方关闭权', () => {
  const close: Step = {
    from: 'candidate',
    to: 'recruiter',
    type: 'session.close',
    data: { reason: 'other' },
  }
  for (const n of [1, 4, 7]) rejectsBoth(buildLog([...freshSteps().slice(0, n), close]))
  for (const n of [2, 3, 5, 6, 8]) {
    const log = buildLog([...freshSteps().slice(0, n), close])
    for (const engine of [R, C]) assert.equal(engine.verify(log, TRUST, NOW).length, n + 1)
  }
})
