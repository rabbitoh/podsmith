import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { useJob, jobError } from '../../api/queries'
import type { Line, QaReport } from '../../api/types'
import { Badge, Button, Dialog, ErrorBox, Progress } from '../../components/ui'
import { Waveform } from '../../components/Waveform'
import { toast } from '../../stores/ui'

interface Result {
  engine: string
  url?: string
  duration_ms?: number
  rtf?: number
  qa?: QaReport
  warnings?: string[]
  error?: string
}

/** Render the selected line on every installed engine and pick the best (MASTER_PROMPT §3 "Audition"). */
export function AuditionDialog({ line, open, onClose }: { line: Line; open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const [jobId, setJobId] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const job = useJob(jobId)

  useEffect(() => {
    if (!open) return
    setJobId(null)
    void api
      .post<{ job_id: string }>(`/lines/${line.id}/audition`, {})
      .then((r) => setJobId(r.job_id))
      .catch((e) => toast.error('Audition failed to start', errorMessage(e)))
  }, [open, line.id])

  const use = async (engine: string): Promise<void> => {
    if (!jobId) return
    setBusy(engine)
    try {
      await api.post(`/lines/${line.id}/audition/use`, { job_id: jobId, engine })
      void qc.invalidateQueries({ queryKey: ['project', line.project_id] })
      toast.success(`Using ${engine} for this line`)
      onClose()
    } catch (e) {
      toast.error('Could not use this take', errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  const running = job.data && (job.data.status === 'queued' || job.data.status === 'running')
  const results = ((job.data?.result as { results?: Result[] } | null)?.results ?? []) as Result[]
  return (
    <Dialog open={open} onClose={onClose} title="Audition engines" width={760}>
      <div className="flex flex-col gap-3">
        <div className="text-sm text-muted italic">“{line.text}”</div>
        {running && (
          <div className="flex flex-col gap-2">
            <div className="text-sm">{job.data?.message ?? 'Queued…'}</div>
            <Progress value={job.data?.progress ?? 0} />
          </div>
        )}
        {job.data?.status === 'failed' && <ErrorBox message={jobError(job.data)} />}
        {results.map((r) => (
          <div key={r.engine} className="rounded-lg border border-border bg-surface-2 p-3 flex flex-col gap-2">
            <div className="flex items-center gap-2">
              <span className="font-semibold flex-1">{r.engine}</span>
              {r.qa && <Badge tone={r.qa.passed ? 'success' : 'danger'}>{r.qa.passed ? 'QA passed' : 'QA failed'}</Badge>}
              {r.qa?.wer != null && <Badge>WER {(r.qa.wer * 100).toFixed(0)}%</Badge>}
              {r.rtf != null && <Badge>{(1 / r.rtf).toFixed(1)}× real-time</Badge>}
              {!r.error && (
                <Button size="sm" variant="primary" loading={busy === r.engine} onClick={() => void use(r.engine)}>
                  Use this
                </Button>
              )}
            </div>
            {r.error ? <div className="text-xs text-danger">{r.error}</div> : <Waveform url={fileUrl(r.url)} height={40} label={`${r.engine} take`} />}
            {r.warnings?.map((w, i) => (
              <div key={i} className="text-[11px] text-warning">⚠ {w}</div>
            ))}
          </div>
        ))}
        {job.data?.status === 'done' && results.length === 0 && <div className="text-sm text-muted">No installed engines can render cloned voices.</div>}
      </div>
    </Dialog>
  )
}
