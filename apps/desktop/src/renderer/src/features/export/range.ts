/** Export range helpers: "m:ss", "h:mm:ss" or plain seconds (decimals allowed) <-> milliseconds. */

export function parseTime(text: string): number | null {
  const t = text.trim()
  if (!t) return null
  const parts = t.split(':')
  if (parts.length > 3 || parts.some((p) => !/^\d+(\.\d+)?$/.test(p))) return null
  let seconds = 0
  for (const p of parts) seconds = seconds * 60 + Number(p)
  return Math.round(seconds * 1000)
}

export function formatTime(ms: number): string {
  const total = Math.max(0, Math.round(ms / 100) / 10)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const ss = (s < 10 ? '0' : '') + (Number.isInteger(s) ? String(s) : s.toFixed(1))
  return h ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`
}

/** [start, end] in ms, or an error message for the UI. */
export function rangeFrom(start: string, end: string, durationMs: number): { range: [number, number] } | { error: string } {
  const a = parseTime(start)
  const b = parseTime(end)
  if (a == null || b == null) return { error: 'Use times like 1:30 or 90' }
  if (b - a < 1000) return { error: 'The end must be at least 1 second after the start' }
  if (a >= durationMs) return { error: `The episode is only ${formatTime(durationMs)} long` }
  return { range: [a, Math.min(b, durationMs)] }
}
