/** Client-side sortable IDs (ULID-like) so inserted lines can be edited before the server round-trip. */
const ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'
let lastMs = 0
let counter = 0

export function newId(): string {
  let ms = Date.now()
  if (ms <= lastMs) {
    ms = lastMs
    counter++
  } else {
    lastMs = ms
    counter = 0
  }
  let time = ''
  let t = ms
  for (let i = 0; i < 10; i++) {
    time = ALPHABET[t % 32] + time
    t = Math.floor(t / 32)
  }
  const rand = crypto.getRandomValues(new Uint8Array(16))
  let r = ''
  for (let i = 0; i < 16; i++) r += ALPHABET[(rand[i] + (i === 15 ? counter : 0)) % 32]
  return time + r
}
