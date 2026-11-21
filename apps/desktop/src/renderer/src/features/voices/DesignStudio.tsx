import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { useEngines, useJob, jobError } from '../../api/queries'
import { useShowMock } from '../../api/useShowMock'
import type { DesignCandidate, Voice } from '../../api/types'
import { Icon } from '../../components/icons'
import { Button, Chip, Dialog, ErrorBox, Field, Input, Progress, Select, Textarea } from '../../components/ui'
import { Waveform } from '../../components/Waveform'
import { toast, useUi } from '../../stores/ui'
import { ACCENTS } from './VoiceLibrary'

const ATTRS: Record<string, string[]> = {
  Gender: ['man', 'woman', 'gender-neutral person'],
  Age: ['in their twenties', 'in their thirties', 'in their forties', 'in their fifties', 'in their sixties', 'elderly'],
  Accent: ['Australian', 'British', 'American', 'Irish', 'Scottish', 'New Zealand', 'South African'],
  Energy: ['calm', 'warm', 'upbeat', 'energetic', 'authoritative', 'laid-back'],
  Texture: ['clear', 'deep', 'gravelly', 'breathy', 'bright', 'smooth', 'husky'],
  Pace: ['slow, deliberate pace', 'natural conversational pace', 'quick pace']
}

function compose(sel: Record<string, string>, extra: string): string {
  const who = [sel.Accent, sel.Gender ?? 'person', sel.Age].filter(Boolean).join(' ')
  const traits = [sel.Energy, sel.Texture].filter(Boolean).join(', ')
  let s = `A ${who}`
  if (traits) s += `, ${traits} voice`
  if (sel.Pace) s += `, ${sel.Pace}`
  if (sel.Accent) s += `, speaking with a natural ${sel.Accent} English accent`
  s += '.'
  if (extra.trim()) s += ' ' + extra.trim()
  return s
}

