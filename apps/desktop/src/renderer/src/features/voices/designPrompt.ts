/** Voice design prompt helpers: quick-add phrases edit the user's own prompt instead of replacing it. */

export const QUICK_ADD: Record<string, string[]> = {
  Who: ['young man', 'young woman', 'middle-aged man', 'middle-aged woman', 'elderly man', 'elderly woman', 'child-like'],
  Pitch: ['very deep voice', 'low voice', 'high voice', 'very high, light voice'],
  Texture: ['gravelly', 'breathy', 'raspy', 'smooth', 'nasal', 'husky', 'booming and resonant', 'thin and reedy'],
  Mood: ['warm and friendly', 'calm', 'menacing', 'mischievous', 'weary', 'regal and commanding', 'nervous', 'joyful'],
  Character: ['ancient and weathered', 'otherworldly and ethereal', 'larger-than-life', 'sly and scheming', 'hushed, almost whispering'],
  Pace: ['slow and deliberate', 'natural pace', 'fast and excitable'],
  Accent: ['British accent', 'American accent', 'Australian accent', 'Irish accent', 'Scottish accent']
}

export const EXAMPLES: { label: string; prompt: string; line: string }[] = [
  {
    label: 'Ancient giant',
    prompt: 'An enormous ancient man with a very deep, slow, booming voice, gravelly and resonant, speaking with weary authority.',
    line: 'Little traveller, you have walked a long way to wake me from my sleep.'
  },
  {
    label: 'Fae trickster',
    prompt: 'A young woman with a light, airy, high voice, quick and playful, with a mischievous, teasing smile in every word.',
    line: 'Oh, you want the path home? It costs only a secret. A small one. Probably.'
  },
  {
    label: 'Dark sorcerer',
    prompt: 'A middle-aged man with a low, smooth, menacing voice, hushed and deliberate, every word precise and cold.',
    line: 'You came here for answers. Most who do leave with only questions.'
  }
]

function split(prompt: string): string[] {
  return prompt
    .split(',')
    .map((p) => p.trim())
    .filter(Boolean)
}

/** Is this quick-add phrase already in the prompt (case-insensitive)? */
export function hasPhrase(prompt: string, phrase: string): boolean {
  return prompt.toLowerCase().includes(phrase.toLowerCase())
}

/** Add the phrase (comma-separated) or, if present, remove it, keeping everything else the user wrote. */
export function togglePhrase(prompt: string, phrase: string): string {
  if (hasPhrase(prompt, phrase)) {
    const lower = phrase.toLowerCase()
    return split(prompt)
      .map((p) => (p.toLowerCase() === lower ? '' : p.replace(new RegExp(phrase.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'i'), '').replace(/\s{2,}/g, ' ').trim()))
      .filter(Boolean)
      .join(', ')
  }
  const base = prompt.trim().replace(/[.,]\s*$/, '')
  return base ? `${base}, ${phrase}` : phrase
}

const NAMING_PHRASE = /\b(sounds? like|voice of|impression of|imitat\w*|impersonat\w*)\b/i
const FROM_TITLE = /\bfrom (the )?[A-Z][a-z]+( [A-Z][a-z]+)*\b/ // "from Lord of the Rings" (a capitalised title)

/** Prompts that lean on a named person or character: engines don't know them, and Podsmith won't imitate real people. */
export function namesSomeone(prompt: string): boolean {
  return NAMING_PHRASE.test(prompt) || FROM_TITLE.test(prompt)
}
