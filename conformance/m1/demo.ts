import { sandbox } from './scenario.ts'
import { read } from '../../implementations/local.ts'
import assert from 'node:assert/strict'

console.log('A2H M1 · 双端离线演示 · 虚构数据与模拟审批，仅测试临时目录')
for (const mode of ['onsite', 'salary', 'fit']) {
  const { f, c, r, change, mock, dispose } = sandbox()
  try {
    if (mode === 'onsite') change('candidate', { onsite: 1 })
    if (mode === 'salary') change('candidate', { min: 700000 })
    r('start', '1')
    c('respond', '1', '2')
    let end = '2'
    if (mode !== 'onsite') {
      mock('recruiter', '2', 'r.receipt')
      r('release', '2', 'r.receipt', '3')
      const local = c('review', '3')
      if (local.salaryOverlap) {
        mock('candidate', '3', 'c.receipt')
        c('release', '3', 'c.receipt', '4')
        assert.equal(r('review', '4').salaryOverlap, true)
        r('close', '4', '5')
        end = '5'
      } else {
        c('close', '3', '4')
        end = '4'
      }
    }
    const result = c('verify', end)
    assert.deepEqual(r('verify', end), result)
    assert.equal(result.approvals, { onsite: 0, salary: 1, fit: 2 }[mode])
    if (mode !== 'fit') assert(!read(f(end)).includes('"field":"compensation.expected","max"'))
    console.log(
      {
        onsite: '每周要求到岗 2 天，求职者最多 1 天。终止，双方都未发薪资。',
        salary: '企业先披露预算，低于求职者期望。终止，求职端未发薪资。',
        fit: '到岗要求相符，薪资区间有交集。双方可考虑继续，未投递简历。',
      }[mode],
      '双端验签通过 ·',
      result.lines,
      '条消息 ·',
      result.approvals,
      '份回执',
    )
  } finally {
    dispose()
  }
}
