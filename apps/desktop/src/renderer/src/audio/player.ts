/**
 * Timeline player: schedules rendered takes and music items with the Web Audio API directly from the computed
 * layout, so the user can preview without a full mixdown (MASTER_PROMPT §12 Phase 4.6). Only clips near the
 * playhead are fetched/decoded (lookahead window), so 2-hour projects stay light.
 */
import { create } from 'zustand'
import { fileUrl } from '../api/client'

export interface PlayClip {
  id: string
  url: string | null | undefined
  start_ms: number
  end_ms: number
  offset_ms?: number // offset into the file (trim start)
  gain_db?: number
  pan?: number
  loop?: boolean
  fade_in_ms?: number
  fade_out_ms?: number
}

const LOOKAHEAD_MS = 12_000
const TICK_MS = 300
const CACHE_LIMIT = 120

const buffers = new Map<string, Promise<AudioBuffer>>()
let ctx: AudioContext | null = null

function audioCtx(): AudioContext {
  if (!ctx) ctx = new AudioContext({ sampleRate: 48000, latencyHint: 'interactive' })
  return ctx
}

async function load(url: string): Promise<AudioBuffer> {
  const abs = fileUrl(url)!
  let p = buffers.get(abs)
  if (!p) {
    p = fetch(abs)
      .then((r) => r.arrayBuffer())
      .then((b) => audioCtx().decodeAudioData(b))
    buffers.set(abs, p)
    if (buffers.size > CACHE_LIMIT) buffers.delete(buffers.keys().next().value as string)
    p.catch(() => buffers.delete(abs))
  }
  return p
}

interface PlayerState {
  playing: boolean
  positionMs: number
  durationMs: number
  activeId: string | null
  play: (clips: PlayClip[], fromMs: number, durationMs: number, onlyIds?: Set<string>) => void
  stop: () => void
  seek: (ms: number) => void
}

let timer: ReturnType<typeof setInterval> | null = null
let raf = 0
let startCtxTime = 0
let startPos = 0
let scheduled = new Map<string, AudioBufferSourceNode[]>()
let currentClips: PlayClip[] = []
let master: GainNode | null = null

function stopAll(): void {
  if (timer) clearInterval(timer)
  timer = null
  cancelAnimationFrame(raf)
  for (const nodes of scheduled.values())
    for (const n of nodes) {
      try {
        n.stop()
      } catch {
        /* already stopped */
      }
    }
  scheduled = new Map()
  master?.disconnect()
  master = null
}

export const usePlayer = create<PlayerState>((set, get) => ({
  playing: false,
  positionMs: 0,
  durationMs: 0,
  activeId: null,
  play: (clips, fromMs, durationMs) => {
    stopAll()
    const ac = audioCtx()
    void ac.resume()
    master = ac.createGain()
    master.connect(ac.destination)
    currentClips = clips.filter((c) => c.url)
    startCtxTime = ac.currentTime + 0.08
    startPos = fromMs
    set({ playing: true, positionMs: fromMs, durationMs })

    const schedule = (): void => {
      const now = startPos + (ac.currentTime - startCtxTime) * 1000
      for (const c of currentClips) {
        if (scheduled.has(c.id)) continue
        if (c.end_ms <= now || c.start_ms > now + LOOKAHEAD_MS) continue
        scheduled.set(c.id, [])
        void load(c.url!).then((buf) => {
          if (!get().playing || !master) return
          const src = ac.createBufferSource()
          src.buffer = buf
          src.loop = Boolean(c.loop)
          const g = ac.createGain()
          g.gain.value = Math.pow(10, (c.gain_db ?? 0) / 20)
          let node: AudioNode = g
          if (c.pan) {
            const p = ac.createStereoPanner()
            p.pan.value = c.pan
            g.connect(p)
            node = p
          }
          src.connect(g)
          node.connect(master)
          const clipOffset = (c.offset_ms ?? 0) / 1000
          const startAt = startCtxTime + (c.start_ms - startPos) / 1000
          const lateBy = Math.max(0, ac.currentTime - startAt)
          const when = Math.max(ac.currentTime, startAt)
          const dur = (c.end_ms - c.start_ms) / 1000 - lateBy
          if (dur <= 0) return
          if (c.fade_in_ms && lateBy === 0) {
            g.gain.setValueAtTime(0, when)
            g.gain.linearRampToValueAtTime(g.gain.value || 1, when + c.fade_in_ms / 1000)
          }
          src.start(when, clipOffset + lateBy, c.loop ? undefined : dur)
          if (c.loop) src.stop(when + dur)
          scheduled.get(c.id)?.push(src)
        })
      }
    }
    schedule()
    timer = setInterval(schedule, TICK_MS)
    const tick = (): void => {
      const pos = startPos + (ac.currentTime - startCtxTime) * 1000
      const active = currentClips.find((c) => !c.loop && c.start_ms <= pos && c.end_ms > pos)
      set({ positionMs: Math.max(startPos, pos), activeId: active?.id ?? null })
      if (pos >= get().durationMs + 200) {
        get().stop()
        return
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
  },
  stop: () => {
    stopAll()
    set({ playing: false, activeId: null })
  },
  seek: (ms) => {
    const st = get()
    if (st.playing) st.play(currentClips, ms, st.durationMs)
    else set({ positionMs: ms })
  }
}))
