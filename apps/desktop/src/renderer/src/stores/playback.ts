/** Global single-source audio preview player + GPU status. */
import { create } from 'zustand'

export interface GpuSnapshot {
  budget_mb: number
  loaded: { engine: string; model: string; vram_mb: number }[]
  workers?: string[]
  gpu: { name: string; vram_total_mb: number; vram_used_mb: number; vram_free_mb: number } | null
}

interface PlaybackState {
  playingKey: string | null
  gpu: GpuSnapshot | null
  play: (key: string, url: string | undefined) => void
  stop: () => void
  setGpu: (g: GpuSnapshot) => void
}

let audio: HTMLAudioElement | null = null

export const usePlayback = create<PlaybackState>((set, get) => ({
  playingKey: null,
  gpu: null,
  play: (key, url) => {
    if (!url) return
    if (get().playingKey === key) {
      get().stop()
      return
    }
    audio?.pause()
    audio = new Audio(url)
    audio.onended = () => set({ playingKey: null })
    audio.onerror = () => set({ playingKey: null })
    void audio.play()
    set({ playingKey: key })
  },
  stop: () => {
    audio?.pause()
    audio = null
    set({ playingKey: null })
  },
  setGpu: (g) => set({ gpu: g })
}))
