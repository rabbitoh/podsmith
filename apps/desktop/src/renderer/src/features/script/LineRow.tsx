import { useEffect, useLayoutEffect, useRef, useState, type MouseEvent as ReactMouseEvent } from 'react'
import type { Line, Speaker } from '../../api/types'
import { DELIVERY_CUES, NONVERBAL_TAGS } from '../../api/types'
import { Icon } from '../../components/icons'
import { Badge, IconButton, Spinner, cx } from '../../components/ui'
import type { LineFields } from '../project/useScript'

interface Props {
  line: Line
  index: number
  speakers: Speaker[]
  selected: boolean
  multiSelected: boolean
  playing: boolean
  autoFocus: boolean
  onFocused: () => void
  onSelect: (e?: ReactMouseEvent | KeyboardEvent) => void
  onChange: (fields: LineFields) => void
  onEnter: () => void
  onDeleteEmpty: () => void
  onNavigate: (dir: -1 | 1) => void
  onMove: (dir: -1 | 1) => void
  onDropLine: (draggedId: string) => void
  onCycleSpeaker: (dir: 1 | -1) => void
  onRender: () => void
  onRegenerate: () => void
  onDuplicate: () => void
  onPlay: () => void
  onUndo: () => void
  onRedo: () => void
}

const STATUS_DOT: Record<string, { cls: string; label: string }> = {
  draft: { cls: 'bg-faint', label: 'Not rendered' },
  stale: { cls: 'bg-warning', label: 'Changed since render' },
  queued: { cls: 'bg-info', label: 'Queued' },
  rendering: { cls: 'bg-accent animate-pulse', label: 'Rendering' },
  ready: { cls: 'bg-success', label: 'Rendered' },
  qa_failed: { cls: 'bg-danger', label: 'Failed quality check' },
  error: { cls: 'bg-danger', label: 'Error' }
}

