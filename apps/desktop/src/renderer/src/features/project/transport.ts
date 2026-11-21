import { useCallback } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import type { Speaker, Timeline } from '../../api/types'
import { usePlayer, type PlayClip } from '../../audio/player'

export function clipsFromTimeline(tl: Timeline, speakers: Speaker[]): PlayClip[] {
  const pans = new Map(speakers.map((s) => [s.id, s.pan]))
  const gains = new Map(speakers.map((s) => [s.id, s.gain_db]))
  const out: PlayClip[] = tl.clips
    .filter((c) => c.url)
    .map((c) => {
      const extra = c as typeof c & { trim_start_ms?: number; gain_db?: number }
      return {
        id: c.line_id,
        url: c.url,
        start_ms: c.start_ms,
        end_ms: c.end_ms,
        offset_ms: extra.trim_start_ms ?? 0,
        gain_db: (extra.gain_db ?? 0) + (gains.get(c.speaker_id ?? '') ?? 0),
        pan: pans.get(c.speaker_id ?? '') ?? 0
      }
    })
  // a rendered scene plays as one clip; its lines arrive without urls so they are not doubled
  for (const sc of tl.scenes ?? []) {
    if (!sc.url) continue
    out.push({ id: `scene-${sc.scene_id}`, url: sc.url, start_ms: sc.start_ms, end_ms: sc.end_ms, offset_ms: 0, gain_db: 0, pan: 0 })
  }
  for (const it of tl.items) {
    if (!it.url) continue
    out.push({
      id: `item-${it.id}`,
      url: it.url,
      start_ms: it.start_ms,
      end_ms: it.end_ms ?? it.start_ms + 10 * 60_000,
      offset_ms: it.offset_ms,
      gain_db: it.gain_db - (it.duck ? 8 : 0),
      loop: it.loop,
      fade_in_ms: it.fade_in_ms
    })
  }
  return out
}

/** Play the project from a line or a time, fetching the freshest layout first. */
export function useTransport(pid: string) {
  const qc = useQueryClient()
  const play = usePlayer((s) => s.play)
  const stop = usePlayer((s) => s.stop)
  const playing = usePlayer((s) => s.playing)

  const playFrom = useCallback(
    async (opts: { lineId?: string; ms?: number }) => {
      const tl = await qc.fetchQuery({ queryKey: ['project', pid, 'timeline'], queryFn: () => api.get<Timeline>(`/projects/${pid}/timeline`), staleTime: 500 })
      const speakers = await qc.fetchQuery({ queryKey: ['project', pid, 'speakers'], queryFn: () => api.get<Speaker[]>(`/projects/${pid}/speakers`), staleTime: 2000 })
      let from = opts.ms ?? 0
      if (opts.lineId) {
        const c = tl.clips.find((x) => x.line_id === opts.lineId)
        if (c) from = c.start_ms
      }
      play(clipsFromTimeline(tl, speakers), from, tl.duration_ms)
    },
    [pid, qc, play]
  )
  return { playFrom, stop, playing }
}
