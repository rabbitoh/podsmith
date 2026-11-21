/** WebSocket event stream with auto-reconnect (MASTER_PROMPT §6.6). */
import { wsUrl } from './client'

export interface ServerEvent {
  type: string
  [key: string]: unknown
}

type Listener = (e: ServerEvent) => void

const listeners = new Set<Listener>()
let socket: WebSocket | null = null
let retry = 0
let stopped = false

export function onEvent(fn: Listener): () => void {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

export function connectEvents(): void {
  stopped = false
  const open = (): void => {
    if (stopped) return
    socket = new WebSocket(wsUrl())
    socket.onopen = () => {
      retry = 0
      listeners.forEach((l) => l({ type: 'ws.open' }))
    }
    socket.onmessage = (msg) => {
      try {
        const e = JSON.parse(msg.data as string) as ServerEvent
        if (e.type !== 'ping') listeners.forEach((l) => l(e))
      } catch {
        /* ignore malformed */
      }
    }
    socket.onclose = () => {
      listeners.forEach((l) => l({ type: 'ws.closed' }))
      if (stopped) return
      retry = Math.min(retry + 1, 6)
      setTimeout(open, 250 * 2 ** retry)
    }
  }
  open()
}

export function disconnectEvents(): void {
  stopped = true
  socket?.close()
}
