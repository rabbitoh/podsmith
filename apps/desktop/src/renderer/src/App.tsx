import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { setConnection } from './api/client'
import { connectEvents, onEvent } from './api/ws'
import { useUi } from './stores/ui'
import { usePlayback } from './stores/playback'
import { Shell } from './components/Shell'
import { Button, ErrorBox, Spinner } from './components/ui'

type Boot = { state: 'starting'; message: string } | { state: 'ready' } | { state: 'error'; message: string }

export function App() {
  const [boot, setBoot] = useState<Boot>({ state: 'starting', message: 'Starting…' })
  const qc = useQueryClient()

  useEffect(() => {
    const off = window.podsmith.onBackendStatus((m) =>
      setBoot((b) => (b.state === 'starting' ? { state: 'starting', message: m } : b))
    )
    let cancelled = false
    const connect = async (): Promise<void> => {
      const res = await window.podsmith.getBackend()
      if (cancelled) return
      if (res.ok) {
        setConnection({ url: res.info.url, token: res.info.token })
        connectEvents()
        const cfg = await window.podsmith.getConfig()
        if (!cfg.firstRunDone) useUi.getState().navigate({ name: 'first-run' })
        setBoot({ state: 'ready' })
      } else {
        setBoot({ state: 'error', message: res.error })
      }
    }
    void connect()
    return () => {
      cancelled = true
      off()
    }
  }, [])

  useEffect(() => {
    if (boot.state !== 'ready') return
    return onEvent((e) => {
      if (e.type.startsWith('job.')) {
        void qc.invalidateQueries({ queryKey: ['jobs'] })
        const job = (e.job ?? {}) as { type?: string; project_id?: string; status?: string }
        if (job.type === 'install_engine' || job.type === 'selftest') void qc.invalidateQueries({ queryKey: ['engines'] })
        if (job.project_id && (e.type === 'job.done' || e.type === 'job.failed')) {
          void qc.invalidateQueries({ queryKey: ['project', job.project_id] })
        }
        if (job.type === 'image_generate') void qc.invalidateQueries({ queryKey: ['images'] })
        if (job.type === 'clean_voice' || job.type === 'design_voice' || job.type === 'preview') {
          void qc.invalidateQueries({ queryKey: ['voices'] })
        }
      }
      if (e.type === 'engine.status') void qc.invalidateQueries({ queryKey: ['engines'] })
      if (e.type === 'images.changed') void qc.invalidateQueries({ queryKey: ['images'] })
      if (e.type === 'voices.changed') void qc.invalidateQueries({ queryKey: ['voices'] })
      if (e.type === 'line.status' && typeof e.project_id === 'string') {
        void qc.invalidateQueries({ queryKey: ['project', e.project_id, 'lines'] })
        void qc.invalidateQueries({ queryKey: ['project', e.project_id, 'timeline'] })
        void qc.invalidateQueries({ queryKey: ['project', e.project_id, 'scenes'] }) // edits can make a scene stale
      }
      if (e.type === 'scene.status' && typeof e.project_id === 'string') {
        void qc.invalidateQueries({ queryKey: ['project', e.project_id, 'scenes'] })
        void qc.invalidateQueries({ queryKey: ['project', e.project_id, 'timeline'] })
      }
      if (e.type === 'gpu.vram') usePlayback.getState().setGpu(e as never)
    })
  }, [boot.state, qc])

  if (boot.state === 'ready') return <Shell />

  return (
    <div className="h-full flex items-center justify-center">
      <div className="w-[460px] flex flex-col items-center gap-5 text-center">
        <Logo />
        {boot.state === 'starting' ? (
          <div className="flex items-center gap-3 text-muted" role="status">
            <Spinner /> <span>{boot.message}</span>
          </div>
        ) : (
          <div className="w-full flex flex-col gap-3 text-left">
            <ErrorBox title="Podsmith could not start its engine" message={boot.message} />
            <Button
              variant="primary"
              onClick={async () => {
                setBoot({ state: 'starting', message: 'Restarting…' })
                await window.podsmith.restartBackend()
                const res = await window.podsmith.getBackend()
                if (res.ok) {
                  setConnection({ url: res.info.url, token: res.info.token })
                  connectEvents()
                  setBoot({ state: 'ready' })
                } else setBoot({ state: 'error', message: res.error })
              }}
            >
              Try again
            </Button>
          </div>
        )}
      </div>
    </div>
  )
}

export function Logo({ size = 40 }: { size?: number }) {
  return (
    <div className="flex items-center gap-3">
      <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden="true">
        <rect width="40" height="40" rx="10" fill="var(--accent)" />
        <path d="M11 26V14M16 30V10M21 24V16M26 28V12M31 22V18" stroke="var(--accent-contrast)" strokeWidth="3" strokeLinecap="round" />
      </svg>
      <span className="text-2xl font-semibold tracking-tight">Podsmith</span>
    </div>
  )
}
