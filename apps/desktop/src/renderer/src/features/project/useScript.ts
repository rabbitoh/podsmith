/**
 * Script editing state: optimistic line ops against the React Query cache, debounced batch sync to the
 * backend, and an undo/redo stack (200 steps) of inverse ops (MASTER_PROMPT §6.6).
 */
import { useCallback, useEffect, useMemo, useRef } from 'react'
import { useQueryClient, type QueryClient } from '@tanstack/react-query'
import { api, errorMessage } from '../../api/client'
import type { Line } from '../../api/types'
import { newId } from '../../lib/id'
import { toast } from '../../stores/ui'

export type LineFields = Partial<Pick<Line, 'kind' | 'speaker_id' | 'text' | 'delivery' | 'gap_ms' | 'parent_line_id' | 'anchor_ratio' | 'pinned_start_ms' | 'engine_override' | 'seed' | 'cue'>>

export type Op =
  | ({ op: 'insert'; id: string; after_id?: string | null; sort?: number } & LineFields)
  | ({ op: 'update'; id: string } & LineFields)
  | { op: 'delete'; id: string }
  | { op: 'move'; id: string; after_id?: string | null; sort?: number }

const RENDER_FIELDS = ['text', 'delivery', 'speaker_id', 'engine_override', 'seed', 'kind'] as const

interface Stack {
  undo: { ops: Op[]; inverse: Op[]; t?: number }[]
  redo: { ops: Op[]; inverse: Op[]; t?: number }[]
  pending: Op[]
  timer: ReturnType<typeof setTimeout> | null
  flushing: Promise<void> | null
}

const stacks = new Map<string, Stack>()
function stackFor(pid: string): Stack {
  let s = stacks.get(pid)
  if (!s) {
    s = { undo: [], redo: [], pending: [], timer: null, flushing: null }
    stacks.set(pid, s)
  }
  return s
}

function sortBetween(lines: Line[], afterId: string | null | undefined): number {
  if (afterId == null) return lines.length ? lines[0].sort - 1024 : 1024
  const i = lines.findIndex((l) => l.id === afterId)
  if (i < 0) return (lines[lines.length - 1]?.sort ?? 0) + 1024
  const next = lines[i + 1]
  return next ? (lines[i].sort + next.sort) / 2 : lines[i].sort + 1024
}

export function applyLocal(lines: Line[], ops: Op[], projectId: string): Line[] {
  let out = [...lines]
  for (const op of ops) {
    if (op.op === 'insert') {
      const { op: _o, id, after_id, sort, ...fields } = op
      const line: Line = {
        id,
        project_id: projectId,
        sort: sort ?? (after_id !== undefined ? sortBetween(out, after_id) : (out[out.length - 1]?.sort ?? 0) + 1024),
        kind: 'speech',
        speaker_id: null,
        text: '',
        delivery: {},
        gap_ms: null,
        parent_line_id: null,
        anchor_ratio: null,
        pinned_start_ms: null,
        engine_override: null,
        seed: null,
        selected_take_id: null,
        status: 'draft',
        cue: null,
        take: null,
        take_count: 0,
        ...fields
      }
      out.push(line)
      out.sort((a, b) => a.sort - b.sort)
    } else if (op.op === 'update') {
      const { op: _o, id, ...fields } = op
      out = out.map((l) => {
        if (l.id !== id) return l
        const changesRender = RENDER_FIELDS.some((k) => k in fields && JSON.stringify(fields[k as keyof LineFields]) !== JSON.stringify(l[k]))
        const status = changesRender && ['ready', 'qa_failed', 'error', 'queued', 'rendering'].includes(l.status) ? 'stale' : l.status
        return { ...l, ...fields, status } as Line
      })
    } else if (op.op === 'delete') {
      out = out.filter((l) => l.id !== op.id).map((l) => (l.parent_line_id === op.id ? { ...l, parent_line_id: null } : l))
    } else if (op.op === 'move') {
      const without = out.filter((l) => l.id !== op.id)
      const moving = out.find((l) => l.id === op.id)
      if (!moving) continue
      const sort = op.sort ?? sortBetween(without, op.after_id)
      out = [...without, { ...moving, sort }].sort((a, b) => a.sort - b.sort)
    }
  }
  return out
}

