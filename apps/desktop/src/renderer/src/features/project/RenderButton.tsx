import { useEffect, useRef, useState } from 'react'
import { useEngines } from '../../api/queries'
import { useShowMock } from '../../api/useShowMock'
import type { Engine } from '../../api/types'
import { Icon } from '../../components/icons'
import { Button, cx } from '../../components/ui'

/** What an engine adds, in a few words, so the menu says why you'd pick it. */
function strengths(e: Engine): string {
  const c = e.capabilities
  if (!c) return ''
  const out: string[] = []
  if (c.instruct) out.push('emotion & direction cues')
  else if (c.emotion_tags) out.push('emotion')
  if (Object.keys(c.nonverbal_tags ?? {}).length) out.push('laughs & sighs')
  if (!out.length) out.push('no emotion control')
  return out.join(' · ')
}

/**
 * Render split-button: the main part renders what's pending with the current choice; the arrow opens
 * "Render every line with…" — each voice's own engine, or one engine for the whole project.
 */
export function RenderButton({ current, pending, loading, onRender }: {
  current: string | null
  pending: number
  loading: boolean
  onRender: (engine?: string | null) => void
}) {
  const engines = useEngines()
  const showMock = useShowMock()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const options = (engines.data ?? []).filter(
    (e) => e.capabilities?.clone && e.kind !== 'tools' && (e.kind !== 'mock' || showMock) && (e.status === 'available' || e.status === 'running')
  )
  const currentName = current ? (engines.data?.find((e) => e.id === current)?.name ?? current) : null

  useEffect(() => {
    if (!open) return
    const close = (ev: MouseEvent | KeyboardEvent): void => {
      if (ev instanceof KeyboardEvent ? ev.key === 'Escape' : !box.current?.contains(ev.target as Node)) setOpen(false)
    }
    window.addEventListener('mousedown', close)
    window.addEventListener('keydown', close)
    return () => {
      window.removeEventListener('mousedown', close)
      window.removeEventListener('keydown', close)
    }
  }, [open])

  const pick = (engine: string | null): void => {
    setOpen(false)
    onRender(engine)
  }

  return (
    <div className="relative flex" ref={box}>
      <Button
        variant="primary"
        icon={<Icon.Bolt size={14} />}
        loading={loading}
        disabled={pending === 0}
        onClick={() => onRender()}
        className="rounded-r-none"
        title={currentName ? `Every line renders with ${currentName}` : "Each voice renders with its own engine"}
      >
        Render{pending ? ` (${pending})` : ''}
        {currentName && <span className="opacity-80 font-normal"> · {currentName}</span>}
      </Button>
      <Button variant="primary" aria-label="Choose the engine for every line" aria-expanded={open} onClick={() => setOpen(!open)} className="rounded-l-none border-l border-black/20 px-2">
        <Icon.ChevronDown size={14} />
      </Button>
      {open && (
        <div role="menu" className="absolute right-0 top-full mt-1 z-30 w-80 rounded-md border border-border bg-surface-3 shadow-xl py-1">
          <div className="px-3 py-1.5 text-[11px] uppercase tracking-wide text-muted">Render every line with</div>
          {[{ id: null, name: "Each voice's own engine", note: 'As set on each voice or speaker in the cast' }, ...options.map((e) => ({ id: e.id, name: e.name, note: strengths(e) }))].map((o) => (
            <button
              key={o.id ?? 'voice'}
              role="menuitemradio"
              aria-checked={current === o.id}
              onClick={() => pick(o.id)}
              className={cx('w-full text-left px-3 py-2 flex items-start gap-2 hover:bg-accent/10', current === o.id && 'text-accent')}
            >
              <span className="w-4 pt-0.5">{current === o.id && <Icon.Check size={13} />}</span>
              <span className="flex-1">
                <span className="block text-sm">{o.name}</span>
                <span className="block text-xs text-muted">{o.note}</span>
              </span>
            </button>
          ))}
          <div className="px-3 pt-1.5 pb-1 text-[11px] text-faint border-t border-border mt-1">
            Lines made with a different engine are rendered again. An engine set on a single line in the Inspector still wins.
          </div>
        </div>
      )}
    </div>
  )
}
