import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { useTimeline } from '../../api/hooks'
import { jobError, useActiveJobs, useJob } from '../../api/queries'
import { Icon } from '../../components/icons'
import { Badge, Button, ErrorBox, Field, IconButton, Input, Progress, Section, Select, Spinner, Textarea } from '../../components/ui'
import { toast } from '../../stores/ui'
import { flushScript } from '../project/useScript'
import { formatTime, rangeFrom } from '../export/range'

interface VideoSpeaker {
  id: string
  name: string
  color: string
  prompt: string
  default_prompt: string
  portrait_url: string | null
}
interface BgSettings {
  prompt: string
  loop_s: number
  subtitles: boolean
  speakers: boolean
  waveform: boolean
  title: boolean
  image_url: string | null
}
interface VideoView {
  settings: { mode: 'talking' | 'background'; size: string; max_chunk_s: number; min_shot_s: number; continuity: 'speaker' | 'portrait'; scene: string }
  bg: BgSettings
  default_bg_prompt: string
  speakers: VideoSpeaker[]
  sizes: { value: string; label: string }[]
  plan: { shots: number; chunks: number; video_s: number; duration_ms: number; estimated_s: number; missing_portraits: string[]; footage_s?: number }
  comfy_url: string
}
interface ComfyStatus {
  ok: boolean
  url: string
  error?: string
  version?: string
  gpu?: string
  vram_free_mb?: number
  missing_models?: string[]
  missing_nodes?: string[]
}
interface Output {
  kind: string
  label: string
  path: string
  url: string
  filename: string
}

