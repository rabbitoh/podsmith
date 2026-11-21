import { describe, expect, it } from 'vitest'
import { hasPhrase, namesSomeone, togglePhrase } from './designPrompt'

describe('togglePhrase', () => {
  it('appends to the user prompt without replacing it', () => {
    expect(togglePhrase('', 'gravelly')).toBe('gravelly')
    expect(togglePhrase('An ancient giant with a slow voice.', 'gravelly')).toBe('An ancient giant with a slow voice, gravelly')
  })
  it('removes a phrase and keeps the rest', () => {
    const p = togglePhrase(togglePhrase('An ancient giant', 'very deep voice'), 'gravelly')
    expect(hasPhrase(p, 'very deep voice')).toBe(true)
    expect(togglePhrase(p, 'very deep voice')).toBe('An ancient giant, gravelly')
  })
  it('is case-insensitive', () => {
    expect(hasPhrase('A GRAVELLY old voice', 'gravelly')).toBe(true)
    expect(togglePhrase('A GRAVELLY old voice', 'gravelly')).toBe('A old voice')
  })
})

describe('namesSomeone', () => {
  it('flags prompts that rely on a named person or character', () => {
    expect(namesSomeone('Sounds like David Attenborough narrating')).toBe(true)
    expect(namesSomeone('Frodo from Lord of the Rings')).toBe(true)
    expect(namesSomeone('An elderly British man, warm baritone, slow and reverent')).toBe(false)
    expect(namesSomeone('a voice from an old radio')).toBe(false)
  })
})
