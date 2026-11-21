import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { useProject, useTimeline } from '../../api/hooks'
import { useJob, useSettings, jobError } from '../../api/queries'
import type { ExportPreset } from '../../api/types'
import { Icon } from '../../components/icons'
import { Badge, Button, Chip, ErrorBox, Field, Input, Progress, Section, Select } from '../../components/ui'
import { Waveform } from '../../components/Waveform'
import { toast } from '../../stores/ui'
import { flushScript } from '../project/useScript'
import { formatTime, rangeFrom } from './range'

interface Output {
  kind: string
  label: string
  path: string
  url: string
  filename: string
}

const FORMATS = ['mp3', 'wav', 'flac', 'm4a']
const BASE_OPTS: ExportPreset = { label: '', formats: ['mp3'], mp3_kbps: 192, chapters: true, subtitles: [], transcript: [], stems: false, mono: false, audiogram: null }

export default function ExportTab({ pid }: { pid: string }) {
  const settings = useSettings()
  const project = useProject(pid)
  const qc = useQueryClient()
  const [presetKey, setPresetKey] = useState('podcast_mp3')
  const [opts, setOpts] = useState<ExportPreset & { mastering?: string; dest_dir?: string | null; speaker_labels?: boolean; timestamps?: boolean }>(BASE_OPTS)
  const [range, setRange] = useState({ on: false, start: '0:00', end: '0:30' })
  const timeline = useTimeline(pid)
  const durationMs = timeline.data?.duration_ms ?? 0
  const ranged = range.on ? rangeFrom(range.start, range.end, durationMs) : null
  const [meta, setMeta] = useState({ show: '', artist: '', episode: '', comment: '' })
  const [jobId, setJobId] = useState<string | null>(null)
  const job = useJob(jobId)
  const exports = useQuery({ queryKey: ['exports', pid, job.data?.status], queryFn: () => api.get<{ id: string; created_at: string; outputs: Output[] }[]>(`/projects/${pid}/exports`) })

  useEffect(() => {
    const p = settings.data?.export_presets?.[presetKey]
    // a preset replaces the output choices (so e.g. the social clip's audiogram doesn't linger), keeping mastering,
    // destination and caption options
    if (p) setOpts((o) => ({ ...BASE_OPTS, mastering: o.mastering, dest_dir: o.dest_dir, speaker_labels: o.speaker_labels, timestamps: o.timestamps, ...p, audiogram: p.audiogram ?? null }))
    if (p?.audiogram) setRange((r) => ({ ...r, on: true }))
  }, [presetKey, settings.data])
  useEffect(() => {
    const s = project.data?.settings
    if (s) setMeta((m) => ({ ...m, show: (s.show_name as string) ?? m.show, artist: (s.author as string) ?? m.artist, episode: s.episode_number != null ? String(s.episode_number) : m.episode }))
  }, [project.data])

  const run = async (): Promise<void> => {
    try {
      await flushScript(pid, qc)
      await api.patch(`/projects/${pid}`, { settings: { show_name: meta.show || undefined, author: meta.artist || undefined, episode_number: meta.episode ? Number(meta.episode) : undefined } })
      const r = await api.post<{ job_id: string }>(`/projects/${pid}/export`, {
        options: {
          ...opts,
          range_ms: ranged && 'range' in ranged ? ranged.range : undefined,
          metadata: { show: meta.show, artist: meta.artist, episode: meta.episode, comment: meta.comment },
          mastering: opts.mastering || project.data?.settings.mastering
        }
      })
      setJobId(r.job_id)
      void qc.invalidateQueries({ queryKey: ['project', pid] })
    } catch (e) {
      toast.error('Export failed to start', errorMessage(e))
    }
  }

  const running = job.data && (job.data.status === 'queued' || job.data.status === 'running')
  const result = job.data?.status === 'done' ? (job.data.result as { outputs: Output[]; folder: string; report: { lufs?: number; true_peak?: number; warnings?: string[] } }) : null
  const toggle = (list: string[], v: string): string[] => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v])
  const presets = settings.data?.export_presets ?? {}
  const mastering = settings.data?.mastering_presets ?? {}

  return (
    <div className="flex-1 overflow-auto">
      <div className="max-w-5xl mx-auto p-6 grid grid-cols-[1fr_360px] gap-5">
        <div className="flex flex-col gap-4">
          <Section title="Preset">
            <div className="flex flex-wrap gap-2">
              {Object.entries(presets).map(([k, p]) => (
                <Chip key={k} active={presetKey === k} onClick={() => setPresetKey(k)}>
                  {p.label}
                </Chip>
              ))}
            </div>
          </Section>
          <Section title="Audio">
            <div className="flex flex-col gap-3">
              <div className="flex gap-4 flex-wrap">
                {FORMATS.map((f) => (
                  <label key={f} className="flex items-center gap-2">
                    <input type="checkbox" checked={opts.formats.includes(f)} onChange={() => setOpts({ ...opts, formats: toggle(opts.formats, f) })} />
                    {f.toUpperCase()}
                  </label>
                ))}
              </div>
              <div className="grid grid-cols-3 gap-3">
                <Field label="Loudness / mastering">
                  <Select
                    value={opts.mastering || project.data?.settings.mastering || 'podcast'}
                    onChange={(v) => setOpts({ ...opts, mastering: v })}
                    options={Object.entries(mastering).map(([k, m]) => ({ value: k, label: m.label }))}
                  />
                </Field>
                <Field label="MP3 bitrate">
                  <Select value={String(opts.mp3_kbps ?? 192)} onChange={(v) => setOpts({ ...opts, mp3_kbps: Number(v) })} options={[96, 128, 160, 192, 256, 320].map((b) => ({ value: String(b), label: `${b} kbps` }))} />
                </Field>
                <Field label="Channels">
                  <Select value={opts.mono ? 'mono' : 'stereo'} onChange={(v) => setOpts({ ...opts, mono: v === 'mono' })} options={[{ value: 'stereo', label: 'Stereo' }, { value: 'mono', label: 'Mono' }]} />
                </Field>
              </div>
              <div className="flex gap-4 flex-wrap">
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={opts.chapters} onChange={(e) => setOpts({ ...opts, chapters: e.target.checked })} /> Embed chapters
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={opts.stems} onChange={(e) => setOpts({ ...opts, stems: e.target.checked })} /> Stems per speaker
                </label>
              </div>
            </div>
          </Section>
          <Section title="Text & video">
            <div className="flex flex-col gap-3">
              <div className="flex gap-4 flex-wrap items-center">
                <span className="text-xs text-muted w-20">Subtitles</span>
                {['srt', 'vtt'].map((f) => (
                  <label key={f} className="flex items-center gap-2">
                    <input type="checkbox" checked={opts.subtitles.includes(f)} onChange={() => setOpts({ ...opts, subtitles: toggle(opts.subtitles, f) })} />
                    {f.toUpperCase()}
                  </label>
                ))}
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={Boolean(opts.speaker_labels)} onChange={(e) => setOpts({ ...opts, speaker_labels: e.target.checked })} /> Speaker labels
                </label>
              </div>
              <div className="flex gap-4 flex-wrap items-center">
                <span className="text-xs text-muted w-20">Transcript</span>
                {['txt', 'md', 'docx'].map((f) => (
                  <label key={f} className="flex items-center gap-2">
                    <input type="checkbox" checked={opts.transcript.includes(f)} onChange={() => setOpts({ ...opts, transcript: toggle(opts.transcript, f) })} />
                    {f.toUpperCase()}
                  </label>
                ))}
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={Boolean(opts.timestamps)} onChange={(e) => setOpts({ ...opts, timestamps: e.target.checked })} /> Timestamps
                </label>
              </div>
              <div className="flex gap-3 items-center flex-wrap">
                <span className="text-xs text-muted w-20">Audiogram</span>
                {['', '9x16', '1x1', '16x9'].map((a) => (
                  <Chip key={a || 'none'} active={(opts.audiogram?.aspect ?? '') === a} onClick={() => setOpts({ ...opts, audiogram: a ? { aspect: a } : null })}>
                    {a ? a.replace('x', ':') : 'None'}
                  </Chip>
                ))}
              </div>
              <div className="flex gap-3 items-center flex-wrap">
                <span className="text-xs text-muted w-20">Range</span>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={range.on} onChange={(e) => setRange({ ...range, on: e.target.checked })} /> Only part of the episode
                </label>
                {range.on && (
                  <>
                    <Input aria-label="Range start" value={range.start} onChange={(e) => setRange({ ...range, start: e.target.value })} className="w-20 h-8 mono text-xs" />
                    <span className="text-muted">to</span>
                    <Input aria-label="Range end" value={range.end} onChange={(e) => setRange({ ...range, end: e.target.value })} className="w-20 h-8 mono text-xs" />
                    <span className="text-xs text-faint">of {formatTime(durationMs)}</span>
                  </>
                )}
              </div>
              {ranged && 'error' in ranged && <div className="text-xs text-danger">{ranged.error}</div>}
              {range.on && <div className="text-xs text-faint">The range applies to every output: audio, subtitles and audiogram.</div>}
            </div>
          </Section>
          <Section title="Episode details (ID3 tags)">
            <div className="grid grid-cols-2 gap-3">
              <Field label="Show name">
                <Input value={meta.show} onChange={(e) => setMeta({ ...meta, show: e.target.value })} />
              </Field>
              <Field label="Author / artist">
                <Input value={meta.artist} onChange={(e) => setMeta({ ...meta, artist: e.target.value })} />
              </Field>
              <Field label="Episode number">
                <Input value={meta.episode} onChange={(e) => setMeta({ ...meta, episode: e.target.value.replace(/\D/g, '') })} />
              </Field>
              <Field label="Comment">
                <Input value={meta.comment} onChange={(e) => setMeta({ ...meta, comment: e.target.value })} />
              </Field>
            </div>
          </Section>
          <div className="flex items-center gap-3">
            <Button
              onClick={async () => {
                const dir = await window.podsmith.chooseFolder('Also copy exports to…')
                setOpts({ ...opts, dest_dir: dir })
              }}
            >
              {opts.dest_dir ? 'Change copy folder' : 'Also copy to folder…'}
            </Button>
            {opts.dest_dir && <span className="text-xs mono text-muted truncate">{opts.dest_dir}</span>}
            <div className="flex-1" />
            <Button variant="primary" size="lg" aria-label="Start export" icon={<Icon.Export size={15} />} loading={Boolean(running)} disabled={Boolean(ranged && 'error' in ranged)} onClick={() => void run()}>
              Export
            </Button>
          </div>
        </div>
        <div className="flex flex-col gap-4">
          {running && (
            <Section title="Exporting">
              <div className="flex flex-col gap-2">
                <div className="text-sm">{job.data?.message ?? 'Queued…'}</div>
                <Progress value={job.data?.progress ?? 0} />
              </div>
            </Section>
          )}
          {job.data?.status === 'failed' && <ErrorBox title="Export failed" message={jobError(job.data)} onRetry={() => void run()} />}
          {result && (
            <Section title="Done" actions={<Button size="sm" onClick={() => void window.podsmith.openPath(result.folder)}>Open folder</Button>}>
              <div className="flex flex-col gap-2">
                {result.report?.lufs != null && (
                  <div className="flex gap-2">
                    <Badge tone="success">{result.report.lufs.toFixed(1)} LUFS</Badge>
                    {result.report.true_peak != null && <Badge>{result.report.true_peak.toFixed(1)} dBTP</Badge>}
                  </div>
                )}
                {result.report?.warnings?.map((w, i) => (
                  <div key={i} className="text-xs text-warning">
                    ⚠ {w}
                  </div>
                ))}
                {result.outputs.filter((o) => o.kind === 'audio').slice(0, 1).map((o) => (
                  <Waveform key={o.path} url={fileUrl(o.url)} height={40} label={o.label} />
                ))}
                {result.outputs.map((o) => (
                  <button key={o.path} onClick={() => void window.podsmith.reveal(o.path)} className="text-left flex items-center gap-2 text-sm hover:text-accent">
                    <Icon.File size={13} className="text-muted" />
                    <span className="flex-1 truncate">{o.filename}</span>
                    <Badge>{o.label}</Badge>
                  </button>
                ))}
              </div>
            </Section>
          )}
          <Section title="Previous exports">
            <div className="flex flex-col gap-2 max-h-[420px] overflow-auto">
              {exports.data?.length === 0 && <div className="text-xs text-faint">None yet.</div>}
              {exports.data?.map((e) => (
                <div key={e.id} className="text-xs flex flex-col gap-1 border-b border-border pb-2">
                  <div className="text-muted">{new Date(e.created_at).toLocaleString()}</div>
                  {e.outputs.slice(0, 6).map((o) => (
                    <button key={o.path} className="text-left truncate hover:text-accent" onClick={() => void window.podsmith.reveal(o.path)}>
                      {o.filename ?? o.path.split(/[\\/]/).pop()}
                    </button>
                  ))}
                </div>
              ))}
            </div>
          </Section>
        </div>
      </div>
    </div>
  )
}