export default function DesignStudio() {
  const navigate = useUi((s) => s.navigate)
  const qc = useQueryClient()
  const engines = useEngines()
  const designEngines = (engines.data ?? []).filter((e) => e.capabilities?.design && e.kind !== 'mock')
  const mockEngine = (engines.data ?? []).find((e) => e.kind === 'mock')
  const showMock = useShowMock()
  const options = showMock && mockEngine ? [...designEngines, mockEngine] : designEngines
  const [sel, setSel] = useState<Record<string, string>>({ Accent: 'Australian' })
  const [extra, setExtra] = useState('')
  const [custom, setCustom] = useState<string | null>(null)
  const [engine, setEngine] = useState('')
  const [n, setN] = useState(3)
  const [jobId, setJobId] = useState<string | null>(null)
  const [saveIdx, setSaveIdx] = useState<number | null>(null)
  const [meta, setMeta] = useState({ name: '', accent: 'en-AU', tags: '' })
  const [saving, setSaving] = useState(false)
  const job = useJob(jobId)
  const description = custom ?? compose(sel, extra)
  const engineId = engine || options.find((e) => e.status === 'available' || e.status === 'running')?.id || options[0]?.id || ''
  const running = job.data && (job.data.status === 'queued' || job.data.status === 'running')
  const candidates = (job.data?.status === 'done' ? (job.data.result?.candidates as DesignCandidate[]) : []) ?? []

  const generate = async (): Promise<void> => {
    try {
      const r = await api.post<{ job_id: string }>('/voices/design', { description, engine: engineId, n })
      setJobId(r.job_id)
    } catch (e) {
      toast.error('Could not start design', errorMessage(e))
    }
  }

  const save = async (): Promise<void> => {
    if (saveIdx == null || !jobId) return
    setSaving(true)
    try {
      const r = await api.post<{ voice: Voice }>(`/voices/design/${jobId}/save`, {
        candidate_index: saveIdx,
        name: meta.name,
        accent: meta.accent,
        tags: meta.tags.split(',').map((t) => t.trim()).filter(Boolean)
      })
      void qc.invalidateQueries({ queryKey: ['voices'] })
      toast.success(`Saved “${r.voice.name}”`)
      navigate({ name: 'voices' })
    } catch (e) {
      toast.error('Could not save voice', errorMessage(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="flex-1 min-h-0 overflow-auto">
      <div className="max-w-4xl mx-auto px-6 py-6 flex flex-col gap-5">
        <div className="flex items-center gap-3">
          <Button variant="ghost" size="sm" onClick={() => navigate({ name: 'voices' })}>
            ← Voices
          </Button>
          <h1 className="text-lg font-semibold">Design a voice</h1>
        </div>
        <div className="rounded-lg border border-border bg-surface p-4 flex flex-col gap-4">
          {Object.entries(ATTRS).map(([group, vals]) => (
            <div key={group} className="flex items-center gap-2 flex-wrap">
              <span className="text-xs text-muted w-16">{group}</span>
              {vals.map((v) => (
                <Chip
                  key={v}
                  active={sel[group] === v}
                  onClick={() => {
                    setCustom(null)
                    setSel((s) => {
                      const next = { ...s }
                      if (next[group] === v) delete next[group]
                      else next[group] = v
                      return next
                    })
                  }}
                >
                  {v}
                </Chip>
              ))}
            </div>
          ))}
          <Field label="Extra details (optional)">
            <Input value={extra} onChange={(e) => { setCustom(null); setExtra(e.target.value) }} placeholder="e.g. sounds like a friendly radio host from Brisbane, slight smile in the voice" />
          </Field>
          <Field label="Description sent to the engine" hint="Be concrete: accent, age, energy and texture work best. You can edit this directly.">
            <Textarea rows={3} value={description} onChange={(e) => setCustom(e.target.value)} />
          </Field>
          <div className="flex items-end gap-3">
            <Field label="Engine" className="w-64">
              <Select
                value={engineId}
                onChange={setEngine}
                options={options.map((e) => ({ value: e.id, label: e.name + (e.status === 'not_installed' ? ' (not installed)' : ''), disabled: !(e.status === 'available' || e.status === 'running') }))}
              />
            </Field>
            <Field label="Candidates" className="w-28">
              <Select value={String(n)} onChange={(v) => setN(Number(v))} options={[1, 2, 3, 4, 5, 6].map((x) => ({ value: String(x), label: String(x) }))} />
            </Field>
            <div className="flex-1" />
            <Button variant="primary" icon={<Icon.Sparkle size={14} />} loading={Boolean(running)} disabled={!engineId || description.length < 8} onClick={() => void generate()}>
              {candidates.length ? 'Generate again' : 'Generate voices'}
            </Button>
          </div>
          {options.length === 0 && engines.data && (
            <div className="text-sm text-warning">Install Qwen3-TTS or VoxCPM2 (Settings → Engines) to design voices.</div>
          )}
        </div>

        {running && (
          <div className="rounded-lg border border-border bg-surface p-4 flex flex-col gap-2">
            <div className="text-sm">{job.data?.message ?? 'Queued…'}</div>
            <Progress value={job.data?.progress ?? 0} />
          </div>
        )}
        {job.data?.status === 'failed' && <ErrorBox title="Voice design failed" message={jobError(job.data)} onRetry={() => void generate()} />}
        {candidates.length > 0 && (
          <div className="grid grid-cols-1 gap-3">
            {candidates.map((c) => (
              <div key={`${jobId}-${c.index}`} className="rounded-lg border border-border bg-surface p-3 flex items-center gap-3">
                <div className="w-24 text-sm font-medium">Candidate {c.index + 1}</div>
                <Waveform url={fileUrl(c.url)} height={44} className="flex-1" label={`candidate ${c.index + 1}`} />
                <Button
                  variant="primary"
                  size="sm"
                  icon={<Icon.Check size={13} />}
                  onClick={() => {
                    setSaveIdx(c.index)
                    const acc = ACCENTS.find((a) => sel.Accent && a.label === sel.Accent)
                    setMeta((m) => ({ ...m, accent: acc?.value ?? m.accent }))
                  }}
                >
                  Save this voice
                </Button>
              </div>
            ))}
            <p className="text-xs text-faint">The candidate you save becomes the voice’s fixed reference clip, so every line keeps the same timbre.</p>
          </div>
        )}
      </div>
      <Dialog
        open={saveIdx != null}
        onClose={() => setSaveIdx(null)}
        title="Save designed voice"
        footer={
          <>
            <Button onClick={() => setSaveIdx(null)}>Cancel</Button>
            <Button variant="primary" loading={saving} disabled={!meta.name.trim()} onClick={() => void save()}>
              Save
            </Button>
          </>
        }
      >
        <div className="flex flex-col gap-3">
          <Field label="Name">
            <Input autoFocus value={meta.name} onChange={(e) => setMeta({ ...meta, name: e.target.value })} placeholder="e.g. Aussie host — Mia" />
          </Field>
          <Field label="Accent">
            <Select value={meta.accent} onChange={(v) => setMeta({ ...meta, accent: v })} options={ACCENTS} />
          </Field>
          <Field label="Tags">
            <Input value={meta.tags} onChange={(e) => setMeta({ ...meta, tags: e.target.value })} placeholder="host, warm" />
          </Field>
        </div>
      </Dialog>
    </div>
  )
}