function duration(s: number): string {
  if (s < 90) return `${Math.max(1, Math.round(s))} s`
  const m = Math.round(s / 60)
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`
}

export default function VideoTab({ pid }: { pid: string }) {
  const qc = useQueryClient()
  const timeline = useTimeline(pid)
  const durationMs = timeline.data?.duration_ms ?? 0
  const [range, setRange] = useState({ on: true, start: '0:00', end: '0:30' })
  const ranged = range.on ? rangeFrom(range.start, range.end, durationMs) : null
  const rangeMs = ranged && 'range' in ranged ? ranged.range : null
  const view = useQuery({
    queryKey: ['video', pid, rangeMs?.[0], rangeMs?.[1]],
    queryFn: () => api.get<VideoView>(`/projects/${pid}/video${rangeMs ? `?start_ms=${rangeMs[0]}&end_ms=${rangeMs[1]}` : ''}`)
  })
  const [comfyUrl, setComfyUrl] = useState('')
  const status = useQuery({
    queryKey: ['video', 'status', view.data?.comfy_url],
    queryFn: () => api.get<ComfyStatus>('/video/status'),
    enabled: Boolean(view.data),
    refetchInterval: (q) => (q.state.data?.ok ? false : 10000)
  })
  const active = useActiveJobs()
  const [jobId, setJobId] = useState<string | null>(null)
  const job = useJob(jobId)
  const exports = useQuery({
    queryKey: ['exports', pid, job.data?.status],
    queryFn: () => api.get<{ id: string; created_at: string; outputs: Output[] }[]>(`/projects/${pid}/exports`)
  })

  useEffect(() => {
    if (view.data && !comfyUrl) setComfyUrl(view.data.comfy_url)
  }, [view.data, comfyUrl])
  useEffect(() => {
    // pick up a render that's already going (e.g. after switching tabs or restarting the app)
    const running = active.data?.find((j) => j.type === 'video_render' && j.project_id === pid)
    if (running && running.id !== jobId) setJobId(running.id)
  }, [active.data, pid, jobId])
  useEffect(() => {
    if (job.data?.status === 'done' || job.data?.status === 'failed') void qc.invalidateQueries({ queryKey: ['video', pid] })
  }, [job.data?.status, pid, qc])

  const refresh = (v: VideoView): void => {
    qc.setQueryData(['video', pid, rangeMs?.[0], rangeMs?.[1]], v)
    void qc.invalidateQueries({ queryKey: ['video', pid] })
  }
  const save = useMutation({
    mutationFn: (patch: Record<string, unknown>) => api.put<VideoView>(`/projects/${pid}/video`, patch),
    onSuccess: refresh,
    onError: (e) => toast.error('Could not save', errorMessage(e))
  })
  const start = useMutation({
    mutationFn: async () => {
      await flushScript(pid, qc)
      return api.post<{ job_id: string }>(`/projects/${pid}/video/render`, { range_ms: rangeMs ?? undefined })
    },
    onSuccess: (r) => setJobId(r.job_id),
    onError: (e) => toast.error('Video render failed to start', errorMessage(e))
  })
  const cancel = useMutation({ mutationFn: (id: string) => api.post(`/jobs/${id}/cancel`) })

  if (view.isLoading || !view.data) return <div className="p-6">{view.isError ? <ErrorBox title="Could not load" message={errorMessage(view.error)} /> : <Spinner />}</div>
  const v = view.data
  const st = status.data
  const running = job.data && (job.data.status === 'queued' || job.data.status === 'running')
  const result = job.data?.status === 'done' ? (job.data.result as { outputs: Output[]; folder: string; rendered: number; reused: number }) : null
  const videos = (exports.data ?? []).flatMap((e) => e.outputs.filter((o) => o.kind === 'video' && /^(Talking|Background) video/.test(o.label)).map((o) => ({ ...o, created_at: e.created_at })))
  const canRender = Boolean(st?.ok) && v.plan.chunks > 0 && !(ranged && 'error' in ranged)
  const background = v.settings.mode === 'background'

  return (
    <div className="flex-1 overflow-auto">
      <div className="max-w-6xl mx-auto p-6 grid grid-cols-[1fr_380px] gap-5">
        <div className="flex flex-col gap-4">
          <Section title="ComfyUI">
            <div className="flex flex-col gap-3">
              <p className="text-sm text-muted">
                Podsmith sends your episode to ComfyUI in short chunks and LTX-2.3 animates each speaker&apos;s portrait to lip-sync their lines.
                The camera cuts to whoever is talking, and each chunk carries on from the last frame of the one before.
              </p>
              <div className="flex gap-2 items-end">
                <Field label="Address" className="flex-1">
                  <Input value={comfyUrl} onChange={(e) => setComfyUrl(e.target.value)} placeholder="http://127.0.0.1:8188" />
                </Field>
                <Button
                  onClick={() => {
                    save.mutate({ comfy_url: comfyUrl })
                    void status.refetch()
                  }}
                  loading={status.isFetching}
                >
                  Check
                </Button>
              </div>
              {st && !st.ok && st.error && <ErrorBox title="ComfyUI not reachable" message={`${st.error} Comfy Desktop listens on 8000 or 8188 — check Settings → Server in ComfyUI.`} onRetry={() => void status.refetch()} />}
              {st?.ok === false && !st.error && (
                <div className="text-sm text-warning flex flex-col gap-1">
                  <div>ComfyUI is running but is missing what this needs. Open the “LTX-2.3: Image Audio to Video” template in ComfyUI to download the models.</div>
                  {[...(st.missing_models ?? []), ...(st.missing_nodes ?? [])].map((m) => (
                    <div key={m} className="mono text-xs">
                      • {m}
                    </div>
                  ))}
                </div>
              )}
              {st?.ok && (
                <div className="flex gap-2 flex-wrap">
                  <Badge tone="success">Connected</Badge>
                  {st.version && <Badge>ComfyUI {st.version}</Badge>}
                  {st.gpu && <Badge>{st.gpu.replace(/^cuda:\d+\s*/, '').split(' : ')[0]}</Badge>}
                  <Badge>LTX-2.3 models ready</Badge>
                </div>
              )}
            </div>
          </Section>

          <Section title="Style">
            <div className="grid grid-cols-2 gap-3">
              {(
                [
                  ['talking', 'Talking heads', 'A portrait per speaker, lip-synced, cutting to whoever is talking.'],
                  ['background', 'Background video', 'Footage made from a prompt behind captions, speaker names and a waveform — an audiogram with moving pictures.']
                ] as const
              ).map(([mode, label, hint]) => (
                <button
                  key={mode}
                  aria-pressed={v.settings.mode === mode}
                  onClick={() => v.settings.mode !== mode && save.mutate({ mode })}
                  className={`text-left rounded-md border p-3 flex flex-col gap-1 ${v.settings.mode === mode ? 'border-accent bg-accent/10' : 'border-border bg-surface-2 hover:border-accent/60'}`}
                >
                  <span className="font-medium">{label}</span>
                  <span className="text-xs text-muted">{hint}</span>
                </button>
              ))}
            </div>
          </Section>

          {background && <BackgroundSections pid={pid} view={v} onChange={refresh} save={(patch) => save.mutate(patch)} />}

          {!background && (
          <>
          <Section title="Cast">
            <div className="flex flex-col gap-3">
              {v.speakers.length === 0 && <div className="text-sm text-warning">Add speakers to the project first.</div>}
              {v.speakers.map((s) => (
                <SpeakerRow key={s.id} pid={pid} speaker={s} onChange={refresh} onPrompt={(prompt) => save.mutate({ speakers: { [s.id]: { prompt } } })} />
              ))}
              <div className="text-xs text-faint">
                Use a clear, front-facing picture with the face and shoulders in frame — photo or illustration. It&apos;s cropped to the video&apos;s shape.
              </div>
            </div>
          </Section>

          <Section title="Look">
            <div className="flex flex-col gap-3">
              <Field label="Scene (added to every speaker's prompt)">
                <Textarea rows={2} defaultValue={v.settings.scene} onBlur={(e) => e.target.value !== v.settings.scene && save.mutate({ scene: e.target.value })} placeholder="e.g. a cosy home podcast studio with bookshelves, warm lamp light, a studio microphone on the desk" />
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="Video size">
                  <Select value={v.settings.size} onChange={(size) => save.mutate({ size })} options={v.sizes} />
                </Field>
                <Field label="Between cuts" hint="Continuing keeps each person's pose and lighting consistent; restarting avoids slow drift on long episodes.">
                  <Select
                    value={v.settings.continuity}
                    onChange={(continuity) => save.mutate({ continuity })}
                    options={[
                      { value: 'speaker', label: "Continue from that speaker's last frame" },
                      { value: 'portrait', label: 'Restart from the portrait' }
                    ]}
                  />
                </Field>
                <Field label="Chunk length" hint="Longer chunks mean fewer joins; shorter chunks use less VRAM.">
                  <Select value={String(v.settings.max_chunk_s)} onChange={(x) => save.mutate({ max_chunk_s: Number(x) })} options={[5, 7, 9, 12, 15].map((n) => ({ value: String(n), label: `up to ${n} s` }))} />
                </Field>
                <Field label="Shortest shot" hint="Quick interjections shorter than this stay on the current speaker.">
                  <Select value={String(v.settings.min_shot_s)} onChange={(x) => save.mutate({ min_shot_s: Number(x) })} options={[0, 1, 1.5, 2, 3, 4].map((n) => ({ value: String(n), label: n ? `${n} s` : 'Cut on every line' }))} />
                </Field>
              </div>
            </div>
          </Section>
          </>
          )}
        </div>

        <div className="flex flex-col gap-4">
          <Section title="Render">
            <div className="flex flex-col gap-3">
              <div className="flex gap-3 items-center flex-wrap text-sm">
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={range.on} onChange={(e) => setRange({ ...range, on: e.target.checked })} /> Only part
                </label>
                {range.on && (
                  <>
                    <Input aria-label="Video range start" value={range.start} onChange={(e) => setRange({ ...range, start: e.target.value })} className="w-16 h-8 mono text-xs" />
                    <span className="text-muted">to</span>
                    <Input aria-label="Video range end" value={range.end} onChange={(e) => setRange({ ...range, end: e.target.value })} className="w-16 h-8 mono text-xs" />
                  </>
                )}
                <span className="text-xs text-faint">of {formatTime(durationMs)}</span>
              </div>
              {ranged && 'error' in ranged && <div className="text-xs text-danger">{ranged.error}</div>}
              {range.on && <div className="text-xs text-faint">Try a short section first to check the look before rendering the whole episode.</div>}
              <dl className="grid grid-cols-2 gap-y-1 text-sm">
                <dt className="text-muted">Video length</dt>
                <dd>{formatTime(v.plan.video_s * 1000)}</dd>
                {background ? (
                  <>
                    <dt className="text-muted">Footage</dt>
                    <dd>{v.plan.footage_s != null && v.plan.footage_s < v.plan.video_s ? `${formatTime(v.plan.footage_s * 1000)}, looped` : 'whole length'}</dd>
                  </>
                ) : (
                  <>
                    <dt className="text-muted">Shots / chunks</dt>
                    <dd>
                      {v.plan.shots} / {v.plan.chunks}
                    </dd>
                  </>
                )}
                <dt className="text-muted">Estimated time</dt>
                <dd>{v.plan.chunks ? `about ${duration(v.plan.estimated_s)}` : '–'}</dd>
              </dl>
              {!background && v.plan.missing_portraits.length > 0 && (
                <div className="text-xs text-warning">
                  No portrait for {v.plan.missing_portraits.join(', ')} — the camera stays on the previous speaker during their lines.
                </div>
              )}
              <div className="text-xs text-faint">Podsmith&apos;s speech models are ejected while the video renders so ComfyUI gets the whole GPU. Finished chunks are kept, so a stopped render picks up where it left off.</div>
              {running ? (
                <div className="flex flex-col gap-2">
                  <div className="text-sm">{job.data?.message ?? 'Queued…'}</div>
                  <Progress value={job.data?.progress ?? 0} />
                  <Button size="sm" variant="ghost" icon={<Icon.Stop size={12} />} onClick={() => jobId && cancel.mutate(jobId)}>
                    Stop (keeps finished chunks)
                  </Button>
                </div>
              ) : (
                <Button variant="primary" size="lg" icon={<Icon.Film size={15} />} loading={start.isPending} disabled={!canRender} onClick={() => start.mutate()}>
                  Render video
                </Button>
              )}
              {job.data?.status === 'failed' && <ErrorBox title="Video render failed" message={jobError(job.data)} onRetry={() => start.mutate()} />}
            </div>
          </Section>
          {result && (
            <Section title="Done" actions={<Button size="sm" onClick={() => void window.podsmith.openPath(result.folder)}>Open folder</Button>}>
              <div className="flex flex-col gap-2">
                <video controls className="w-full rounded-md bg-black" src={fileUrl(result.outputs[0]?.url)} />
                <div className="text-xs text-faint">
                  {result.rendered} chunk{result.rendered === 1 ? '' : 's'} rendered{result.reused ? `, ${result.reused} reused` : ''}
                </div>
              </div>
            </Section>
          )}
          <Section title="Previous videos">
            <div className="flex flex-col gap-2 max-h-[300px] overflow-auto text-xs">
              {videos.length === 0 && <div className="text-faint">None yet.</div>}
              {videos.map((o) => (
                <button key={o.path} className="text-left flex flex-col hover:text-accent" onClick={() => void window.podsmith.reveal(o.path)}>
                  <span className="truncate">{o.filename}</span>
                  <span className="text-faint">{new Date(o.created_at).toLocaleString()}</span>
                </button>
              ))}
            </div>
          </Section>
        </div>
      </div>
    </div>
  )
}

function SpeakerRow({ pid, speaker, onChange, onPrompt }: { pid: string; speaker: VideoSpeaker; onChange: (v: VideoView) => void; onPrompt: (p: string) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const upload = async (file: File): Promise<void> => {
    setBusy(true)
    try {
      const fd = new FormData()
      fd.append('file', file)
      onChange(await api.upload<VideoView>(`/projects/${pid}/video/portraits/${speaker.id}`, fd))
    } catch (e) {
      toast.error('Could not use that image', errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="flex gap-3 rounded-md border border-border bg-surface-2 p-2.5">
      <button
        className="relative w-24 h-24 shrink-0 rounded-md overflow-hidden border border-dashed border-border hover:border-accent flex items-center justify-center bg-surface"
        aria-label={`${speaker.portrait_url ? 'Replace' : 'Add'} portrait for ${speaker.name}`}
        onClick={() => input.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          const f = e.dataTransfer.files[0]
          if (f) void upload(f)
        }}
      >
        {busy ? <Spinner /> : speaker.portrait_url ? <img src={fileUrl(speaker.portrait_url)} alt={speaker.name} className="w-full h-full object-cover" /> : <span className="text-xs text-muted flex flex-col items-center gap-1"><Icon.Upload size={16} />Portrait</span>}
      </button>
      <input
        ref={input}
        type="file"
        accept=".png,.jpg,.jpeg,.webp"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0]
          if (f) void upload(f)
          e.target.value = ''
        }}
      />
      <div className="flex-1 flex flex-col gap-1.5 min-w-0">
        <div className="flex items-center gap-2">
          <span className="h-2.5 w-2.5 rounded-full" style={{ background: speaker.color }} />
          <span className="font-medium flex-1 truncate">{speaker.name}</span>
          {speaker.portrait_url && (
            <IconButton
              label={`Remove portrait for ${speaker.name}`}
              onClick={async () => {
                try {
                  onChange(await api.del<VideoView>(`/projects/${pid}/video/portraits/${speaker.id}`))
                } catch (e) {
                  toast.error('Could not remove', errorMessage(e))
                }
              }}
            >
              <Icon.Trash size={13} />
            </IconButton>
          )}
        </div>
        <Textarea
          rows={3}
          aria-label={`Video prompt for ${speaker.name}`}
          defaultValue={speaker.prompt}
          placeholder={speaker.default_prompt}
          onBlur={(e) => e.target.value !== speaker.prompt && onPrompt(e.target.value)}
          className="text-xs"
        />
      </div>
    </div>
  )
}

/** Checkbox that flips immediately and saves in the background (the server's answer then confirms it). */
function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  const [on, setOn] = useState(checked)
  useEffect(() => setOn(checked), [checked])
  return (
    <label className="flex items-center gap-2 text-sm">
      <input
        type="checkbox"
        checked={on}
        onChange={(e) => {
          setOn(e.target.checked)
          onChange(e.target.checked)
        }}
      />{' '}
      {label}
    </label>
  )
}

function BackgroundSections({ pid, view, onChange, save }: { pid: string; view: VideoView; onChange: (v: VideoView) => void; save: (patch: Record<string, unknown>) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const bg = view.bg
  const setBg = (patch: Partial<BgSettings>): void => save({ bg: patch })
  const upload = async (file: File): Promise<void> => {
    setBusy(true)
    try {
      const fd = new FormData()
      fd.append('file', file)
      onChange(await api.upload<VideoView>(`/projects/${pid}/video/background-image`, fd))
    } catch (e) {
      toast.error('Could not use that image', errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <Section title="Background">
        <div className="flex flex-col gap-3">
          <Field label="What should the footage show?">
            <Textarea rows={3} defaultValue={bg.prompt} placeholder={view.default_bg_prompt} onBlur={(e) => e.target.value !== bg.prompt && setBg({ prompt: e.target.value })} />
          </Field>
          <div className="text-xs text-faint">Describe a scene and camera movement; leave people out if they shouldn&apos;t look like they&apos;re talking. Words in the picture rarely come out right.</div>
          <div className="flex gap-3 items-start">
            <button
              className="relative w-32 h-20 shrink-0 rounded-md overflow-hidden border border-dashed border-border hover:border-accent flex items-center justify-center bg-surface"
              aria-label={bg.image_url ? 'Replace background start image' : 'Add background start image'}
              onClick={() => input.current?.click()}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault()
                const f = e.dataTransfer.files[0]
                if (f) void upload(f)
              }}
            >
              {busy ? <Spinner /> : bg.image_url ? <img src={fileUrl(bg.image_url)} alt="Background start" className="w-full h-full object-cover" /> : <span className="text-xs text-muted flex flex-col items-center gap-1"><Icon.Upload size={16} />Start image</span>}
            </button>
            <input
              ref={input}
              type="file"
              accept=".png,.jpg,.jpeg,.webp"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) void upload(f)
                e.target.value = ''
              }}
            />
            <div className="text-xs text-muted flex-1">
              Optional. With a start image the footage begins from your picture and moves from there; without one it&apos;s made from the prompt alone.
              {bg.image_url && (
                <button
                  className="block text-accent mt-1"
                  onClick={async () => {
                    try {
                      onChange(await api.del<VideoView>(`/projects/${pid}/video/background-image`))
                    } catch (e) {
                      toast.error('Could not remove', errorMessage(e))
                    }
                  }}
                >
                  Remove image
                </button>
              )}
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Footage" hint="A loop is quick to make; the whole episode never repeats but takes as long as talking heads.">
              <Select
                value={String(bg.loop_s)}
                onChange={(x) => setBg({ loop_s: Number(x) })}
                options={[...[10, 20, 30, 60].map((n) => ({ value: String(n), label: `Loop a ${n} s clip` })), { value: '0', label: 'Generate for the whole episode' }]}
              />
            </Field>
            <Field label="Video size">
              <Select value={view.settings.size} onChange={(size) => save({ size })} options={view.sizes} />
            </Field>
          </div>
        </div>
      </Section>
      <Section title="Overlays">
        <div className="flex flex-col gap-2">
          <div className="flex gap-5 flex-wrap">
            <Toggle label="Subtitles" checked={bg.subtitles} onChange={(x) => setBg({ subtitles: x })} />
            <Toggle label="Speaker names" checked={bg.speakers} onChange={(x) => setBg({ speakers: x })} />
            <Toggle label="Waveform" checked={bg.waveform} onChange={(x) => setBg({ waveform: x })} />
            <Toggle label="Episode title" checked={bg.title} onChange={(x) => setBg({ title: x })} />
          </div>
          <div className="text-xs text-faint">Subtitles highlight each word as it&apos;s spoken. Changing overlays doesn&apos;t regenerate the footage.</div>
        </div>
      </Section>
    </>
  )
}