function LineRowImpl(p: Props) {
  const { line, speakers, selected } = p
  const [text, setText] = useState(line.text)
  const [tagMenu, setTagMenu] = useState<{ open: boolean; filter: string; index: number }>({ open: false, filter: '', index: 0 })
  const ta = useRef<HTMLTextAreaElement>(null)
  const commitTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const speaker = speakers.find((s) => s.id === line.speaker_id)

  useEffect(() => {
    if (document.activeElement !== ta.current) setText(line.text)
  }, [line.text])

  useLayoutEffect(() => {
    const el = ta.current
    if (!el) return
    el.style.height = '0px'
    el.style.height = `${el.scrollHeight}px`
  }, [text])

  useEffect(() => {
    if (p.autoFocus && ta.current) {
      ta.current.focus()
      const len = ta.current.value.length
      ta.current.setSelectionRange(len, len)
      p.onFocused()
    }
  }, [p.autoFocus, p])

  const commit = (value: string): void => {
    if (commitTimer.current) clearTimeout(commitTimer.current)
    if (value !== line.text) p.onChange({ text: value })
  }

  const scheduleCommit = (value: string): void => {
    if (commitTimer.current) clearTimeout(commitTimer.current)
    commitTimer.current = setTimeout(() => commit(value), 700)
  }

  const tagOptions: string[] = [...NONVERBAL_TAGS, ...DELIVERY_CUES].filter((t) => t.startsWith(tagMenu.filter.toLowerCase()))
  const isCue = (t: string): boolean => (DELIVERY_CUES as readonly string[]).includes(t)

  const insertTag = (tag: string): void => {
    const el = ta.current
    if (!el) return
    const pos = el.selectionStart
    const before = text.slice(0, pos).replace(/\[[a-z ]*$/i, '')
    const after = text.slice(pos)
    const next = `${before}[${tag}]${after.startsWith(' ') ? '' : ' '}${after}`
    setText(next)
    commit(next)
    setTagMenu({ open: false, filter: '', index: 0 })
    requestAnimationFrame(() => {
      const caret = before.length + tag.length + 3
      el.setSelectionRange(caret, caret)
    })
  }

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>): void => {
    const el = e.currentTarget
    if (tagMenu.open) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault()
        const n = tagOptions.length || 1
        setTagMenu((m) => ({ ...m, index: (m.index + (e.key === 'ArrowDown' ? 1 : n - 1)) % n }))
        return
      }
      if ((e.key === 'Enter' || e.key === 'Tab') && tagOptions.length) {
        e.preventDefault()
        insertTag(tagOptions[tagMenu.index] ?? tagOptions[0])
        return
      }
      if (e.key === 'Escape') {
        setTagMenu({ open: false, filter: '', index: 0 })
        return
      }
    }
    const mod = e.ctrlKey || e.metaKey
    if (e.key === 'Enter' && mod) {
      e.preventDefault()
      commit(el.value)
      p.onRender()
    } else if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      commit(el.value)
      p.onEnter()
    } else if (e.key === 'Tab' && line.kind !== 'chapter') {
      e.preventDefault()
      commit(el.value)
      p.onCycleSpeaker(e.shiftKey ? -1 : 1)
    } else if (e.key === 'Backspace' && el.value === '' ) {
      e.preventDefault()
      p.onDeleteEmpty()
    } else if (e.altKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
      e.preventDefault()
      commit(el.value)
      p.onMove(e.key === 'ArrowUp' ? -1 : 1)
    } else if (e.key === 'ArrowUp' && el.selectionStart === 0 && el.selectionEnd === 0) {
      e.preventDefault()
      commit(el.value)
      p.onNavigate(-1)
    } else if (e.key === 'ArrowDown' && el.selectionStart === el.value.length) {
      e.preventDefault()
      commit(el.value)
      p.onNavigate(1)
    } else if (mod && e.key.toLowerCase() === 'd') {
      e.preventDefault()
      commit(el.value)
      p.onDuplicate()
    } else if (mod && e.key.toLowerCase() === 'r') {
      e.preventDefault()
      commit(el.value)
      p.onRegenerate()
    } else if (mod && e.key.toLowerCase() === 'z' && el.value === line.text) {
      e.preventDefault()
      p.onUndo()
    } else if (mod && e.key.toLowerCase() === 'y' && el.value === line.text) {
      e.preventDefault()
      p.onRedo()
    }
  }

  const onInput = (value: string, caret: number): void => {
    setText(value)
    scheduleCommit(value)
    const m = /\[([a-z ]*)$/i.exec(value.slice(0, caret))
    if (m) setTagMenu({ open: true, filter: m[1], index: 0 })
    else if (tagMenu.open) setTagMenu({ open: false, filter: '', index: 0 })
  }

  const status = STATUS_DOT[line.status] ?? STATUS_DOT.draft
  const isSpeech = line.kind === 'speech' || line.kind === 'backchannel'
  const emotion = line.delivery?.emotion && line.delivery.emotion !== 'neutral' ? line.delivery.emotion : null

  return (
    <div
      role="listitem"
      onMouseDown={(e) => p.onSelect(e)}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        const id = e.dataTransfer.getData('text/podsmith-line')
        if (id) p.onDropLine(id)
      }}
      className={cx(
        'group flex items-start gap-2 px-3 py-1.5 border-b border-border/50',
        selected ? 'bg-surface-2' : 'hover:bg-surface/60',
        p.multiSelected && 'bg-accent/10',
        p.playing && 'shadow-[inset_3px_0_0_var(--accent)]',
        line.kind === 'backchannel' && 'pl-12'
      )}
    >
      <span
        draggable
        onDragStart={(e) => e.dataTransfer.setData('text/podsmith-line', line.id)}
        className="mt-1.5 text-faint opacity-0 group-hover:opacity-100 cursor-grab"
        title="Drag to reorder (or Alt+↑/↓)"
      >
        <Icon.Grip size={14} />
      </span>
      <span className="mono text-[10px] text-faint w-7 mt-2 text-right shrink-0">{p.index + 1}</span>

      {line.kind === 'chapter' ? (
        <div className="flex-1 flex items-center gap-2 py-1">
          <Badge tone="accent">Chapter</Badge>
          <textarea
            ref={ta}
            rows={1}
            value={text}
            aria-label="Chapter title"
            onChange={(e) => onInput(e.target.value, e.target.selectionStart)}
            onBlur={(e) => commit(e.target.value)}
            onKeyDown={onKeyDown}
            className="flex-1 bg-transparent resize-none outline-none font-semibold text-[15px]"
          />
        </div>
      ) : line.kind === 'pause' || line.kind === 'music_cue' || line.kind === 'sfx_cue' ? (
        <div className="flex-1 flex items-center gap-2 py-1.5 text-muted">
          <Badge>{line.kind === 'pause' ? 'Pause' : line.kind === 'music_cue' ? 'Music' : 'SFX'}</Badge>
          <span className="text-sm">
            {line.kind === 'pause' ? `${((line.cue?.ms ?? 1000) / 1000).toFixed(1)} s` : line.cue?.asset || '(choose an asset in the inspector)'}
          </span>
          <textarea ref={ta} rows={1} value="" readOnly aria-hidden className="w-0 h-0 opacity-0" onKeyDown={onKeyDown} />
        </div>
      ) : (
        <>
          <button
            type="button"
            onMouseDown={(e) => e.stopPropagation()}
            onClick={() => p.onCycleSpeaker(1)}
            title="Click or Tab to change speaker"
            className="mt-0.5 h-7 px-2 rounded-md text-xs font-semibold shrink-0 max-w-[120px] truncate border"
            style={{ color: speaker?.color ?? 'var(--text-faint)', borderColor: 'var(--border)', background: 'var(--surface)' }}
          >
            {speaker?.name ?? 'No speaker'}
          </button>
          <div className="flex-1 min-w-0 relative">
            <textarea
              ref={ta}
              rows={1}
              value={text}
              aria-label={`Line ${p.index + 1} text`}
              placeholder={line.kind === 'backchannel' ? 'mm-hm / yeah / right…' : 'Type what they say…'}
              onFocus={() => p.onSelect()}
              onChange={(e) => onInput(e.target.value, e.target.selectionStart)}
              onBlur={(e) => {
                commit(e.target.value)
                setTimeout(() => setTagMenu({ open: false, filter: '', index: 0 }), 150)
              }}
              onKeyDown={onKeyDown}
              className="w-full bg-transparent resize-none outline-none leading-6 py-0.5 text-[14px] overflow-hidden"
            />
            {tagMenu.open && tagOptions.length > 0 && (
              <ul className="absolute z-20 left-0 top-full mt-1 bg-surface-3 border border-border rounded-md shadow-xl py-1 w-52 max-h-64 overflow-auto" role="listbox">
                {tagOptions.map((t, i) => (
                  <li
                    key={t}
                    role="option"
                    aria-selected={i === tagMenu.index}
                    onMouseDown={(e) => {
                      e.preventDefault()
                      insertTag(t)
                    }}
                    className={cx('px-2.5 py-1 text-sm cursor-pointer flex items-center', i === tagMenu.index ? 'bg-accent/20 text-accent' : '', isCue(t) && i !== tagMenu.index && 'text-info')}
                  >
                    <span className="flex-1">[{t}]</span>
                    {isCue(t) && <span className="text-[10px] text-faint">cue</span>}
                  </li>
                ))}
              </ul>
            )}
            {(line.warnings?.length ?? 0) > 0 && (
              <div className="text-[11px] text-warning truncate" title={line.warnings?.join('\n')}>
                ⚠ {line.warnings?.[0]}
              </div>
            )}
            {line.status === 'error' && line.error && <div className="text-[11px] text-danger truncate" title={line.error}>{line.error}</div>}
            {line.status === 'qa_failed' && line.take?.qa?.reasons?.length ? (
              <div className="text-[11px] text-danger truncate">QA: {line.take.qa.reasons.join('; ')}</div>
            ) : null}
          </div>
        </>
      )}

      {isSpeech && (
        <div className="flex items-center gap-1 shrink-0 mt-0.5">
          {line.kind === 'backchannel' && <Badge>bc</Badge>}
          {line.gap_ms != null && line.gap_ms < 0 && <Badge tone="info">overlap {line.gap_ms} ms</Badge>}
          {line.engine_override && <Badge tone="warning">{line.engine_override}</Badge>}
          {emotion && <Badge tone="accent">{emotion}</Badge>}
          <span className={cx('h-2 w-2 rounded-full', status.cls)} title={status.label} aria-label={status.label} />
          {(line.status === 'queued' || line.status === 'rendering') && <Spinner size={12} />}
          {line.take_count && line.take_count > 1 ? <span className="text-[10px] text-faint mono">{line.take_count}</span> : null}
          <IconButton label="Play from this line" onMouseDown={(e) => e.stopPropagation()} onClick={p.onPlay} disabled={!line.take} className="opacity-70 group-hover:opacity-100">
            <Icon.Play size={12} />
          </IconButton>
          <IconButton label="Render this line (Ctrl+Enter)" onMouseDown={(e) => e.stopPropagation()} onClick={p.onRender} className="opacity-0 group-hover:opacity-100">
            <Icon.Bolt size={13} />
          </IconButton>
          <IconButton label="Regenerate with a new take (Ctrl+R)" onMouseDown={(e) => e.stopPropagation()} onClick={p.onRegenerate} disabled={!line.take} className="opacity-0 group-hover:opacity-100">
            <Icon.Refresh size={13} />
          </IconButton>
        </div>
      )}
    </div>
  )
}

// Not memoised: row callbacks close over fresh parent state, and virtualisation keeps the row count small.
export const LineRow = LineRowImpl
