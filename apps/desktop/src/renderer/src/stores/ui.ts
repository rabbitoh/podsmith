import { create } from 'zustand'

export type Route =
  | { name: 'home' }
  | { name: 'voices' }
  | { name: 'voice-clone' }
  | { name: 'voice-design' }
  | { name: 'project'; id: string; tab?: 'script' | 'timeline' | 'mix' | 'export' | 'video' | 'ai' }
  | { name: 'videos' }
  | { name: 'sequence'; id: string }
  | { name: 'images' }
  | { name: 'characters' }
  | { name: 'settings'; tab?: string }
  | { name: 'first-run' }

export interface Toast {
  id: number
  kind: 'info' | 'success' | 'error' | 'warning'
  message: string
  detail?: string
}

interface UiState {
  route: Route
  history: Route[]
  toasts: Toast[]
  jobsOpen: boolean
  navigate: (r: Route) => void
  back: () => void
  toast: (kind: Toast['kind'], message: string, detail?: string) => void
  dismiss: (id: number) => void
  setJobsOpen: (open: boolean) => void
}

let toastId = 1

export const useUi = create<UiState>((set, get) => ({
  route: { name: 'home' },
  history: [],
  toasts: [],
  jobsOpen: false,
  navigate: (r) => set({ route: r, history: [...get().history.slice(-30), get().route] }),
  back: () => {
    const h = get().history
    if (!h.length) return
    set({ route: h[h.length - 1], history: h.slice(0, -1) })
  },
  toast: (kind, message, detail) => {
    const id = toastId++
    set({ toasts: [...get().toasts, { id, kind, message, detail }] })
    setTimeout(() => get().dismiss(id), kind === 'error' ? 9000 : 4500)
  },
  dismiss: (id) => set({ toasts: get().toasts.filter((t) => t.id !== id) }),
  setJobsOpen: (open) => set({ jobsOpen: open })
}))

export const toast = {
  info: (m: string, d?: string) => useUi.getState().toast('info', m, d),
  success: (m: string, d?: string) => useUi.getState().toast('success', m, d),
  error: (m: string, d?: string) => useUi.getState().toast('error', m, d),
  warning: (m: string, d?: string) => useUi.getState().toast('warning', m, d)
}
