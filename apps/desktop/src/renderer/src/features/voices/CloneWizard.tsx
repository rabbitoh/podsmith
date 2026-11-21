import { useCallback, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { useEngines, useJob, useSettings, jobError } from '../../api/queries'
import type { CloneDraft, ConsentSource, Voice } from '../../api/types'
import { Icon } from '../../components/icons'
import { Badge, Button, Chip, ErrorBox, Field, Input, Progress, Select, Textarea, cx } from '../../components/ui'
import { Waveform } from '../../components/Waveform'
import { toast, useUi } from '../../stores/ui'
import { ACCENTS } from './VoiceLibrary'
import { Recorder } from './Recorder'

type Step = 'source' | 'consent' | 'clean' | 'details'
const STEPS: { id: Step; label: string }[] = [
  { id: 'source', label: 'Audio' },
  { id: 'consent', label: 'Consent' },
  { id: 'clean', label: 'Clean up' },
  { id: 'details', label: 'Save' }
]

interface DraftState extends Omit<CloneDraft, 'steps'> {
  steps: { step: string; enabled: boolean; url?: string | null; note?: string }[]
  step_settings: { isolate: boolean | 'auto'; denoise: boolean; trim: boolean; normalize: boolean }
}

export default function CloneWizard() {
  const navigate = useUi((s) => s.navigate)
  const qc = useQueryClient()
  const settings = useSettings()
  const engines = useEngines()
  const [step, setStep] = useState<Step>('source')
  const [mode, setMode] = useState<'upload' | 'record'>('upload')
  const [filesSel, setFilesSel] = useState<File[]>([])
  const [consent, setConsent] = useState<{ source: ConsentSource | ''; subject: string; note: string; confirmed: boolean }>({
    source: '',
    subject: '',
    note: '',
    confirmed: false
  })
  const [draftId, setDraftId] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [region, setRegion] = useState<{ start: number; end: number } | null>(null)
  const [details, setDetails] = useState({ name: '', accent: 'en-AU', tags: '', engine: '', transcript: '' })
  const [saving, setSaving] = useState(false)
  const [showOriginal, setShowOriginal] = useState(false)
  const dropRef = useRef<HTMLInputElement>(null)

  const job = useJob(jobId)
  const jobDone = job.data?.status === 'done'
  const draft = useQuery({
    queryKey: ['draft', draftId, job.data?.status],
    queryFn: () => api.get<DraftState>(`/voices/drafts/${draftId}`),
    enabled: Boolean(draftId) && jobDone
  })
  const d = draft.data

  const upload = async (): Promise<void> => {
    setUploading(true)
    setUploadError(null)
    try {
      const fd = new FormData()
      for (const f of filesSel) fd.append('files', f)
      const r = await api.upload<{ draft_id: string; job_id: string }>('/voices/clone/upload', fd)
      setDraftId(r.draft_id)
      setJobId(r.job_id)
      setStep('clean')
    } catch (e) {
      setUploadError(errorMessage(e))
    } finally {
      setUploading(false)
    }
  }

  const reclean = async (opts: { steps?: Partial<DraftState['step_settings']>; region?: [number, number] }): Promise<void> => {
    if (!draftId) return
    const r = await api.post<{ job_id: string }>(`/voices/drafts/${draftId}/clean`, {
      steps: { ...(d?.step_settings ?? {}), ...(opts.steps ?? {}) },
      region: opts.region
    })
    setJobId(r.job_id)
  }

  const save = async (): Promise<void> => {
    if (!draftId) return
    setSaving(true)
    try {
      const r = await api.post<{ voice: Voice }>(`/voices/drafts/${draftId}/save`, {
        name: details.name,
        accent: details.accent || null,
        tags: details.tags.split(',').map((t) => t.trim()).filter(Boolean),
        default_engine: details.engine || settings.data?.default_engine,
        anchor_transcript: details.transcript || d?.anchor_transcript,
        consent_source: consent.source,
        consent_subject: consent.subject || null,
        consent_note: consent.note || null,
        consent_confirmed: consent.confirmed
      })
      void qc.invalidateQueries({ queryKey: ['voices'] })
      toast.success(`Saved “${r.voice.name}”`, 'Rendering a preview in the background…')
      navigate({ name: 'voices' })
    } catch (e) {
      toast.error('Could not save voice', errorMessage(e))
    } finally {
      setSaving(false)
    }
  }

  const onFiles = useCallback((list: FileList | File[]) => {
    const arr = Array.from(list).filter((f) => /\.(wav|mp3|m4a|flac|ogg|webm|opus|aac|mp4)$/i.test(f.name))
    if (arr.length === 0) toast.error('Unsupported file', 'Use WAV, MP3, M4A, FLAC, OGG or WebM audio.')
    setFilesSel((prev) => [...prev, ...arr])
  }, [])

  const running = job.data && (job.data.status === 'queued' || job.data.status === 'running')
  const cloneEngines = (engines.data ?? []).filter((e) => e.capabilities?.clone && e.kind !== 'tools')
  const stepIdx = STEPS.findIndex((s) => s.id === step)

  return (
    <div className="flex-1 min-h-0 overflow-auto">
      <div className="max-w-3xl mx-auto px-6 py-6 flex flex-col gap-5">
        <div className="flex items-center gap-3">
          <Button variant="ghost" size="sm" onClick={() => navigate({ name: 'voices' })}>
            ← Voices
          </Button>
          <h1 className="text-lg font-semibold">Clone a voice</h1>
        </div>
        <ol className="flex gap-2" aria-label="Steps">
          {STEPS.map((s, i) => (
            <li key={s.id} className={cx('flex-1 h-8 rounded-md flex items-center justify-center text-xs border', i === stepIdx ? 'border-accent text-accent' : i < stepIdx ? 'border-border text-text bg-surface-2' : 'border-border text-faint')}>
              {i + 1}. {s.label}
            </li>
          ))}
        </ol>

        {step === 'source' && (
          <section className="flex flex-col gap-4">
            <div className="flex gap-2">
              <Chip active={mode === 'upload'} onClick={() => setMode('upload')}>
                Upload audio
              </Chip>
              <Chip active={mode === 'record'} onClick={() => setMode('record')}>
                Record in app
              </Chip>
            </div>
            {mode === 'upload' ? (
              <div
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault()
                  onFiles(e.dataTransfer.files)
                }}
                onClick={() => dropRef.current?.click()}
                className="rounded-lg border-2 border-dashed border-border hover:border-accent bg-surface p-10 flex flex-col items-center gap-2 cursor-pointer text-center"
              >
                <Icon.Upload size={28} className="text-muted" />
                <div className="font-medium">Drop audio files here, or click to browse</div>
                <div className="text-xs text-muted">WAV, MP3, M4A, FLAC, OGG, WebM · 3 seconds to 10 minutes · several clips are combined</div>
                <input ref={dropRef} type="file" multiple accept="audio/*,.webm,.opus" className="hidden" onChange={(e) => e.target.files && onFiles(e.target.files)} />
              </div>
            ) : (
              <Recorder onDone={(f) => setFilesSel([f])} />
            )}
            {filesSel.length > 0 && (
              <ul className="flex flex-col gap-1">
                {filesSel.map((f, i) => (
                  <li key={i} className="flex items-center gap-2 text-sm bg-surface-2 rounded-md px-3 py-1.5">
                    <Icon.File size={14} className="text-muted" />
                    <span className="flex-1 truncate">{f.name}</span>
                    <span className="text-xs text-faint">{(f.size / 1024 / 1024).toFixed(1)} MB</span>
                    <button aria-label={`Remove ${f.name}`} className="text-faint hover:text-danger" onClick={() => setFilesSel(filesSel.filter((_, j) => j !== i))}>
                      <Icon.X size={14} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <div className="flex justify-end">
              <Button variant="primary" disabled={filesSel.length === 0} onClick={() => setStep('consent')}>
                Continue
              </Button>
            </div>
          </section>
        )}

        {step === 'consent' && (
          <section className="flex flex-col gap-4">
            <p className="text-muted">Only clone voices you have the right to use. Podsmith stores this consent record with the voice.</p>
            <div className="flex flex-col gap-2" role="radiogroup" aria-label="Voice source">
              {(
                [
                  ['self', 'My own voice'],
                  ['consented', 'A person who has given me permission'],
                  ['licensed', 'A licensed / stock voice sample']
                ] as const
              ).map(([val, label]) => (
                <label key={val} className={cx('flex items-center gap-3 rounded-md border px-3 py-2.5 cursor-pointer', consent.source === val ? 'border-accent bg-accent/5' : 'border-border')}>
                  <input type="radio" name="consent" checked={consent.source === val} onChange={() => setConsent({ ...consent, source: val })} />
                  {label}
                </label>
              ))}
            </div>
            {consent.source && consent.source !== 'self' && (
              <div className="grid grid-cols-2 gap-3">
                <Field label={consent.source === 'licensed' ? 'Licence / source' : "Person's name"}>
                  <Input value={consent.subject} onChange={(e) => setConsent({ ...consent, subject: e.target.value })} />
                </Field>
                <Field label="Note (optional)">
                  <Input value={consent.note} onChange={(e) => setConsent({ ...consent, note: e.target.value })} placeholder="e.g. written consent 2026-11-20" />
                </Field>
              </div>
            )}
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={consent.confirmed} onChange={(e) => setConsent({ ...consent, confirmed: e.target.checked })} />I confirm I have the right to clone this voice.
            </label>
            {uploadError && <ErrorBox message={uploadError} />}
            <div className="flex justify-between">
              <Button variant="ghost" onClick={() => setStep('source')}>
                Back
              </Button>
              <Button variant="primary" disabled={!consent.source || !consent.confirmed} loading={uploading} onClick={() => void upload()}>
                Upload &amp; clean up
              </Button>
            </div>
          </section>
        )}

        {step === 'clean' && (
          <section className="flex flex-col gap-4">
            {running && (
              <div className="rounded-lg border border-border bg-surface p-4 flex flex-col gap-2">
                <div className="text-sm">{job.data?.message ?? 'Queued…'}</div>
                <Progress value={job.data?.progress ?? 0} />
              </div>
            )}
            {job.data?.status === 'failed' && <ErrorBox title="Cleanup failed" message={jobError(job.data)} onRetry={() => void reclean({})} />}
            {d && !running && (
              <>
                {d.warnings.length > 0 && (
                  <div className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm flex flex-col gap-1">
                    {d.warnings.map((w, i) => (
                      <div key={i} className="flex gap-2">
                        <Icon.Alert size={14} className="text-warning mt-0.5" /> {w}
                      </div>
                    ))}
                  </div>
                )}
                <div className="rounded-lg border border-border bg-surface p-4 flex flex-col gap-3">
                  <div className="flex items-center gap-2">
                    <h3 className="font-semibold flex-1">Before / after</h3>
                    <Chip active={showOriginal} onClick={() => setShowOriginal(true)}>
                      Original
                    </Chip>
                    <Chip active={!showOriginal} onClick={() => setShowOriginal(false)}>
                      Cleaned
                    </Chip>
                  </div>
                  <Waveform
                    key={showOriginal ? 'orig' : 'clean'}
                    url={fileUrl(showOriginal ? d.original_url : d.cleaned_url)}
                    height={72}
                    label={showOriginal ? 'original audio' : 'cleaned audio'}
                    region={showOriginal ? null : region ?? { start: d.anchor_start_s, end: d.anchor_end_s }}
                    onRegionChange={showOriginal ? undefined : setRegion}
                  />
                  <div className="text-xs text-muted">
                    The highlighted region is the <b>reference clip</b> used for cloning (best 8–12 s found automatically). Drag or resize it, then
                    apply.
                  </div>
                  <div className="flex gap-2 flex-wrap items-center">
                    {d.steps.map((s) => (
                      <Badge key={s.step} tone={s.enabled ? 'success' : 'neutral'} title={s.note}>
                        {s.enabled ? '✓' : '–'} {s.step}
                        {s.note ? ` · ${s.note}` : ''}
                      </Badge>
                    ))}
                  </div>
                  <div className="flex gap-4 flex-wrap text-sm">
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={d.step_settings.isolate !== false}
                        onChange={(e) => void reclean({ steps: { isolate: e.target.checked ? 'auto' : false } })}
                      />
                      Isolate voice from music
                    </label>
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={d.step_settings.denoise} onChange={(e) => void reclean({ steps: { denoise: e.target.checked } })} />
                      Denoise
                    </label>
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={d.step_settings.trim} onChange={(e) => void reclean({ steps: { trim: e.target.checked } })} />
                      Trim silences
                    </label>
                  </div>
                  <div className="flex gap-2">
                    <Button size="sm" disabled={!region} onClick={() => region && void reclean({ region: [region.start, region.end] })}>
                      Use selected region as reference
                    </Button>
                  </div>
                </div>
                <div className="rounded-lg border border-border bg-surface p-4 flex flex-col gap-2">
                  <div className="text-xs text-muted">Reference clip</div>
                  <Waveform url={fileUrl(d.anchor_url)} height={44} label="reference clip" />
                  <div className="text-xs text-muted mt-1">Detected transcript (whole recording)</div>
                  <div className="text-sm text-muted max-h-24 overflow-auto">{d.transcript || '— (install the Tools engine for automatic transcription)'}</div>
                </div>
                <div className="flex justify-end">
                  <Button
                    variant="primary"
                    onClick={() => {
                      setDetails((x) => ({ ...x, transcript: d.anchor_transcript, engine: x.engine || settings.data?.default_engine || '' }))
                      setStep('details')
                    }}
                  >
                    Continue
                  </Button>
                </div>
              </>
            )}
          </section>
        )}

        {step === 'details' && (
          <section className="flex flex-col gap-4">
            <div className="grid grid-cols-2 gap-3">
              <Field label="Voice name">
                <Input autoFocus value={details.name} onChange={(e) => setDetails({ ...details, name: e.target.value })} placeholder="e.g. Chris — warm host" />
              </Field>
              <Field label="Accent">
                <Select value={details.accent} onChange={(v) => setDetails({ ...details, accent: v })} options={ACCENTS} />
              </Field>
              <Field label="Default engine">
                <Select
                  value={details.engine}
                  onChange={(v) => setDetails({ ...details, engine: v })}
                  options={cloneEngines.map((e) => ({ value: e.id, label: e.name + (e.status === 'not_installed' ? ' (not installed)' : '') }))}
                />
              </Field>
              <Field label="Tags" hint="Comma separated">
                <Input value={details.tags} onChange={(e) => setDetails({ ...details, tags: e.target.value })} placeholder="host, warm, male" />
              </Field>
            </div>
            <Field label="Reference transcript" hint="What is said in the reference clip — fix any mistakes; accuracy matters for cloning.">
              <Textarea rows={3} value={details.transcript} onChange={(e) => setDetails({ ...details, transcript: e.target.value })} />
            </Field>
            <div className="flex justify-between">
              <Button variant="ghost" onClick={() => setStep('clean')}>
                Back
              </Button>
              <Button variant="primary" disabled={!details.name.trim()} loading={saving} onClick={() => void save()}>
                Save voice
              </Button>
            </div>
          </section>
        )}
      </div>
    </div>
  )
}