/** Inverse ops computed against the state *before* applying `ops`. */
export function inverseOf(lines: Line[], ops: Op[]): Op[] {
  const inv: Op[] = []
  let state = lines
  for (const op of ops) {
    if (op.op === 'insert') inv.unshift({ op: 'delete', id: op.id })
    else if (op.op === 'delete') {
      const l = state.find((x) => x.id === op.id)
      if (l) {
        inv.unshift({
          op: 'insert',
          id: l.id,
          sort: l.sort,
          kind: l.kind,
          speaker_id: l.speaker_id,
          text: l.text,
          delivery: l.delivery,
          gap_ms: l.gap_ms,
          parent_line_id: l.parent_line_id,
          anchor_ratio: l.anchor_ratio,
          pinned_start_ms: l.pinned_start_ms,
          engine_override: l.engine_override,
          seed: l.seed,
          cue: l.cue
        })
      }
    } else if (op.op === 'update') {
      const l = state.find((x) => x.id === op.id)
      if (l) {
        const prev: Record<string, unknown> = {}
        for (const k of Object.keys(op)) if (k !== 'op' && k !== 'id') prev[k] = l[k as keyof Line]
        inv.unshift({ op: 'update', id: op.id, ...(prev as LineFields) })
      }
    } else if (op.op === 'move') {
      const l = state.find((x) => x.id === op.id)
      if (l) inv.unshift({ op: 'move', id: op.id, sort: l.sort })
    }
    state = applyLocal(state, [op], lines[0]?.project_id ?? '')
  }
  return inv
}

async function flush(pid: string, qc: QueryClient): Promise<void> {
  const st = stackFor(pid)
  if (st.timer) {
    clearTimeout(st.timer)
    st.timer = null
  }
  if (st.flushing) await st.flushing
  if (!st.pending.length) return
  const ops = st.pending
  st.pending = []
  st.flushing = (async () => {
    try {
      await api.patch(`/projects/${pid}/lines/batch`, { ops: normalizeForServer(ops) })
    } catch (e) {
      toast.error('Could not save script changes', errorMessage(e))
      await qc.invalidateQueries({ queryKey: ['project', pid, 'lines'] })
    } finally {
      st.flushing = null
      void qc.invalidateQueries({ queryKey: ['project', pid, 'timeline'] })
    }
  })()
  await st.flushing
}

/** Merge consecutive updates of the same line; drop ops on lines inserted+deleted in the same batch. */
function normalizeForServer(ops: Op[]): Op[] {
  const out: Op[] = []
  for (const op of ops) {
    const last = out[out.length - 1]
    if (op.op === 'update' && last && last.op === 'update' && last.id === op.id) {
      out[out.length - 1] = { ...last, ...op }
    } else out.push(op)
  }
  return out
}

/** Commit the focused editor field and push all pending script ops before render/export actions. */
export async function flushScript(pid: string, qc: QueryClient): Promise<void> {
  const el = document.activeElement as HTMLElement | null
  if (el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT')) el.blur()
  await new Promise((r) => setTimeout(r, 0))
  await flush(pid, qc)
}

export function useScript(pid: string) {
  const qc = useQueryClient()
  const key = useMemo(() => ['project', pid, 'lines'], [pid])
  const qcRef = useRef(qc)
  qcRef.current = qc

  useEffect(() => {
    const onUnload = (): void => void flush(pid, qcRef.current)
    window.addEventListener('beforeunload', onUnload)
    return () => {
      window.removeEventListener('beforeunload', onUnload)
      void flush(pid, qcRef.current)
    }
  }, [pid])

  const apply = useCallback(
    (ops: Op[], opts: { record?: boolean; immediate?: boolean } = {}) => {
      const st = stackFor(pid)
      const before = qc.getQueryData<Line[]>(key) ?? []
      if (opts.record !== false) {
        const last = st.undo[st.undo.length - 1]
        const now = Date.now()
        const sameEdit =
          last && now - (last as { t?: number }).t! < 800 && ops.length === 1 && last.ops.length === 1 &&
          ops[0].op === 'update' && last.ops[0].op === 'update' && ops[0].id === last.ops[0].id &&
          Object.keys(ops[0]).sort().join() === Object.keys(last.ops[0]).sort().join()
        if (sameEdit) {
          last.ops = ops // coalesce slider drags / rapid edits into one undo step
          ;(last as { t?: number }).t = now
        } else {
          st.undo.push({ ops, inverse: inverseOf(before, ops), t: now } as Stack['undo'][number])
          if (st.undo.length > 200) st.undo.shift()
        }
        st.redo = []
      }
      qc.setQueryData<Line[]>(key, applyLocal(before, ops, pid))
      st.pending.push(...ops)
      if (st.timer) clearTimeout(st.timer)
      if (opts.immediate) void flush(pid, qc)
      else st.timer = setTimeout(() => void flush(pid, qc), 400)
    },
    [pid, qc, key]
  )

  const undo = useCallback(() => {
    const st = stackFor(pid)
    const entry = st.undo.pop()
    if (!entry) return
    st.redo.push(entry)
    apply(entry.inverse, { record: false })
  }, [pid, apply])

  const redo = useCallback(() => {
    const st = stackFor(pid)
    const entry = st.redo.pop()
    if (!entry) return
    st.undo.push(entry)
    apply(entry.ops, { record: false })
  }, [pid, apply])

  return {
    apply,
    undo,
    redo,
    flush: () => flush(pid, qc),
    newId,
    canUndo: () => stackFor(pid).undo.length > 0,
    canRedo: () => stackFor(pid).redo.length > 0
  }
}
