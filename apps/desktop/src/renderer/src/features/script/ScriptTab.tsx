import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useVirtualizer } from '@tanstack/react-virtual'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, getConnection } from '../../api/client'
import { useLines, useSpeakers } from '../../api/hooks'
import { useEngines } from '../../api/queries'
import { EMOTIONS, type Emotion, type Line, type LineStatus, type Project } from '../../api/types'
import { Icon } from '../../components/icons'
import { Button, Chip, Empty, IconButton, Input, Select, Spinner, cx } from '../../components/ui'
import { usePlayer } from '../../audio/player'
import { toast } from '../../stores/ui'
import { flushScript, useScript, type Op } from '../project/useScript'
import { useTransport } from '../project/transport'
import { CastPanel } from './CastPanel'
import { Inspector } from './Inspector'
import { LineRow } from './LineRow'
import { ImportDialog } from './ImportDialog'
import { bulkUpdateOps, chapterIndex, type BulkPatch } from './bulk'
import { SceneButton, SceneStrip } from './ScenePanel'

type Filter = 'all' | 'unrendered' | 'failed' | string

export function ScriptTab({ pid, project }: { pid: string; project: Project }) {
  const lines = useLines(pid)
  const speakers = useSpeakers(pid)
  const qc = useQueryClient()
  const script = useScript(pid)
  const { playFrom } = useTransport(pid)
  const activeId = usePlayer((s) => s.activeId)
  const [selected, setSelected] = useState<string | null>(null)
  const [multi, setMulti] = useState<Set<string>>(new Set())
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [importOpen, setImportOpen] = useState(false)
  const [focusId, setFocusId] = useState<string | null>(null)
  const parentRef = useRef<HTMLDivElement>(null)

  const all = useMemo(() => lines.data ?? [], [lines.data])
  const spk = useMemo(() => speakers.data ?? [], [speakers.data])
  const visible = useMemo(() => {
    const q = query.trim().toLowerCase()
    return all.filter((l) => {
      if (q && !l.text.toLowerCase().includes(q)) return false
      if (filter === 'unrendered') return ['draft', 'stale', 'error'].includes(l.status) && (l.kind === 'speech' || l.kind === 'backchannel')
      if (filter === 'failed') return l.status === 'qa_failed' || l.status === 'error'
      if (filter !== 'all') return l.speaker_id === filter
      return true
    })
  }, [all, query, filter])

  const virt = useVirtualizer({
    count: visible.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 44,
    overscan: 12,
    getItemKey: (i) => visible[i]?.id ?? i
  })

  // follow playback
  useEffect(() => {
    if (!activeId) return
    const i = visible.findIndex((l) => l.id === activeId)
    if (i >= 0) virt.scrollToIndex(i, { align: 'auto' })
  }, [activeId, visible, virt])

  const nextSpeaker = useCallback(
    (current: string | null, dir = 1): string | null => {
      if (!spk.length) return null
      const i = spk.findIndex((s) => s.id === current)
      return spk[(i + dir + spk.length) % spk.length].id
    },
    [spk]
  )

  const addLine = useCallback(
    (afterId: string | null, fields: Partial<Line> = {}) => {
      const id = script.newId()
      const prev = afterId ? all.find((l) => l.id === afterId) : all[all.length - 1]
      const speaker = fields.speaker_id !== undefined ? fields.speaker_id : spk.length >= 2 ? nextSpeaker(prev?.speaker_id ?? null) : (prev?.speaker_id ?? spk[0]?.id ?? null)
      const op: Op = { op: 'insert', id, after_id: afterId ?? prev?.id ?? null, kind: 'speech', speaker_id: speaker, text: '', ...fields } as Op
      script.apply([op])
      setSelected(id)
      setFocusId(id)
      return id
    },
    [script, all, spk, nextSpeaker]
  )

  const render = useMutation({
    mutationFn: async (ids: string[]) => {
      await flushScript(pid, qc)
      return api.post<{ queued: number }>(`/projects/${pid}/render`, { line_ids: ids, only_stale: false })
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['project', pid, 'lines'] }),
    onError: (e) => toast.error('Cannot render', errorMessage(e))
  })
  const regenerate = useMutation({
    mutationFn: async (id: string) => {
      await flushScript(pid, qc)
      return api.post(`/lines/${id}/regenerate`, { seed: 'new' })
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['project', pid, 'lines'] }),
    onError: (e) => toast.error('Cannot regenerate', errorMessage(e))
  })

  const exportScript = async (format: 'txt' | 'docx'): Promise<void> => {
    await script.flush()
    const c = getConnection()
    const res = await fetch(`${c.url}/api/v1/projects/${pid}/export-script?format=${format}`, { headers: { Authorization: `Bearer ${c.token}` } })
    const blob = await res.blob()
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `${project.name}.${format}`
    a.click()
    URL.revokeObjectURL(a.href)
  }

  // global shortcuts within the script tab
  useEffect(() => {
    const onKey = (e: KeyboardEvent): void => {
      const target = e.target as HTMLElement
      const typing = target.tagName === 'TEXTAREA' || target.tagName === 'INPUT'
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !e.shiftKey && !typing) {
        e.preventDefault()
        script.undo()
      } else if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === 'y' || (e.key.toLowerCase() === 'z' && e.shiftKey)) && !typing) {
        e.preventDefault()
        script.redo()
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f') {
        e.preventDefault()
        document.getElementById('script-search')?.focus()
      } else if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key === 'Enter') {
        e.preventDefault()
        void flushScript(pid, qc).then(() => api.post(`/projects/${pid}/render`, { only_stale: true }).then(() => qc.invalidateQueries({ queryKey: ['project', pid, 'lines'] })).catch((err) => toast.error('Cannot render', errorMessage(err))))
      } else if (e.key === ' ' && !typing) {
        e.preventDefault()
        const st = usePlayer.getState()
        if (st.playing) st.stop()
        else void playFrom(selected ? { lineId: selected } : { ms: st.positionMs })
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [script, pid, qc, playFrom, selected])

  const selectedLine = all.find((l) => l.id === selected) ?? null
  const counts = useMemo(() => {
    const c: Record<LineStatus, number> = { draft: 0, stale: 0, queued: 0, rendering: 0, ready: 0, qa_failed: 0, error: 0 }
    for (const l of all) if (l.kind === 'speech' || l.kind === 'backchannel') c[l.status]++
    return c
  }, [all])

  const engines = useEngines()
  const cloneEngines = (engines.data ?? []).filter((e) => e.capabilities?.clone && e.kind !== 'tools')
  const chapters = useMemo(() => chapterIndex(all), [all])

  const bulk = (patch: BulkPatch): void => {
    const ops = bulkUpdateOps(all, multi, patch)
    if (ops.length) script.apply(ops)
  }

  const jumpToChapter = (id: string): void => {
    // clear search/filters so the chapter marker is in the list, then scroll to it
    setQuery('')
    setFilter('all')
    setSelected(id)
    const i = all.findIndex((l) => l.id === id)
    if (i >= 0) requestAnimationFrame(() => virt.scrollToIndex(i, { align: 'start' }))
  }

  return (
    <div className="flex-1 min-w-0 flex">
      <CastPanel pid={pid} speakers={spk} lines={all} />
      <div className="flex-1 min-w-0 flex flex-col">
        <div className="h-11 shrink-0 border-b border-border flex items-center gap-2 px-3">
          <div className="relative">
            <Icon.Search size={13} className="absolute left-2.5 top-2.5 text-faint" />
            <Input id="script-search" placeholder="Search script… (Ctrl+F)" value={query} onChange={(e) => setQuery(e.target.value)} className="pl-8 w-56 h-8" />
          </div>
          <Chip active={filter === 'all'} onClick={() => setFilter('all')}>
            All
          </Chip>
          <Chip active={filter === 'unrendered'} onClick={() => setFilter('unrendered')}>
            To render {counts.draft + counts.stale + counts.error || ''}
          </Chip>
          <Chip active={filter === 'failed'} onClick={() => setFilter('failed')}>
            Failed {counts.qa_failed + counts.error || ''}
          </Chip>
          {spk.map((s) => (
            <Chip key={s.id} active={filter === s.id} onClick={() => setFilter(filter === s.id ? 'all' : s.id)}>
              <span className="inline-block h-2 w-2 rounded-full mr-1.5" style={{ background: s.color }} />
              {s.name}
            </Chip>
          ))}
          <div className="flex-1" />
          {chapters.length > 0 && (
            <Select
              ariaLabel="Jump to chapter"
              className="h-8 w-44"
              value=""
              onChange={(v) => v && jumpToChapter(v)}
              options={[{ value: '', label: `Chapters (${chapters.length})…` }, ...chapters.map((c) => ({ value: c.id, label: `${c.title} · ${c.lineCount}` }))]}
            />
          )}
          {counts.qa_failed > 0 && (
            <Button size="sm" variant="ghost" onClick={() => render.mutate(all.filter((l) => l.status === 'qa_failed').map((l) => l.id))}>
              Re-render failed
            </Button>
          )}
          <IconButton label="Undo (Ctrl+Z)" onClick={script.undo}>
            <Icon.Undo size={15} />
          </IconButton>
          <IconButton label="Redo (Ctrl+Y)" onClick={script.redo}>
            <Icon.Redo size={15} />
          </IconButton>
          <Button size="sm" icon={<Icon.Upload size={13} />} onClick={() => setImportOpen(true)}>
            Import
          </Button>
          <Button size="sm" variant="ghost" icon={<Icon.Download size={13} />} onClick={() => void exportScript('txt')}>
            .txt
          </Button>
          <Button size="sm" variant="ghost" onClick={() => void exportScript('docx')}>
            .docx
          </Button>
        </div>
        {multi.size > 1 && (
          <div className="h-10 shrink-0 bg-accent/10 border-b border-accent/30 flex items-center gap-2 px-3 text-sm">
            <span>{multi.size} lines selected</span>
            <span className="text-muted">Set speaker:</span>
            {spk.map((s) => (
              <Chip key={s.id} onClick={() => bulk({ speaker_id: s.id })}>
                {s.name}
              </Chip>
            ))}
            <Select
              ariaLabel="Set emotion for selected lines"
              className="h-7 w-32"
              value=""
              onChange={(v) => v && bulk({ emotion: v as Emotion })}
              options={[{ value: '', label: 'Emotion…' }, ...EMOTIONS.map((e) => ({ value: e, label: e }))]}
            />
            <Select
              ariaLabel="Set engine for selected lines"
              className="h-7 w-40"
              value=""
              onChange={(v) => v && bulk({ engine_override: v === 'default' ? '' : v })}
              options={[
                { value: '', label: 'Engine…' },
                { value: 'default', label: 'Speaker default' },
                ...cloneEngines.map((e) => ({ value: e.id, label: e.name, disabled: !(e.status === 'available' || e.status === 'running') }))
              ]}
            />
            <Button size="sm" onClick={() => render.mutate([...multi])}>
              Render selected
            </Button>
            <SceneButton pid={pid} lineIds={[...multi]} />
            <Button
              size="sm"
              variant="danger"
              onClick={() => {
                script.apply([...multi].map((id) => ({ op: 'delete', id }) as Op))
                setMulti(new Set())
              }}
            >
              Delete
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setMulti(new Set())}>
              Clear
            </Button>
          </div>
        )}
        <SceneStrip pid={pid} linesUpdatedAt={lines.dataUpdatedAt} />
        <div ref={parentRef} className="flex-1 overflow-auto" role="list" aria-label="Script lines">
          {lines.isLoading && (
            <div className="p-6">
              <Spinner />
            </div>
          )}
          {lines.data && all.length === 0 && (
            <Empty
              icon={<Icon.List size={36} />}
              title="Empty script"
              action={
                <div className="flex gap-2">
                  <Button variant="primary" icon={<Icon.Plus size={14} />} onClick={() => addLine(null)}>
                    Write the first line
                  </Button>
                  <Button icon={<Icon.Upload size={14} />} onClick={() => setImportOpen(true)}>
                    Import a script
                  </Button>
                </div>
              }
            >
              Type lines and pick who says them. <span className="mono text-xs">Enter</span> adds a line, <span className="mono text-xs">Tab</span> switches speaker,{' '}
              <span className="mono text-xs">[</span> inserts a laugh or a delivery cue like <span className="mono text-xs">[slower, deliberate]</span>, <span className="mono text-xs">Ctrl+Enter</span> renders and plays.
            </Empty>
          )}
          <div style={{ height: virt.getTotalSize(), position: 'relative' }}>
            {virt.getVirtualItems().map((vi) => {
              const line = visible[vi.index]
              return (
                <div key={vi.key} data-index={vi.index} ref={virt.measureElement} style={{ position: 'absolute', top: 0, left: 0, right: 0, transform: `translateY(${vi.start}px)` }}>
                  <LineRow
                    line={line}
                    index={vi.index}
                    speakers={spk}
                    selected={selected === line.id}
                    multiSelected={multi.has(line.id)}
                    playing={activeId === line.id}
                    autoFocus={focusId === line.id}
                    onFocused={() => setFocusId(null)}
                    onSelect={(e) => {
                      if (e?.shiftKey || e?.ctrlKey || e?.metaKey) {
                        const next = new Set(multi)
                        if (selected && !next.size) next.add(selected)
                        if (next.has(line.id)) next.delete(line.id)
                        else next.add(line.id)
                        setMulti(next)
                      } else if (multi.size) setMulti(new Set())
                      setSelected(line.id)
                    }}
                    onChange={(fields) => script.apply([{ op: 'update', id: line.id, ...fields }])}
                    onEnter={() => addLine(line.id)}
                    onDeleteEmpty={() => {
                      const i = all.findIndex((l) => l.id === line.id)
                      script.apply([{ op: 'delete', id: line.id }])
                      const prev = all[i - 1]
                      if (prev) {
                        setSelected(prev.id)
                        setFocusId(prev.id)
                      }
                    }}
                    onNavigate={(dir) => {
                      const i = visible.findIndex((l) => l.id === line.id)
                      const target = visible[i + dir]
                      if (target) {
                        setSelected(target.id)
                        setFocusId(target.id)
                        virt.scrollToIndex(i + dir, { align: 'auto' })
                      }
                    }}
                    onMove={(dir) => {
                      const i = all.findIndex((l) => l.id === line.id)
                      const j = i + dir
                      if (j < 0 || j >= all.length) return
                      const afterId = dir < 0 ? (all[j - 1]?.id ?? null) : all[j].id
                      script.apply([{ op: 'move', id: line.id, after_id: afterId }])
                      setFocusId(line.id)
                    }}
                    onDropLine={(draggedId) => {
                      if (draggedId !== line.id) script.apply([{ op: 'move', id: draggedId, after_id: line.id }])
                    }}
                    onCycleSpeaker={(dir) => script.apply([{ op: 'update', id: line.id, speaker_id: nextSpeaker(line.speaker_id, dir) }])}
                    onRender={() => render.mutate([line.id])}
                    onRegenerate={() => regenerate.mutate(line.id)}
                    onDuplicate={() => addLine(line.id, { text: line.text, speaker_id: line.speaker_id, delivery: line.delivery, kind: line.kind })}
                    onPlay={() => void playFrom({ lineId: line.id })}
                    onUndo={script.undo}
                    onRedo={script.redo}
                  />
                </div>
              )
            })}
          </div>
          {all.length > 0 && (
            <div className="p-3 flex gap-2">
              <Button size="sm" variant="ghost" icon={<Icon.Plus size={13} />} onClick={() => addLine(all[all.length - 1]?.id ?? null)}>
                Add line
              </Button>
              <Button size="sm" variant="ghost" onClick={() => addLine(all[all.length - 1]?.id ?? null, { kind: 'chapter', text: 'New chapter', speaker_id: null })}>
                Add chapter
              </Button>
              <Button size="sm" variant="ghost" onClick={() => addLine(all[all.length - 1]?.id ?? null, { kind: 'pause', speaker_id: null, cue: { ms: 1000 } })}>
                Add pause
              </Button>
            </div>
          )}
        </div>
      </div>
      <Inspector
        pid={pid}
        line={selectedLine}
        lines={all}
        speakers={spk}
        onChange={(fields) => selectedLine && script.apply([{ op: 'update', id: selectedLine.id, ...fields }])}
        onRegenerate={() => selectedLine && regenerate.mutate(selectedLine.id)}
        onRender={() => selectedLine && render.mutate([selectedLine.id])}
        onAddBackchannel={(speakerId, text) => {
          if (!selectedLine) return
          addLine(selectedLine.id, { kind: 'backchannel', speaker_id: speakerId, text, parent_line_id: selectedLine.id, anchor_ratio: 0.6 })
        }}
      />
      <ImportDialog pid={pid} open={importOpen} onClose={() => setImportOpen(false)} afterId={selected} hasLines={all.length > 0} />
      <span className={cx('hidden')}>{project.id}</span>
    </div>
  )
}
