/** Script tools (MASTER_PROMPT §12 Phase 10): bulk edits over selected lines and the chapter navigator. */
import type { Emotion, Line } from '../../api/types'
import type { Op } from '../project/useScript'

export interface BulkPatch {
  speaker_id?: string
  /** '' clears the override (back to the speaker's default engine). */
  engine_override?: string
  emotion?: Emotion
}

const isVoiced = (l: Line): boolean => l.kind === 'speech' || l.kind === 'backchannel'

/** Update ops for the selected lines. Only voiced lines are touched; emotion merges into each line's delivery. */
export function bulkUpdateOps(lines: Line[], ids: Iterable<string>, patch: BulkPatch): Op[] {
  const wanted = new Set(ids)
  const ops: Op[] = []
  for (const l of lines) {
    if (!wanted.has(l.id) || !isVoiced(l)) continue
    const op: Op = { op: 'update', id: l.id }
    if (patch.speaker_id !== undefined) op.speaker_id = patch.speaker_id
    if (patch.engine_override !== undefined) op.engine_override = patch.engine_override || null
    if (patch.emotion !== undefined) op.delivery = { ...(l.delivery ?? {}), emotion: patch.emotion }
    ops.push(op)
  }
  return ops
}

export interface ChapterEntry {
  id: string
  title: string
  /** Voiced lines until the next chapter. */
  lineCount: number
}

export function chapterIndex(lines: Line[]): ChapterEntry[] {
  const out: ChapterEntry[] = []
  for (const l of lines) {
    if (l.kind === 'chapter') out.push({ id: l.id, title: l.text.trim() || 'Untitled chapter', lineCount: 0 })
    else if (out.length && isVoiced(l)) out[out.length - 1].lineCount++
  }
  return out
}
