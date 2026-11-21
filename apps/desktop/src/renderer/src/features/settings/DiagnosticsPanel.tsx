import { useMutation } from '@tanstack/react-query'
import { api, errorMessage } from '../../api/client'
import { useHealth } from '../../api/queries'
import { usePlayback } from '../../stores/playback'
import { toast } from '../../stores/ui'
import { Button, Section } from '../../components/ui'

export function DiagnosticsPanel() {
  const health = useHealth()
  const gpu = usePlayback((s) => s.gpu)
  const h = health.data
  const bundle = useMutation({
    mutationFn: () => api.post<{ path: string; filename: string }>('/system/debug-bundle'),
    onSuccess: (r) => {
      toast.success('Debug bundle saved', `${r.filename} — logs and system info only, no audio or API keys.`)
      void window.podsmith.reveal(r.path)
    },
    onError: (e) => toast.error('Could not create the debug bundle', errorMessage(e))
  })
  return (
    <div className="max-w-3xl flex flex-col gap-4">
      <h2 className="text-lg font-semibold">Diagnostics</h2>
      <Section title="System">
        <dl className="grid grid-cols-[180px_1fr] gap-y-2 text-sm">
          <dt className="text-muted">Version</dt>
          <dd>{h?.version}</dd>
          <dt className="text-muted">GPU</dt>
          <dd>{h?.gpu ? `${h.gpu.name} — ${(h.gpu.vram_total_mb / 1024).toFixed(1)} GB` : 'Not detected'}</dd>
          <dt className="text-muted">VRAM in use</dt>
          <dd>{h?.gpu ? `${(h.gpu.vram_used_mb / 1024).toFixed(1)} GB` : '–'}</dd>
          <dt className="text-muted">Loaded models</dt>
          <dd>{gpu?.loaded.length ? gpu.loaded.map((l) => `${l.engine}/${l.model}`).join(', ') : 'None'}</dd>
          <dt className="text-muted">FFmpeg</dt>
          <dd className="mono text-xs">{h?.ffmpeg_version ?? 'Not found — install with: winget install --id Gyan.FFmpeg.Shared -e'}</dd>
          <dt className="text-muted">Data folder</dt>
          <dd className="mono text-xs">{h?.data_dir}</dd>
        </dl>
      </Section>
      <Section title="Logs and bug reports">
        <div className="flex gap-2 items-center flex-wrap">
          <Button onClick={() => h && void window.podsmith.openPath(`${h.data_dir}\\logs`)}>Open logs folder</Button>
          <Button loading={bundle.isPending} onClick={() => bundle.mutate()}>
            Export debug bundle
          </Button>
          <span className="text-xs text-muted">A zip of logs, engine status and settings to attach to a bug report. No audio, scripts or API keys.</span>
        </div>
      </Section>
    </div>
  )
}
