import { describe, expect, it } from 'vitest'
import { formatTime, parseTime, rangeFrom } from './range'

describe('parseTime', () => {
  it('accepts seconds, m:ss and h:mm:ss', () => {
    expect(parseTime('90')).toBe(90_000)
    expect(parseTime('1:30')).toBe(90_000)
    expect(parseTime('1:02:03.5')).toBe(3_723_500)
    expect(parseTime(' 0:04.25 ')).toBe(4250)
  })
  it('rejects junk', () => {
    for (const bad of ['', 'abc', '1:-2', '1:2:3:4', '1..5']) expect(parseTime(bad)).toBeNull()
  })
})

describe('formatTime', () => {
  it('round-trips through parseTime', () => {
    for (const ms of [0, 4200, 90_000, 3_723_500]) expect(parseTime(formatTime(ms))).toBe(ms)
    expect(formatTime(65_000)).toBe('1:05')
    expect(formatTime(3_723_500)).toBe('1:02:03.5')
  })
})

describe('rangeFrom', () => {
  it('clamps the end to the episode and validates', () => {
    expect(rangeFrom('0:10', '9:00', 120_000)).toEqual({ range: [10_000, 120_000] })
    expect('error' in rangeFrom('0:10', '0:10.5', 120_000)).toBe(true)
    expect('error' in rangeFrom('5:00', '6:00', 120_000)).toBe(true)
    expect('error' in rangeFrom('x', '6:00', 120_000)).toBe(true)
  })
})
