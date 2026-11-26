import { useMutation } from '@tanstack/react-query'
import { api } from '../../api/client'
import { jobError, useRecentJobs } from '../../api/queries'
import type { Job } from '../../api/types'
import { Icon } from '../../components/icons'
import { Badge, Button, IconButton, Progress } from '../../components/ui'
import { useUi } from '../../stores/ui'

const LABELS: Record<string, string> = {
  synthesize: 'Render line',
  design_voice: 'Design voice',
  clean_voice: 'Clean voice audio',
  preview: 'Voice preview',
  transcribe: 'Transcribe',
  audition: 'Audition engines',
  moss_scene: 'Render scene (MOSS)',
  selftest: 'Engine self-test',
  mix: 'Mixdown',
  export: 'Export',
  install_engine: 'Install engine',
  ai_outline: 'AI outline',
  ai_script: 'AI script',
  ingest_source: 'Read source',
  backchannel_bank: 'Backchannel bank',
  peaks: 'Waveform peaks',
  video_render: 'Episode video',
  sequence_render: 'Video segments',
  sequence_picture: 'Shot picture',
  image_generate: 'Pictures (Images)'
}

export function jobLabel(j: Job): string {
  return LABELS[j.type] ?? j.type
}

export function JobsDrawer() {
  const open = useUi((s) => s.jobsOpen)
  const setOpen = useUi((s) => s.setJobsOpen)
  const jobs = useRecentJobs()
  const cancel = useMutation({ mutationFn: (id: string) => api.post(`/jobs/${id}/cancel`) })
  const retry = useMutation({ mutationFn: (id: string) => api.post(`/jobs/${id}/retry`) })
  const cancelAll = useMutation({ mutationFn: () => api.post('/jobs/cancel-all') })
  if (!open) return null
  const list = jobs.data ?? []
  const active = list.filter((j) => j.status === 'queued' || j.status === 'running')
  const rest = list.filter((j) => !(j.status === 'queued' || j.status === 'running'))
  return (
    <aside className="w-[340px] shrink-0 border-l border-border bg-surface flex flex-col" aria-label="Jobs">
      <header className="h-11 flex items-center justify-between px-3 border-b border-border">
        <h2 className="text-sm font-semibold">Jobs</h2>
        <div className="flex items-center gap-1">
          {active.length > 1 && (
            <Button size="sm" variant="ghost" onClick={() => cancelAll.mutate()}>
              Cancel queued
            </Button>
          )}
          <IconButton label="Close jobs" onClick={() => setOpen(false)}>
            <Icon.X />
          </IconButton>
        </div>
      </header>
      <div className="flex-1 overflow-auto p-2 flex flex-col gap-1.5">
        {list.length === 0 && <div className="text-muted text-center py-10">No jobs yet.</div>}
        {[...active, ...rest].map((j) => (
          <div key={j.id} className="rounded-md bg-surface-2 border border-border p-2.5 flex flex-col gap-1.5">
            <div className="flex items-center gap-2">
              <span className="font-medium flex-1 truncate">{jobLabel(j)}</span>
              {j.engine && <Badge>{j.engine}</Badge>}
              <Badge tone={j.status === 'done' ? 'success' : j.status === 'failed' ? 'danger' : j.status === 'running' ? 'accent' : 'neutral'}>
                {j.status}
              </Badge>
            </div>
            {(j.status === 'running' || j.status === 'queued') && <Progress value={j.progress} />}
            {j.message && j.status === 'running' && <div className="text-xs text-muted truncate">{j.message}</div>}
            {j.status === 'failed' && <div className="text-xs text-danger break-words line-clamp-3">{jobError(j)}</div>}
            <div className="flex gap-1 justify-end">
              {(j.status === 'queued' || j.status === 'running') && (
                <Button size="sm" variant="ghost" onClick={() => cancel.mutate(j.id)}>
                  Cancel
                </Button>
              )}
              {(j.status === 'failed' || j.status === 'cancelled') && (
                <Button size="sm" variant="ghost" onClick={() => retry.mutate(j.id)}>
                  Retry
                </Button>
              )}
            </div>
          </div>
        ))}
      </div>
    </aside>
  )
}
