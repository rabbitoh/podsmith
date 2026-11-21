import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage } from '../../api/client'
import { useProject, useTimeline } from '../../api/hooks'
import type { LayoutClip, TimelineItem } from '../../api/types'
import { usePlayer } from '../../audio/player'
import { Icon } from '../../components/icons'
import { Chip, IconButton, Slider, Spinner, cx, fmtMs } from '../../components/ui'
import { toast } from '../../stores/ui'
import { useScript } from '../project/useScript'
import { useTransport } from '../project/transport'

const TRACK_H = 64
const RULER_H = 28
const LABEL_W = 140

type Clip = LayoutClip & { estimated?: boolean; trim_start_ms?: number; trim_end_ms?: number; text?: string; status?: string }

interface Drag {
  kind: 'move' | 'trim-start' | 'trim-end' | 'item'
  id: string
  startX: number
  dx: number
}

function usePeaks(takeId: string | null) {
  return useQuery({
    queryKey: ['peaks', takeId],
    queryFn: () => api.get<{ rate: number; peaks: number[] }>(`/takes/${takeId}/peaks`),
    enabled: Boolean(takeId),
    staleTime: Infinity
  })
}

function PeaksCanvas({ takeId, width, height, color, offsetMs, durationMs }: { takeId: string | null; width: number; height: number; color: string; offsetMs: number; durationMs: number }) {
  const ref = useRef<HTMLCanvasElement>(null)
  const peaks = usePeaks(takeId)
  useEffect(() => {
    const c = ref.current
    const data = peaks.data
    if (!c || !data || width < 2) return
    const dpr = window.devicePixelRatio || 1
    c.width = Math.max(1, Math.floor(width * dpr))
    c.height = Math.floor(height * dpr)
    const ctx = c.getContext('2d')!
    ctx.clearRect(0, 0, c.width, c.height)
    ctx.fillStyle = color
    const start = Math.floor((offsetMs / 1000) * data.rate)
    const count = Math.max(1, Math.floor((durationMs / 1000) * data.rate))
    const mid = c.height / 2
    for (let x = 0; x < c.width; x++) {
      const a = start + Math.floor((x / c.width) * count)
      const b = start + Math.floor(((x + 1) / c.width) * count)
      let m = 0
      for (let i = a; i <= b && i < data.peaks.length; i++) m = Math.max(m, data.peaks[i])
      const h = Math.max(1, m * mid * 0.95)
      ctx.fillRect(x, mid - h, 1, h * 2)
    }
  }, [peaks.data, width, height, color, offsetMs, durationMs])
  return <canvas ref={ref} style={{ width, height }} className="absolute inset-0 opacity-60 pointer-events-none" />
}

