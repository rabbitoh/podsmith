import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { useEngines, useJob, jobError } from '../../api/queries'
import { useShowMock } from '../../api/useShowMock'
import type { Engine } from '../../api/types'
import { Icon } from '../../components/icons'
import { Badge, Button, Progress, Spinner } from '../../components/ui'
import { usePlayback } from '../../stores/playback'
import { toast } from '../../stores/ui'

const STATUS: Record<string, { tone: 'success' | 'warning' | 'danger' | 'neutral' | 'accent'; label: string }> = {
  available: { tone: 'success', label: 'Installed' },
  running: { tone: 'accent', label: 'Running' },
  installing: { tone: 'warning', label: 'Installing…' },
  not_installed: { tone: 'neutral', label: 'Not installed' },
  unavailable: { tone: 'danger', label: 'Unavailable' }
}

export function EnginesPanel() {
  const engines = useEngines()
  const showMock = useShowMock()
  return (
    <div className="max-w-4xl flex flex-col gap-4">
      <div>
        <h2 className="text-lg font-semibold">Speech engines</h2>
        <p className="text-muted mt-1">
          Each engine runs locally on your GPU in its own isolated Python environment. Only commercially licensed models are offered.
          Installing downloads the environment and model weights (several GB each).
        </p>
      </div>
      {engines.isLoading && <Spinner />}
      {engines.data
        ?.filter((e) => e.kind !== 'mock' || showMock)
        .map((e) => <EngineCard key={e.id} engine={e} />)}
    </div>
  )
}

function EngineCard({ engine }: { engine: Engine }) {
  const qc = useQueryClient()
  const [jobId, setJobId] = useState<string | null>(null)
  const [testJob, setTestJob] = useState<string | null>(null)
  const job = useJob(jobId)
  const test = useJob(testJob)
  const play = usePlayback((s) => s.play)
  const playing = usePlayback((s) => s.playingKey)
  const st = STATUS[engine.status] ?? STATUS.not_installed
  const install = useMutation({
    mutationFn: () => api.post<{ job_id: string }>(`/engines/${engine.id}/install`),
    onSuccess: (r) => setJobId(r.job_id),
    onError: (e) => toast.error('Install failed to start', errorMessage(e))
  })
  const selftest = useMutation({
    mutationFn: () => api.post<{ job_id: string }>(`/engines/${engine.id}/selftest`),
    onSuccess: (r) => setTestJob(r.job_id),
    onError: (e) => toast.error('Self-test failed to start', errorMessage(e))
  })
  const reset = useMutation({
    mutationFn: () => api.post(`/engines/${engine.id}/reset`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['engines'] })
  })
  const installing = job.data && (job.data.status === 'queued' || job.data.status === 'running')
  const testing = test.data && (test.data.status === 'queued' || test.data.status === 'running')
  const testUrl = test.data?.status === 'done' ? (test.data.result?.url as string | undefined) : undefined
  const caps = engine.capabilities
  const measured = engine.default_model ? engine.measured[engine.default_model] : undefined

  return (
    <div className="rounded-lg border border-border bg-surface p-4 flex flex-col gap-3">
      <div className="flex items-start gap-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <h3 className="font-semibold text-sm">{engine.name}</h3>
            <Badge tone={st.tone}>{st.label}</Badge>
            {engine.experimental && <Badge tone="warning">Experimental</Badge>}
            {engine.licence && <Badge tone="info">{engine.licence}</Badge>}
            {engine.watermark && (
              <Badge tone="neutral" title="This engine embeds an inaudible provenance watermark in its output">
                <Icon.Shield size={11} className="mr-1" /> Watermarked ({engine.watermark})
              </Badge>
            )}
          </div>
          <p className="text-muted mt-1">{engine.description}</p>
          {caps && (
            <div className="flex gap-1.5 flex-wrap mt-2">
              {caps.clone && <Badge>Cloning</Badge>}
              {caps.design && <Badge>Voice design</Badge>}
              {caps.instruct && <Badge>Instructed delivery</Badge>}
              {caps.emotion_tags && <Badge>Emotion tags</Badge>}
              {Object.keys(caps.nonverbal_tags).length > 0 && <Badge>Non-verbal tags</Badge>}
              {caps.dialogue_native && <Badge>Native dialogue</Badge>}
              {caps.tools.length > 0 && <Badge>{caps.tools.join(' · ')}</Badge>}
            </div>
          )}
          {(measured?.vram_mb || measured?.rtf) && (
            <div className="text-xs text-faint mt-2 mono">
              {measured.vram_mb ? `VRAM ${(measured.vram_mb / 1024).toFixed(1)} GB` : ''}
              {measured.rtf ? ` · RTF ${measured.rtf.toFixed(2)} (${(1 / measured.rtf).toFixed(1)}× real-time)` : ''}
            </div>
          )}
        </div>
        <div className="flex flex-col gap-2 items-end shrink-0">
          {engine.status === 'not_installed' && (
            <Button variant="primary" icon={<Icon.Download size={14} />} loading={install.isPending || Boolean(installing)} onClick={() => install.mutate()}>
              Install{engine.download_gb ? ` (~${engine.download_gb} GB)` : ''}
            </Button>
          )}
          {(engine.status === 'available' || engine.status === 'running') && (
            <div className="flex gap-2">
              <Button icon={<Icon.Play size={12} />} loading={selftest.isPending || Boolean(testing)} onClick={() => selftest.mutate()}>
                Self-test
              </Button>
              <Button variant="ghost" icon={<Icon.Refresh size={13} />} onClick={() => install.mutate()} disabled={Boolean(installing)}>
                Reinstall
              </Button>
            </div>
          )}
          {engine.status === 'unavailable' && (
            <Button onClick={() => reset.mutate()} icon={<Icon.Refresh size={13} />}>
              Reset &amp; retry
            </Button>
          )}
          {testUrl && (
            <Button variant="ghost" size="sm" icon={playing === `test-${engine.id}` ? <Icon.Stop size={11} /> : <Icon.Play size={11} />} onClick={() => play(`test-${engine.id}`, fileUrl(testUrl))}>
              Play self-test
            </Button>
          )}
        </div>
      </div>
      {installing && (
        <div className="flex flex-col gap-1">
          <Progress value={job.data?.progress ?? 0} />
          <div className="text-xs text-muted">{job.data?.message ?? 'Queued…'}</div>
        </div>
      )}
      {job.data?.status === 'failed' && <div className="text-xs text-danger whitespace-pre-wrap break-words max-h-40 overflow-auto mono">{jobError(job.data)}</div>}
      {test.data?.status === 'failed' && <div className="text-xs text-danger whitespace-pre-wrap break-words">{jobError(test.data)}</div>}
      {engine.error && engine.status !== 'installing' && !installing && (
        <details className="text-xs text-danger">
          <summary className="cursor-pointer">Last error</summary>
          <pre className="whitespace-pre-wrap break-words mono mt-1 max-h-48 overflow-auto">{engine.error}</pre>
        </details>
      )}
    </div>
  )
}
