import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { useEngines, useJob, useSettings, jobError } from '../../api/queries'
import { useShowMock } from '../../api/useShowMock'
import type { DesignCandidate, Voice } from '../../api/types'
import { Icon } from '../../components/icons'
import { Button, Chip, Dialog, ErrorBox, Field, Input, Progress, Select, Textarea } from '../../components/ui'
import { Waveform } from '../../components/Waveform'
import { toast, useUi } from '../../stores/ui'
import { ACCENTS } from './VoiceLibrary'
import { EXAMPLES, QUICK_ADD, hasPhrase, namesSomeone, togglePhrase } from './designPrompt'

type Variation = 'similar' | 'balanced' | 'wild'
const VARIATIONS: { value: Variation; label: string }[] = [
  { value: 'similar', label: 'Similar (close to the description)' },
  { value: 'balanced', label: 'Balanced' },
  { value: 'wild', label: 'Wild (more unusual, less predictable)' }
]

export default function DesignStudio() {
  const navigate = useUi((s) => s.navigate)
  const qc = useQueryClient()
  const engines = useEngines()
  const settings = useSettings()
  const designEngines = (engines.data ?? []).filter((e) => e.capabilities?.design && e.kind !== 'mock')
  const mockEngine = (engines.data ?? []).find((e) => e.kind === 'mock')
  const showMock = useShowMock()
  const options = showMock && mockEngine ? [...designEngines, mockEngine] : designEngines
  const [prompt, setPrompt] = useState('')
  const [line, setLine] = useState('')
  const [variation, setVariation] = useState<Variation>('balanced')
  const [showHelpers, setShowHelpers] = useState(false)
  const [engine, setEngine] = useState('')
  const [n, setN] = useState(3)
  const [jobId, setJobId] = useState<string | null>(null)
  const [saveIdx, setSaveIdx] = useState<number | null>(null)
  const [meta, setMeta] = useState({ name: '', accent: 'en-AU', tags: '' })
  const [saving, setSaving] = useState(false)
  const job = useJob(jobId)
  const engineId = engine || options.find((e) => e.status === 'available' || e.status === 'running')?.id || options[0]?.id || ''
  const running = job.data && (job.data.status === 'queued' || job.data.status === 'running')
  const candidates = (job.data?.status === 'done' ? (job.data.result?.candidates as DesignCandidate[]) : []) ?? []
  const defaultLine = (settings.data?.audition_text as string | undefined) ?? ''

  const generate = async (): Promise<void> => {
    try {
      const r = await api.post<{ job_id: string }>('/voices/design', {
        description: prompt.trim(),
        engine: engineId,
        n,
        variation,
        text: line.trim() || undefined
      })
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
          <Field
            label="Describe the voice"
            hint="Describe how it sounds: age, pitch, texture, mood, pace and accent. Engines respond to qualities, not names."
          >
            <Textarea
              rows={4}
              autoFocus
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="e.g. An enormous ancient man with a very deep, slow, booming voice, gravelly and resonant, speaking with weary authority."
              aria-label="Voice description"
            />
          </Field>
          {namesSomeone(prompt) && (
            <div className="text-xs text-warning -mt-2">
              Voice engines don't know specific people or characters, and Podsmith doesn't imitate real people. Describe the
              qualities you're after instead, e.g. “elderly man, warm baritone, slow and reverent”.
            </div>
          )}
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-xs text-muted">Examples:</span>
            {EXAMPLES.map((ex) => (
              <Chip
                key={ex.label}
                onClick={() => {
                  setPrompt(ex.prompt)
                  setLine(ex.line)
                }}
              >
                {ex.label}
              </Chip>
            ))}
            <div className="flex-1" />
            <Button size="sm" variant="ghost" onClick={() => setShowHelpers((v) => !v)}>
              {showHelpers ? 'Hide quick add' : 'Quick add…'}
            </Button>
          </div>
          {showHelpers && (
            <div className="flex flex-col gap-2 rounded-md border border-border/60 p-3">
              <div className="text-xs text-faint">Click to add a phrase to your description; click again to take it out.</div>
              {Object.entries(QUICK_ADD).map(([group, phrases]) => (
                <div key={group} className="flex items-center gap-2 flex-wrap">
                  <span className="text-xs text-muted w-16">{group}</span>
                  {phrases.map((p) => (
                    <Chip key={p} active={hasPhrase(prompt, p)} onClick={() => setPrompt(togglePhrase(prompt, p))}>
                      {p}
                    </Chip>
                  ))}
                </div>
              ))}
            </div>
          )}
          <Field label="Sample line" hint="What the candidates say. Write something in character: delivery follows the words.">
            <Input value={line} onChange={(e) => setLine(e.target.value)} placeholder={defaultLine || 'Leave empty for the default audition line'} aria-label="Sample line" />
          </Field>
          <div className="flex items-end gap-3 flex-wrap">
            <Field label="Engine" className="w-56">
              <Select
                value={engineId}
                onChange={setEngine}
                options={options.map((e) => ({ value: e.id, label: e.name + (e.status === 'not_installed' ? ' (not installed)' : ''), disabled: !(e.status === 'available' || e.status === 'running') }))}
              />
            </Field>
            <Field label="Variation" className="w-64" hint="How different the candidates may be">
              <Select value={variation} onChange={(v) => setVariation(v as Variation)} options={VARIATIONS} />
            </Field>
            <Field label="Candidates" className="w-24">
              <Select value={String(n)} onChange={(v) => setN(Number(v))} options={[1, 2, 3, 4, 5, 6].map((x) => ({ value: String(x), label: String(x) }))} />
            </Field>
            <div className="flex-1" />
            <Button variant="primary" icon={<Icon.Sparkle size={14} />} loading={Boolean(running)} disabled={!engineId || prompt.trim().length < 8} onClick={() => void generate()}>
              {candidates.length ? 'Generate again' : 'Generate voices'}
            </Button>
          </div>
          <p className="text-xs text-faint">
            Each engine designs realistic human voices: big character changes come from age, pitch, texture, mood and pace, plus a sample line in character.
            Try both engines on the same description; they interpret it differently.
          </p>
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
                    const acc = ACCENTS.find((a) => hasPhrase(prompt, a.label))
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
            <Input autoFocus value={meta.name} onChange={(e) => setMeta({ ...meta, name: e.target.value })} placeholder="e.g. Ancient giant — Brannoch" />
          </Field>
          <Field label="Accent">
            <Select value={meta.accent} onChange={(v) => setMeta({ ...meta, accent: v })} options={ACCENTS} />
          </Field>
          <Field label="Tags">
            <Input value={meta.tags} onChange={(e) => setMeta({ ...meta, tags: e.target.value })} placeholder="fantasy, villain" />
          </Field>
        </div>
      </Dialog>
    </div>
  )
}