export default function TimelineTab({ pid }: { pid: string }) {
  const tl = useTimeline(pid)
  const project = useProject(pid)
  const qc = useQueryClient()
  const script = useScript(pid)
  const { playFrom, stop } = useTransport(pid)
  const pos = usePlayer((s) => s.positionMs)
  const playing = usePlayer((s) => s.playing)
  const [pps, setPps] = useState(60) // pixels per second
  const [ripple, setRipple] = useState(true)
  const [follow, setFollow] = useState(true)
  const [selected, setSelected] = useState<string | null>(null)
  const [drag, setDrag] = useState<Drag | null>(null)
  const [view, setView] = useState({ left: 0, width: 1200 })
  const [menu, setMenu] = useState<{ x: number; y: number; clip: Clip } | null>(null)
  const scroller = useRef<HTMLDivElement>(null)

  const data = tl.data
  const clips = useMemo(() => (data?.clips ?? []) as Clip[], [data])
  const tracks = useMemo(() => data?.tracks ?? [], [data])
  const trackIndex = useMemo(() => new Map(tracks.map((t, i) => [t.id, i])), [tracks])
  const duration = Math.max(10_000, (data?.duration_ms ?? 0) + 5000)
  const width = (duration / 1000) * pps
  const msToX = useCallback((ms: number) => (ms / 1000) * pps, [pps])

  // cursor before each main clip (for ripple gap math)
  const cursorBefore = useMemo(() => {
    const m = new Map<string, number>()
    let cursor = 0
    let first = true
    for (const c of clips) {
      if (c.kind === 'backchannel') continue
      m.set(c.line_id, first ? 0 : cursor)
      cursor = Math.max(cursor, c.end_ms)
      first = false
    }
    return m
  }, [clips])

  useEffect(() => {
    const el = scroller.current
    if (!el) return
    const onScroll = (): void => setView({ left: el.scrollLeft, width: el.clientWidth })
    onScroll()
    el.addEventListener('scroll', onScroll, { passive: true })
    const ro = new ResizeObserver(onScroll)
    ro.observe(el)
    return () => {
      el.removeEventListener('scroll', onScroll)
      ro.disconnect()
    }
  }, [])

  // follow playhead
  useEffect(() => {
    const el = scroller.current
    if (!el || !playing || !follow) return
    const x = msToX(pos)
    if (x < el.scrollLeft + 40 || x > el.scrollLeft + el.clientWidth - 80) el.scrollLeft = Math.max(0, x - 120)
  }, [pos, playing, follow, msToX])

  const patchTake = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Record<string, number> }) => api.patch(`/takes/${id}`, patch),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['project', pid] }),
    onError: (e) => toast.error('Could not trim take', errorMessage(e))
  })
  const patchItem = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Partial<TimelineItem> }) => api.patch(`/projects/${pid}/timeline-items/${id}`, patch),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['project', pid, 'timeline'] })
  })
  const regen = useMutation({
    mutationFn: (lineId: string) => api.post(`/lines/${lineId}/regenerate`, { seed: 'new' }),
    onSuccess: () => toast.info('Regenerating…'),
    onError: (e) => toast.error('Cannot regenerate', errorMessage(e))
  })
  const setPace = useMutation({
    mutationFn: (pace: number) => api.patch(`/projects/${pid}`, { settings: { pace } }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['project', pid] })
    }
  })

  const moveClip = useCallback(
    (clip: Clip, deltaMs: number) => {
      if (Math.abs(deltaMs) < 5) return
      if (clip.kind === 'backchannel') {
        const parent = clips.filter((c) => c.kind !== 'backchannel' && c.start_ms <= clip.start_ms).pop()
        if (parent) {
          const ratio = Math.min(1, Math.max(0, (clip.start_ms + deltaMs - parent.start_ms) / Math.max(1, parent.end_ms - parent.start_ms)))
          script.apply([{ op: 'update', id: clip.line_id, anchor_ratio: Math.round(ratio * 100) / 100 }])
        }
        return
      }
      if (ripple) {
        const before = cursorBefore.get(clip.line_id) ?? 0
        const gap = Math.round(clip.start_ms + deltaMs - before)
        script.apply([{ op: 'update', id: clip.line_id, gap_ms: gap, pinned_start_ms: null }])
      } else {
        script.apply([{ op: 'update', id: clip.line_id, pinned_start_ms: Math.max(0, Math.round(clip.start_ms + deltaMs)) }])
      }
    },
    [clips, ripple, cursorBefore, script]
  )

  // pointer handling for drags
  useEffect(() => {
    if (!drag) return
    const onMove = (e: PointerEvent): void => setDrag((d) => (d ? { ...d, dx: e.clientX - d.startX } : d))
    const onUp = (): void => {
      setDrag((d) => {
        if (!d) return null
        const deltaMs = (d.dx / pps) * 1000
        if (d.kind === 'item') {
          const it = data?.items.find((x) => x.id === d.id)
          if (it && Math.abs(deltaMs) > 5) patchItem.mutate({ id: it.id, patch: { start_ms: Math.max(0, Math.round(it.start_ms + deltaMs)) } })
          return null
        }
        const clip = clips.find((c) => c.line_id === d.id)
        if (!clip) return null
        if (d.kind === 'move') moveClip(clip, deltaMs)
        else if (clip.take_id && Math.abs(deltaMs) > 5) {
          const ts = clip.trim_start_ms ?? 0
          if (d.kind === 'trim-start') patchTake.mutate({ id: clip.take_id, patch: { trim_start_ms: Math.max(0, Math.round(ts + deltaMs)) } })
          else patchTake.mutate({ id: clip.take_id, patch: { trim_end_ms: Math.max(0, Math.round((clip.trim_end_ms ?? 0) - deltaMs)) } })
        }
        return null
      })
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp, { once: true })
    return () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
  }, [drag, pps, clips, data, moveClip, patchItem, patchTake])

  // keyboard: nudge, JKL, zoom
  useEffect(() => {
    const onKey = (e: KeyboardEvent): void => {
      const t = e.target as HTMLElement
      if (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT') return
      const clip = clips.find((c) => c.line_id === selected)
      if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && clip) {
        e.preventDefault()
        moveClip(clip, (e.key === 'ArrowLeft' ? -1 : 1) * (e.shiftKey ? 100 : 10))
      } else if (e.key === 'j' || e.key === 'J') void playFrom({ ms: Math.max(0, usePlayer.getState().positionMs - 5000) })
      else if (e.key === 'k' || e.key === 'K') stop()
      else if (e.key === 'l' || e.key === 'L') void playFrom({ ms: usePlayer.getState().positionMs })
      else if (e.key === ' ') {
        e.preventDefault()
        if (usePlayer.getState().playing) stop()
        else void playFrom(selected ? { lineId: selected } : { ms: usePlayer.getState().positionMs })
      } else if (e.key === '+' || e.key === '=') setPps((p) => Math.min(400, p * 1.25))
      else if (e.key === '-') setPps((p) => Math.max(2, p / 1.25))
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [clips, selected, moveClip, playFrom, stop])

  const onWheel = (e: React.WheelEvent): void => {
    if (!e.ctrlKey) return
    e.preventDefault()
    const el = scroller.current!
    const mouseMs = ((el.scrollLeft + e.clientX - el.getBoundingClientRect().left - LABEL_W) / pps) * 1000
    const next = Math.min(400, Math.max(2, pps * (e.deltaY < 0 ? 1.2 : 1 / 1.2)))
    setPps(next)
    requestAnimationFrame(() => {
      el.scrollLeft = Math.max(0, (mouseMs / 1000) * next - (e.clientX - el.getBoundingClientRect().left - LABEL_W))
    })
  }

  const visibleRange = { from: ((view.left - LABEL_W) / pps) * 1000 - 2000, to: ((view.left + view.width) / pps) * 1000 + 2000 }
  const visibleClips = clips.filter((c) => c.end_ms >= visibleRange.from && c.start_ms <= visibleRange.to)
  const tickStep = pps > 150 ? 1 : pps > 60 ? 2 : pps > 25 ? 5 : pps > 10 ? 10 : pps > 4 ? 30 : 60
  const ticks: number[] = []
  for (let s = Math.max(0, Math.floor(visibleRange.from / 1000 / tickStep) * tickStep); s * 1000 <= Math.min(duration, visibleRange.to); s += tickStep) ticks.push(s)

  if (tl.isLoading) return <div className="p-6"><Spinner /></div>
  const colorFor = (trackId: string): string => tracks.find((t) => t.id === trackId)?.color ?? 'var(--text-faint)'

  return (
    <div className="flex-1 min-w-0 flex flex-col" onClick={() => setMenu(null)}>
      <div className="h-11 shrink-0 border-b border-border flex items-center gap-3 px-3">
        <IconButton label={playing ? 'Stop' : 'Play'} onClick={() => (playing ? stop() : void playFrom(selected ? { lineId: selected } : { ms: pos }))}>
          {playing ? <Icon.Stop size={13} /> : <Icon.Play size={13} />}
        </IconButton>
        <span className="mono text-xs text-muted w-24">{fmtMs(pos, true)}</span>
        <Chip active={ripple} onClick={() => setRipple(!ripple)} title="Ripple: dragging a clip changes its gap and moves everything after it. Off: pins the clip at an absolute time.">
          Ripple {ripple ? 'on' : 'off'}
        </Chip>
        <Chip active={follow} onClick={() => setFollow(!follow)}>
          Follow playhead
        </Chip>
        <Slider label="Pace" className="w-60" min={0.6} max={1.6} step={0.05} value={(project.data?.settings.pace as number) ?? 1} onChange={(v) => setPace.mutate(v)} format={(v) => `${v.toFixed(2)}×`} />
        <div className="flex-1" />
        <Slider label="Zoom" className="w-56" min={2} max={400} step={1} value={pps} onChange={setPps} format={(v) => `${Math.round(v)} px/s`} />
        <span className="text-xs text-faint">{clips.length} clips · {fmtMs(data?.duration_ms ?? 0)}</span>
      </div>
      <div ref={scroller} className="flex-1 overflow-auto relative select-none" onWheel={onWheel}>
        <div style={{ width: width + LABEL_W, height: RULER_H + tracks.length * TRACK_H + 40 }} className="relative">
          {/* ruler */}
          <div
            className="sticky top-0 z-20 bg-surface border-b border-border"
            style={{ height: RULER_H, marginLeft: LABEL_W, width }}
            onMouseDown={(e) => {
              const ms = ((e.clientX - (e.currentTarget.getBoundingClientRect().left)) / pps) * 1000
              if (playing) void playFrom({ ms })
              else usePlayer.getState().seek(ms)
            }}
          >
            {ticks.map((s) => (
              <div key={s} className="absolute top-0 h-full border-l border-border/70 text-[10px] text-faint pl-1 mono" style={{ left: msToX(s * 1000) }}>
                {fmtMs(s * 1000)}
              </div>
            ))}
            {data?.chapters.map((c) => (
              <div key={c.line_id} className="absolute bottom-0 h-3 border-l-2 border-accent text-[10px] text-accent pl-1 whitespace-nowrap" style={{ left: msToX(c.start_ms) }}>
                {c.title}
              </div>
            ))}
          </div>
          {/* track labels */}
          <div className="sticky left-0 z-10 bg-surface border-r border-border" style={{ position: 'absolute', top: RULER_H, width: LABEL_W, height: tracks.length * TRACK_H }}>
            {tracks.map((t) => (
              <div key={t.id} className="flex items-center gap-2 px-3 border-b border-border/60 text-xs" style={{ height: TRACK_H }}>
                <span className="h-2.5 w-2.5 rounded-full" style={{ background: t.color }} />
                <span className="truncate">{t.label}</span>
              </div>
            ))}
          </div>
          {/* track backgrounds */}
          {tracks.map((t, i) => (
            <div key={t.id} className={cx('absolute border-b border-border/40', i % 2 ? 'bg-surface/30' : '')} style={{ top: RULER_H + i * TRACK_H, left: LABEL_W, width, height: TRACK_H }} />
          ))}
          {/* speech clips */}
          {visibleClips.map((c) => {
            const row = trackIndex.get(c.track) ?? 0
            const isDrag = drag && drag.id === c.line_id
            const dx = isDrag && drag.kind === 'move' ? drag.dx : 0
            const dStart = isDrag && drag.kind === 'trim-start' ? drag.dx : 0
            const dEnd = isDrag && drag.kind === 'trim-end' ? drag.dx : 0
            const left = LABEL_W + msToX(c.start_ms) + dx + dStart
            const w = Math.max(4, msToX(c.end_ms - c.start_ms) - dStart + dEnd)
            const color = colorFor(c.track)
            const isBc = c.kind === 'backchannel'
            return (
              <div
                key={c.line_id}
                role="button"
                aria-label={`Clip: ${c.text?.slice(0, 40)}`}
                onPointerDown={(e) => {
                  if (e.button !== 0) return
                  e.stopPropagation()
                  setSelected(c.line_id)
                  // lines inside a rendered scene are timed by the scene audio: select only, no drag
                  if (!c.scene_id) setDrag({ kind: 'move', id: c.line_id, startX: e.clientX, dx: 0 })
                }}
                onDoubleClick={() => void playFrom({ lineId: c.line_id })}
                onContextMenu={(e) => {
                  e.preventDefault()
                  setSelected(c.line_id)
                  setMenu({ x: e.clientX, y: e.clientY, clip: c })
                }}
                className={cx(
                  'absolute rounded-md overflow-hidden border cursor-grab',
                  selected === c.line_id ? 'border-accent z-10' : 'border-black/30',
                  c.estimated && 'border-dashed opacity-60',
                  c.scene_id && 'border-dotted cursor-default',
                  c.status === 'qa_failed' && !c.scene_id && 'ring-1 ring-danger'
                )}
                style={{
                  left,
                  width: w,
                  top: RULER_H + row * TRACK_H + (isBc ? 20 : 6),
                  height: isBc ? TRACK_H - 26 : TRACK_H - 12,
                  background: `color-mix(in srgb, ${color} 22%, var(--surface-2))`
                }}
                title={c.scene_id ? `${c.text ?? ''} — voiced by a scene` : c.text}
              >
                {c.take_id && !c.estimated && (
                  <PeaksCanvas takeId={c.take_id} width={w} height={isBc ? TRACK_H - 26 : TRACK_H - 12} color={color} offsetMs={c.trim_start_ms ?? 0} durationMs={c.end_ms - c.start_ms} />
                )}
                <div className="relative px-1.5 py-0.5 text-[10px] leading-tight truncate" style={{ color }}>
                  {c.overlap && !isBc ? '⤺ ' : ''}
                  {c.text}
                </div>
                {!c.estimated && c.take_id && (
                  <>
                    <div className="absolute left-0 top-0 bottom-0 w-1.5 cursor-ew-resize hover:bg-accent/60" onPointerDown={(e) => { e.stopPropagation(); setSelected(c.line_id); setDrag({ kind: 'trim-start', id: c.line_id, startX: e.clientX, dx: 0 }) }} />
                    <div className="absolute right-0 top-0 bottom-0 w-1.5 cursor-ew-resize hover:bg-accent/60" onPointerDown={(e) => { e.stopPropagation(); setSelected(c.line_id); setDrag({ kind: 'trim-end', id: c.line_id, startX: e.clientX, dx: 0 }) }} />
                  </>
                )}
              </div>
            )
          })}
          {/* rendered scenes (one clip each; their lines show dotted on the speaker tracks) */}
          {data?.scenes?.map((sc) => {
            const row = trackIndex.get('scene') ?? 0
            return (
              <div
                key={sc.scene_id}
                role="button"
                aria-label={`Scene: ${sc.line_ids.length} lines`}
                className="absolute rounded-md border border-accent/60 bg-accent/15 text-[10px] px-1.5 py-0.5 truncate text-accent cursor-pointer"
                style={{ left: LABEL_W + msToX(sc.start_ms), width: Math.max(6, msToX(sc.end_ms - sc.start_ms)), top: RULER_H + row * TRACK_H + 6, height: TRACK_H - 12 }}
                onDoubleClick={() => void playFrom({ ms: sc.start_ms })}
                title={sc.qa?.transcript ?? undefined}
              >
                Scene · {sc.line_ids.length} lines · {sc.engine}
                {sc.qa?.wer != null && ` · WER ${Math.round(sc.qa.wer * 100)}%`}
                {sc.qa && !sc.qa.passed && ' ⚠'}
              </div>
            )
          })}
          {/* music & sfx items */}
          {data?.items.map((it) => {
            const row = trackIndex.get(it.track) ?? tracks.length - 1
            const end = it.end_ms ?? it.start_ms + ((it as TimelineItem & { duration_ms?: number }).duration_ms ?? 10_000)
            const isDrag = drag && drag.kind === 'item' && drag.id === it.id
            return (
              <div
                key={it.id}
                className="absolute rounded-md border border-black/30 bg-surface-3 text-[10px] px-1.5 truncate cursor-grab"
                style={{ left: LABEL_W + msToX(it.start_ms) + (isDrag ? drag.dx : 0), width: Math.max(6, msToX(end - it.start_ms)), top: RULER_H + row * TRACK_H + 8, height: TRACK_H - 16 }}
                onPointerDown={(e) => {
                  e.stopPropagation()
                  setDrag({ kind: 'item', id: it.id, startX: e.clientX, dx: 0 })
                }}
                title={it.asset_name}
              >
                <Icon.Music size={10} className="inline mr-1" />
                {it.asset_name} {it.duck ? '· ducked' : ''}
              </div>
            )
          })}
          {/* cue markers */}
          {(data as unknown as { cues?: { line_id: string; kind: string; start_ms: number; cue: { asset?: string } }[] })?.cues?.map((c) => (
            <div key={c.line_id} className="absolute text-[10px] text-info" style={{ left: LABEL_W + msToX(c.start_ms), top: RULER_H + (trackIndex.get(c.kind === 'music_cue' ? 'music' : 'sfx') ?? 0) * TRACK_H + 4 }}>
              ▼ {c.cue.asset}
            </div>
          ))}
          {/* playhead */}
          <div className="absolute top-0 bottom-0 w-px bg-accent z-30 pointer-events-none" style={{ left: LABEL_W + msToX(pos), height: RULER_H + tracks.length * TRACK_H }} />
        </div>
      </div>
      {menu && (
        <div className="fixed z-50 bg-surface-3 border border-border rounded-md shadow-xl py-1 w-52 text-sm" style={{ left: menu.x, top: menu.y }} onClick={(e) => e.stopPropagation()}>
          <MenuItem onClick={() => { void playFrom({ lineId: menu.clip.line_id }); setMenu(null) }}>Play from here</MenuItem>
          <MenuItem onClick={() => { regen.mutate(menu.clip.line_id); setMenu(null) }}>Regenerate (new take)</MenuItem>
          <MenuItem onClick={() => { script.apply([{ op: 'update', id: menu.clip.line_id, gap_ms: null }]); setMenu(null) }}>Reset gap to automatic</MenuItem>
          <MenuItem onClick={() => { script.apply([{ op: 'update', id: menu.clip.line_id, pinned_start_ms: null }]); setMenu(null) }}>Unpin position</MenuItem>
          {menu.clip.take_id && (
            <MenuItem onClick={() => { patchTake.mutate({ id: menu.clip.take_id!, patch: { trim_start_ms: 0, trim_end_ms: 0 } }); setMenu(null) }}>Reset trim</MenuItem>
          )}
        </div>
      )}
      {clips.length === 0 && (
        <div className="absolute inset-0 flex items-center justify-center pointer-events-none text-muted">
          Write and render some lines to see them on the timeline.
        </div>
      )}
    </div>
  )
}

function MenuItem({ children, onClick }: { children: React.ReactNode; onClick: () => void }) {
  return (
    <button className="w-full text-left px-3 py-1.5 hover:bg-accent/15 hover:text-accent" onClick={onClick}>
      {children}
    </button>
  )
}
