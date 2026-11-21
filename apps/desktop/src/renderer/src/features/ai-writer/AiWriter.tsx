import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage } from '../../api/client'
import { useLines, useSpeakers, useVoices } from '../../api/hooks'
import { useJob, useSettings, jobError } from '../../api/queries'
import type { AiRun, LlmProvider, Outline, OutlineSegment, Source } from '../../api/types'
import { onEvent } from '../../api/ws'
import { Icon } from '../../components/icons'
import { Badge, Button, Chip, ErrorBox, Field, IconButton, Input, Progress, Section, Select, Slider, Spinner, Textarea } from '../../components/ui'
import { toast, useUi } from '../../stores/ui'
import { PROVIDERS, defaultModel, useLocalModels } from '../settings/llmProviders'

interface PresetInfo {
  label: string
  speakers: number
  structure: string
}

export default function AiWriter({ pid, onDone }: { pid: string; onDone: () => void }) {
  const qc = useQueryClient()
  const settings = useSettings()
  const speakers = useSpeakers(pid)
  const voices = useVoices()
  const lines = useLines(pid)
  const navigate = useUi((s) => s.navigate)
  const presets = useQuery({ queryKey: ['ai', 'presets'], queryFn: () => api.get<{ presets: Record<string, PresetInfo>; claude_models: string[] }>('/ai/presets') })
  const sources = useQuery({ queryKey: ['ai', 'sources', pid], queryFn: () => api.get<Source[]>(`/projects/${pid}/ai/sources`), refetchInterval: (q) => (q.state.data?.some((s) => s.status === 'pending') ? 1000 : false) })
  const run = useQuery({ queryKey: ['ai', 'run', pid], queryFn: () => api.get<AiRun | null>(`/projects/${pid}/ai/run`) })
  const [topic, setTopic] = useState('')
  const [url, setUrl] = useState('')
  const [brief, setBrief] = useState({ preset: 'cohost', minutes: 10, tone: '', audience: '', australian: true, extra: '' })
  const [provider, setProvider] = useState<LlmProvider>('claude')
  const [model, setModel] = useState('')
  const localModels = useLocalModels(provider)
  const [outline, setOutline] = useState<Outline | null>(null)
  const [outlineJob, setOutlineJob] = useState<string | null>(null)
  const [scriptJob, setScriptJob] = useState<string | null>(null)
  const [regenSeg, setRegenSeg] = useState<{ id: string; instruction: string } | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const oj = useJob(outlineJob)
  const sj = useJob(scriptJob)

  useEffect(() => {
    if (settings.data?.llm) {
      setProvider(settings.data.llm.provider)
      setModel(defaultModel(settings.data.llm, settings.data.llm.provider))
    }
  }, [settings.data])
  useEffect(() => {
    const accents = (speakers.data ?? []).map((s) => voices.data?.find((v) => v.id === s.voice_id)?.accent)
    if (accents.length) setBrief((b) => ({ ...b, australian: accents.some((a) => a === 'en-AU') }))
  }, [speakers.data, voices.data])
  useEffect(() => {
    if (run.data?.outline) setOutline(run.data.outline)
    if (run.data?.params) {
      const p = run.data.params as Partial<typeof brief>
      setBrief((b) => ({ ...b, ...Object.fromEntries(Object.entries(p).filter(([k]) => k in b)) }))
    }
  }, [run.data])
  useEffect(() => {
    if (oj.data?.status === 'done') void qc.invalidateQueries({ queryKey: ['ai', 'run', pid] })
    if (oj.data?.status === 'failed') toast.error('Outline failed', jobError(oj.data))
  }, [oj.data?.status, qc, pid, oj.data])
  useEffect(() => {
    if (sj.data?.status === 'done') {
      void qc.invalidateQueries({ queryKey: ['project', pid] })
      toast.success('Script written', 'Review it in the Script tab, then render.')
    }
  }, [sj.data?.status, qc, pid])
  useEffect(
    () =>
      onEvent((e) => {
        if (e.project_id !== pid) return
        if (e.type === 'ai.sources') void qc.invalidateQueries({ queryKey: ['ai', 'sources', pid] })
        if (e.type === 'ai.segment') void qc.invalidateQueries({ queryKey: ['project', pid, 'lines'] })
      }),
    [pid, qc]
  )

  const addSource = useMutation({
    mutationFn: (fd: FormData) => api.upload<Source>(`/projects/${pid}/ai/sources`, fd),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['ai', 'sources', pid] }),
    onError: (e) => toast.error('Could not add source', errorMessage(e))
  })
  const patchSource = useMutation({
    mutationFn: ({ id, text }: { id: string; text: string }) => api.patch(`/projects/${pid}/ai/sources/${id}`, { text }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['ai', 'sources', pid] })
  })
  const delSource = useMutation({
    mutationFn: (id: string) => api.del(`/projects/${pid}/ai/sources/${id}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['ai', 'sources', pid] })
  })
  const genOutline = useMutation({
    mutationFn: () => api.post<{ run_id: string; job_id: string }>(`/projects/${pid}/ai/outline`, { ...brief, provider, model, topic: topic || undefined }),
    onSuccess: (r) => setOutlineJob(r.job_id),
    onError: (e) => toast.error('Cannot generate outline', errorMessage(e))
  })
  const saveOutline = useMutation({
    mutationFn: (o: Outline) => api.put(`/projects/${pid}/ai/outline`, { run_id: run.data?.id, outline: o })
  })
  const writeScript = useMutation({
    mutationFn: async (body: { segment_ids?: string[]; instruction?: string }) => {
      if (outline) await saveOutline.mutateAsync(outline)
      return api.post<{ job_id: string }>(`/projects/${pid}/ai/script`, { run_id: run.data?.id, ...body })
    },
    onSuccess: (r) => setScriptJob(r.job_id),
    onError: (e) => toast.error('Cannot write script', errorMessage(e))
  })

  const updateSeg = (i: number, patch: Partial<OutlineSegment>): void => {
    if (!outline) return
    const segments = outline.segments.map((s, j) => (j === i ? { ...s, ...patch } : s))
    setOutline({ ...outline, segments })
  }
  const moveSeg = (i: number, dir: -1 | 1): void => {
    if (!outline) return
    const j = i + dir
    if (j < 0 || j >= outline.segments.length) return
    const segments = [...outline.segments]
    ;[segments[i], segments[j]] = [segments[j], segments[i]]
    setOutline({ ...outline, segments })
  }
  const totalMinutes = useMemo(() => outline?.segments.reduce((a, s) => a + Number(s.target_minutes || 0), 0) ?? 0, [outline])
  const spk = speakers.data ?? []
  const outlineRunning = oj.data && (oj.data.status === 'queued' || oj.data.status === 'running')
  const scriptRunning = sj.data && (sj.data.status === 'queued' || sj.data.status === 'running')
  const presetList = presets.data?.presets ?? {}
  const hasLines = (lines.data ?? []).length > 0

  return (
    <div className="flex-1 overflow-auto">
      <div className="max-w-6xl mx-auto p-6 grid grid-cols-[360px_1fr] gap-5">
        <div className="flex flex-col gap-4">
          <Section title="Sources">
            <div className="flex flex-col gap-3">
              <Field label="Topic or brief">
                <Textarea rows={3} value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="e.g. Why Australians love flat whites — history, the café scene, and a few hot takes" />
              </Field>
              <div className="flex gap-2">
                <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://article…" className="flex-1" aria-label="Article URL" />
                <Button
                  size="sm"
                  icon={<Icon.Link size={12} />}
                  disabled={!url.trim()}
                  onClick={() => {
                    const fd = new FormData()
                    fd.append('kind', 'url')
                    fd.append('uri', url.trim())
                    addSource.mutate(fd)
                    setUrl('')
                  }}
                >
                  Add
                </Button>
              </div>
              <Button size="sm" icon={<Icon.File size={12} />} onClick={() => fileRef.current?.click()}>
                Add PDF / DOCX / TXT / MD
              </Button>
              <input
                ref={fileRef}
                type="file"
                multiple
                accept=".pdf,.docx,.txt,.md,.markdown"
                className="hidden"
                onChange={(e) => {
                  for (const f of Array.from(e.target.files ?? [])) {
                    const fd = new FormData()
                    fd.append('kind', 'file')
                    fd.append('file', f)
                    addSource.mutate(fd)
                  }
                  e.target.value = ''
                }}
              />
              {sources.data?.map((s) => (
                <SourceCard key={s.id} source={s} onDelete={() => delSource.mutate(s.id)} onSaveText={(text) => patchSource.mutate({ id: s.id, text })} />
              ))}
            </div>
          </Section>
          <Section title="Cast">
            {spk.length === 0 ? (
              <div className="text-sm text-warning">Add speakers in the Script tab first.</div>
            ) : (
              <div className="flex flex-col gap-1.5 text-sm">
                {spk.map((s) => (
                  <div key={s.id} className="flex items-center gap-2">
                    <span className="h-2.5 w-2.5 rounded-full" style={{ background: s.color }} />
                    <span className="font-medium">{s.name}</span>
                    <span className="text-xs text-faint truncate">{s.persona || 'no persona — set one in the cast panel'}</span>
                  </div>
                ))}
              </div>
            )}
          </Section>
        </div>

        <div className="flex flex-col gap-4">
          <Section title="Brief">
            <div className="flex flex-col gap-3">
              <div className="flex flex-wrap gap-2">
                {Object.entries(presetList).map(([k, p]) => (
                  <Chip key={k} active={brief.preset === k} onClick={() => setBrief({ ...brief, preset: k, minutes: k === 'social' ? 1 : brief.minutes })} title={p.structure}>
                    {p.label}
                  </Chip>
                ))}
              </div>
              <div className="text-xs text-muted">{presetList[brief.preset]?.structure}</div>
              <Slider
                label="Length"
                min={0.5}
                max={120}
                step={0.5}
                value={brief.minutes}
                onChange={(v) => setBrief({ ...brief, minutes: v })}
                format={(v) => (v < 1 ? `${Math.round(v * 60)} s` : `${v} min`)}
              />
              <div className="grid grid-cols-2 gap-3">
                <Field label="Tone">
                  <Input value={brief.tone} onChange={(e) => setBrief({ ...brief, tone: e.target.value })} placeholder="warm, witty, curious" />
                </Field>
                <Field label="Audience">
                  <Input value={brief.audience} onChange={(e) => setBrief({ ...brief, audience: e.target.value })} placeholder="general listeners" />
                </Field>
              </div>
              <Field label="Extra instructions">
                <Input value={brief.extra} onChange={(e) => setBrief({ ...brief, extra: e.target.value })} placeholder="e.g. mention our sponsor once, end with a question for listeners" />
              </Field>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={brief.australian} onChange={(e) => setBrief({ ...brief, australian: e.target.checked })} /> Australian spelling &amp; idiom
              </label>
              <div className="flex items-end gap-2">
                <Field label="Writer" className="w-40">
                  <Select
                    value={provider}
                    onChange={(v) => {
                      setProvider(v as LlmProvider)
                      setModel(defaultModel(settings.data?.llm, v as LlmProvider))
                    }}
                    options={PROVIDERS.map((p) => ({ value: p.value, label: p.short }))}
                  />
                </Field>
                {provider === 'claude' ? (
                  <Field label="Model" className="flex-1">
                    <Select value={model || 'claude-opus-5-5'} onChange={setModel} options={(presets.data?.claude_models ?? ['claude-opus-5-5']).map((m) => ({ value: m, label: m }))} />
                  </Field>
                ) : (
                  <Field label="Model" className="flex-1">
                    <Select
                      value={model}
                      onChange={setModel}
                      ariaLabel="Local model"
                      options={[
                        { value: '', label: localModels.isError ? 'Server not reachable — see Settings' : localModels.isLoading ? 'Loading…' : '— choose —' },
                        ...(model && !localModels.data?.some((m) => m.name === model) ? [{ value: model, label: model }] : []),
                        ...(localModels.data ?? []).map((m) => ({ value: m.name, label: m.label }))
                      ]}
                    />
                  </Field>
                )}
                <Button variant="primary" icon={<Icon.Sparkle size={14} />} loading={Boolean(outlineRunning) || genOutline.isPending} disabled={spk.length === 0} onClick={() => genOutline.mutate()}>
                  {outline ? 'New outline' : 'Generate outline'}
                </Button>
              </div>
              <button className="text-xs text-accent self-start" onClick={() => navigate({ name: 'settings', tab: 'llm' })}>
                API key &amp; model settings →
              </button>
              {outlineRunning && (
                <div className="flex flex-col gap-1">
                  <div className="text-xs text-muted">{oj.data?.message ?? 'Queued…'}</div>
                  <Progress value={oj.data?.progress ?? 0} />
                </div>
              )}
              {oj.data?.status === 'failed' && <ErrorBox title="Outline failed" message={jobError(oj.data)} onRetry={() => genOutline.mutate()} />}
            </div>
          </Section>

          {outline && (
            <Section
              title={`Outline · ${totalMinutes.toFixed(1)} min`}
              actions={
                <Button variant="primary" size="sm" icon={<Icon.Wand size={13} />} loading={Boolean(scriptRunning) || writeScript.isPending} onClick={() => writeScript.mutate({})}>
                  {hasLines ? 'Write script (replaces AI lines)' : 'Write script'}
                </Button>
              }
            >
              <div className="flex flex-col gap-3">
                <Input value={outline.title} onChange={(e) => setOutline({ ...outline, title: e.target.value })} className="font-semibold" aria-label="Episode title" />
                <Textarea rows={2} value={outline.summary} onChange={(e) => setOutline({ ...outline, summary: e.target.value })} aria-label="Episode summary" />
                {scriptRunning && (
                  <div className="flex flex-col gap-1">
                    <div className="text-xs text-muted">{sj.data?.message ?? 'Queued…'}</div>
                    <Progress value={sj.data?.progress ?? 0} />
                  </div>
                )}
                {sj.data?.status === 'failed' && <ErrorBox title="Script writing failed" message={jobError(sj.data)} onRetry={() => writeScript.mutate({})} />}
                {sj.data?.status === 'done' && (
                  <div className="flex items-center gap-2 rounded-md bg-success/10 p-2 text-sm">
                    <Icon.Check className="text-success" /> Script inserted.
                    <Button size="sm" onClick={onDone}>
                      Open script
                    </Button>
                  </div>
                )}
                {outline.segments.map((s, i) => (
                  <div key={`${s.id}-${i}`} className="rounded-md border border-border bg-surface-2 p-3 flex flex-col gap-2">
                    <div className="flex items-center gap-2">
                      <Badge>{i + 1}</Badge>
                      <Input value={s.title} onChange={(e) => updateSeg(i, { title: e.target.value })} className="flex-1 h-7" aria-label="Segment title" />
                      <Input value={String(s.target_minutes)} onChange={(e) => updateSeg(i, { target_minutes: Number(e.target.value.replace(/[^\d.]/g, '')) || 0 })} className="w-16 h-7 text-right" aria-label="Minutes" />
                      <span className="text-xs text-muted">min</span>
                      <IconButton label="Move up" onClick={() => moveSeg(i, -1)}>
                        <Icon.ChevronDown size={13} className="rotate-180" />
                      </IconButton>
                      <IconButton label="Move down" onClick={() => moveSeg(i, 1)}>
                        <Icon.ChevronDown size={13} />
                      </IconButton>
                      <IconButton label="Delete segment" onClick={() => setOutline({ ...outline, segments: outline.segments.filter((_, j) => j !== i) })}>
                        <Icon.Trash size={13} />
                      </IconButton>
                    </div>
                    <Input value={s.goal} onChange={(e) => updateSeg(i, { goal: e.target.value })} className="h-7 text-xs" aria-label="Segment goal" />
                    <Textarea rows={Math.min(5, s.key_points.length + 1)} value={s.key_points.join('\n')} onChange={(e) => updateSeg(i, { key_points: e.target.value.split('\n') })} className="text-xs" aria-label="Key points (one per line)" />
                    {regenSeg?.id === s.id ? (
                      <div className="flex gap-2">
                        <Input autoFocus value={regenSeg.instruction} onChange={(e) => setRegenSeg({ id: s.id, instruction: e.target.value })} placeholder="e.g. make this punchier, add a joke" className="flex-1 h-7 text-xs" />
                        <Button size="sm" onClick={() => { writeScript.mutate({ segment_ids: [s.id], instruction: regenSeg.instruction }); setRegenSeg(null) }}>
                          Rewrite
                        </Button>
                      </div>
                    ) : (
                      <button className="text-xs text-accent self-start" onClick={() => setRegenSeg({ id: s.id, instruction: '' })}>
                        Regenerate this segment…
                      </button>
                    )}
                  </div>
                ))}
                <Button
                  size="sm"
                  variant="ghost"
                  icon={<Icon.Plus size={13} />}
                  onClick={() => setOutline({ ...outline, segments: [...outline.segments, { id: `seg${outline.segments.length + 1}`, title: 'New segment', goal: '', key_points: [], target_minutes: 2, speakers: spk.map((x) => x.name) }] })}
                >
                  Add segment
                </Button>
                {run.data?.usage && (
                  <div className="text-[11px] text-faint mono">
                    tokens in {String((run.data.usage as Record<string, number>).input_tokens ?? 0)} · cached {String((run.data.usage as Record<string, number>).cache_read_input_tokens ?? 0)} · out {String((run.data.usage as Record<string, number>).output_tokens ?? 0)}
                  </div>
                )}
              </div>
            </Section>
          )}
          {!outline && !outlineRunning && run.isFetched && <div className="text-sm text-muted">Add sources and a brief, then generate an outline. You can edit, reorder or delete segments before the script is written.</div>}
          {run.isLoading && <Spinner />}
        </div>
      </div>
    </div>
  )
}

function SourceCard({ source, onDelete, onSaveText }: { source: Source; onDelete: () => void; onSaveText: (t: string) => void }) {
  const [open, setOpen] = useState(false)
  const [text, setText] = useState(source.text)
  useEffect(() => setText(source.text), [source.text])
  return (
    <div className="rounded-md border border-border bg-surface-2 p-2.5 flex flex-col gap-1.5">
      <div className="flex items-center gap-2">
        <Badge tone={source.status === 'ok' ? 'success' : source.status === 'error' ? 'danger' : 'warning'}>{source.kind}</Badge>
        <span className="flex-1 truncate text-sm" title={source.uri ?? source.title}>
          {source.title}
        </span>
        {source.status === 'pending' && <Spinner size={12} />}
        <IconButton label={open ? 'Collapse' : 'Edit text'} onClick={() => setOpen(!open)}>
          <Icon.Edit size={12} />
        </IconButton>
        <IconButton label="Remove source" onClick={onDelete}>
          <Icon.X size={12} />
        </IconButton>
      </div>
      {source.status === 'error' && <div className="text-xs text-danger">{source.error} — paste the text instead.</div>}
      {source.status === 'ok' && <div className="text-[11px] text-faint">~{source.token_estimate.toLocaleString()} tokens</div>}
      {open && (
        <>
          <Textarea rows={8} value={text} onChange={(e) => setText(e.target.value)} className="text-xs" />
          <Button size="sm" onClick={() => { onSaveText(text); setOpen(false) }}>
            Save text
          </Button>
        </>
      )}
    </div>
  )
}
