import { describe, expect, it } from 'vitest'
import { fmtMs, cx } from './ui'

describe('fmtMs', () => {
  it('formats minutes and seconds', () => {
    expect(fmtMs(0)).toBe('0:00')
    expect(fmtMs(61_500)).toBe('1:01')
    expect(fmtMs(3_725_000)).toBe('1:02:05')
  })
  it('handles negatives and fractions', () => {
    expect(fmtMs(-300, true)).toBe('-0:00.30')
    expect(fmtMs(null)).toBe('–')
  })
})

describe('cx', () => {
  it('joins truthy classes', () => {
    expect(cx('a', false, 'b', null, undefined)).toBe('a b')
  })
})
