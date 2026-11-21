import { useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { useAssets, useProject, useTimeline } from '../../api/hooks'
import { useJob, useSettings, jobError } from '../../api/queries'
import type { Asset, ProjectSettings, TimelineItem } from '../../api/types'
import { usePlayer } from '../../audio/player'
import { Icon } from '../../components/icons'
import { Badge, Button, Chip, ConfirmDialog, ErrorBox, IconButton, Progress, Section, Select, Slider, fmtMs } from '../../components/ui'
import { Waveform } from '../../components/Waveform'
import { usePlayback } from '../../stores/playback'
import { toast } from '../../stores/ui'

export default function MixTab({ pid }: { pid: string }) {
  const project = useProject(pid)
  const assets = useAssets(pid)
  const tl = useTimeline(pid)
  const settings = useSettings()
  const qc = useQueryClient()
  const play = usePlayback((s) => s.play)
  const playingKey = usePlayback((s) => s.playingKey)
  const pos = usePlayer((s) => s.positionMs)
  const [kind, setKind] = useState<'music' | 'sfx'>('music')
  const [scope, setScope] = useState<'project' | 'global'>('project')
  const [selItem, setSelItem] = useState<string | null>(null)
  const [mixJob, setMixJob] = useState<string | null>(null)
  const [toDelete, setToDelete] = useState<Asset | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const mix = useJob(mixJob)
  const ps = project.data?.settings

  const invalidate = (): void => {
    void qc.invalidateQueries({ queryKey: ['project', pid] })
    void qc.invalidateQueries({ queryKey: ['assets'] })
  }
  const upload = useMutation({
    mutationFn: async (files: File[]) => {
      for (const f of files) {
        const fd = new FormData()
        fd.append('file', f)
        fd.append('kind', kind)
        if (scope === 'project') fd.append('project_id', pid)
        await api.upload('/assets', fd)
      }
    },
    onSuccess: invalidate,
    onError: (e) => toast.error('Upload failed', errorMessage(e))
  })
  const delAsset = useMutation({ mutationFn: (id: string) => api.del(`/assets/${id}`), onSuccess: invalidate })
  const addItem = useMutation({
    mutationFn: (body: Partial<TimelineItem>) => api.post<TimelineItem>(`/projects/${pid}/timeline-items`, body),
    onSuccess: (it) => {
      invalidate()
      setSelItem(it.id)
    },
    onError: (e) => toast.error('Could not add to timeline', errorMessage(e))
  })
  const patchItem = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Partial<TimelineItem> }) => api.patch(`/projects/${pid}/timeline-items/${id}`, patch),
    onSuccess: invalidate
  })
  const delItem = useMutation({ mutationFn: (id: string) => api.del(`/projects/${pid}/timeline-items/${id}`), onSuccess: invalidate })
  const patchSettings = useMutation({
    mutationFn: (s: Partial<ProjectSettings>) => api.patch(`/projects/${pid}`, { settings: s }),
    onSuccess: invalidate
  })
  const addIntro = useMutation({
    mutationFn: async ({ asset, where }: { asset: Asset; where: 'intro' | 'outro' }) => {
      const name = asset.name.replace(/\.[^.]+$/, '')
      if (where === 'intro') {
        await api.patch(`/projects/${pid}/lines/batch`, {
          ops: [
            { op: 'insert', after_id: null, kind: 'pause', cue: { ms: 6000 }, text: '' },
            { op: 'insert', after_id: null, kind: 'music_cue', cue: { asset: name, duck: true, fade_ms: 1500 }, text: '' }
          ]
        })
      } else {
        await api.patch(`/projects/${pid}/lines/batch`, {
          ops: [
            { op: 'insert', kind: 'pause', cue: { ms: 800 }, text: '' },
            { op: 'insert', kind: 'music_cue', cue: { asset: name, duck: false, fade_ms: 1000 }, text: '' }
          ]
        })
      }
    },
    onSuccess: () => {
      invalidate()
      toast.success('Added to the script as a music cue')
    }
  })
  const renderMix = useMutation({
    mutationFn: () => api.post<{ job_id: string }>(`/projects/${pid}/mix`, {}),
    onSuccess: (r) => setMixJob(r.job_id),
    onError: (e) => toast.error('Mix failed to start', errorMessage(e))
  })

  const list = (assets.data ?? []).filter((a) => a.kind === kind && (scope === 'global' ? a.project_id === null : a.project_id === pid))
  const items = tl.data?.items ?? []
  const item = items.find((i) => i.id === selItem)
  const mixResult = mix.data?.status === 'done' ? (mix.data.result as { url: string; lufs: number; true_peak: number; duration_ms: number; target_lufs: number; warnings: string[] }) : null
  const mixing = mix.data && (mix.data.status === 'queued' || mix.data.status === 'running')
  const mastering = settings.data?.mastering_presets ?? {}

  return (
    <div className="flex-1 overflow-auto">
      <div className="max-w-6xl mx-auto p-6 grid grid-cols-[1fr_380px] gap-5">
        <div className="flex flex-col gap-4">
          <Section
            title="Asset library"
            actions={
              <>
                <Button size="sm" icon={<Icon.Upload size={13} />} loading={upload.isPending} onClick={() => fileRef.current?.click()}>
                  Import {kind === 'music' ? 'music' : 'sound effects'}
                </Button>
                <input
                  ref={fileRef}
                  type="file"
                  multiple
                  accept="audio/*"
                  className="hidden"
                  onChange={(e) => {
                    if (e.target.files) upload.mutate(Array.from(e.target.files))
                    e.target.value = ''
                  }}
                />
              </>
            }
          >
            <div className="flex gap-2 mb-3">
              <Chip active={kind === 'music'} onClick={() => setKind('music')}>
                Music
              </Chip>
              <Chip active={kind === 'sfx'} onClick={() => setKind('sfx')}>
                Sound effects
              </Chip>
              <span className="w-px bg-border mx-1" />
              <Chip active={scope === 'project'} onClick={() => setScope('project')}>
                This project
              </Chip>
              <Chip active={scope === 'global'} onClick={() => setScope('global')}>
                Shared library
              </Chip>
            </div>
            {list.length === 0 && <div className="text-sm text-muted py-6 text-center">No {kind === 'music' ? 'music' : 'sound effects'} yet — import WAV/MP3/FLAC files you have the rights to use.</div>}
            <div className="flex flex-col gap-1.5">
              {list.map((a) => (
                <div key={a.id} className="flex items-center gap-2 rounded-md bg-surface-2 border border-border px-2 py-1.5">
                  <IconButton label={`Play ${a.name}`} onClick={() => play(`asset-${a.id}`, fileUrl(a.url))} active={playingKey === `asset-${a.id}`}>
                    {playingKey === `asset-${a.id}` ? <Icon.Stop size={12} /> : <Icon.Play size={12} />}
                  </IconButton>
                  <span className="flex-1 truncate text-sm">{a.name}</span>
                  <span className="text-xs text-faint mono">{fmtMs(a.duration_ms)}</span>
                  {a.loudness_lufs != null && <Badge>{a.loudness_lufs} LUFS</Badge>}
                  {kind === 'music' && (
                    <>
                      <Button size="sm" variant="ghost" onClick={() => addIntro.mutate({ asset: a, where: 'intro' })}>
                        Intro
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => addIntro.mutate({ asset: a, where: 'outro' })}>
                        Outro
                      </Button>
                    </>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    title="Place on the timeline at the playhead"
                    onClick={() => addItem.mutate({ asset_id: a.id, track: kind, start_ms: Math.round(pos), duck: kind === 'music', loop: false, gain_db: kind === 'music' ? -6 : 0, fade_in_ms: kind === 'music' ? 1000 : 0, fade_out_ms: kind === 'music' ? 1500 : 0 })}
                  >
                    Place at {fmtMs(pos)}
                  </Button>
                  <IconButton label={`Delete ${a.name}`} onClick={() => setToDelete(a)}>
                    <Icon.Trash size={13} />
                  </IconButton>
                </div>
              ))}
            </div>
          </Section>
          <Section title="On the timeline">
            {items.length === 0 && <div className="text-sm text-muted">Nothing placed yet. Music cues written in the script (e.g. <span className="mono">{'{music: theme}'}</span>) are mixed too.</div>}
            <div className="flex flex-col gap-1.5">
              {items.map((it) => (
                <button key={it.id} onClick={() => setSelItem(it.id)} className={`text-left flex items-center gap-2 rounded-md px-2 py-1.5 border ${selItem === it.id ? 'border-accent bg-accent/5' : 'border-border bg-surface-2'}`}>
                  <Badge>{it.track}</Badge>
                  <span className="flex-1 truncate text-sm">{it.asset_name}</span>
                  <span className="text-xs mono text-faint">@ {fmtMs(it.start_ms, true)}</span>
                  {it.duck && <Badge tone="info">ducked</Badge>}
                  {it.loop && <Badge>loop</Badge>}
                </button>
              ))}
            </div>
            {item && (
              <div className="mt-4 border-t border-border pt-4 flex flex-col gap-3">
                <div className="flex items-center gap-2">
                  <span className="font-medium flex-1 truncate">{item.asset_name}</span>
                  <Button size="sm" variant="danger" icon={<Icon.Trash size={12} />} onClick={() => { delItem.mutate(item.id); setSelItem(null) }}>
                    Remove
                  </Button>
                </div>
                <Slider label="Start" min={0} max={Math.max(60_000, tl.data?.duration_ms ?? 0)} step={100} value={item.start_ms} onChange={(v) => patchItem.mutate({ id: item.id, patch: { start_ms: Math.round(v) } })} format={(v) => fmtMs(v)} />
                <Slider label="Gain" min={-30} max={6} step={0.5} value={item.gain_db} onChange={(v) => patchItem.mutate({ id: item.id, patch: { gain_db: v } })} format={(v) => `${v} dB`} />
                <Slider label="Fade in" min={0} max={10_000} step={100} value={item.fade_in_ms} onChange={(v) => patchItem.mutate({ id: item.id, patch: { fade_in_ms: v } })} format={(v) => `${(v / 1000).toFixed(1)} s`} />
                <Slider label="Fade out" min={0} max={10_000} step={100} value={item.fade_out_ms} onChange={(v) => patchItem.mutate({ id: item.id, patch: { fade_out_ms: v } })} format={(v) => `${(v / 1000).toFixed(1)} s`} />
                <div className="flex gap-4 text-sm">
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={item.duck} onChange={(e) => patchItem.mutate({ id: item.id, patch: { duck: e.target.checked } })} /> Duck under speech (−12 dB)
                  </label>
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={item.loop} onChange={(e) => patchItem.mutate({ id: item.id, patch: { loop: e.target.checked, end_ms: e.target.checked ? (tl.data?.duration_ms ?? null) : null } })} /> Loop to end
                  </label>
                </div>
              </div>
            )}
          </Section>
        </div>
        <div className="flex flex-col gap-4">
          <Section title="Mix settings">
            {ps && (
              <div className="flex flex-col gap-3 text-sm">
                <div className="flex items-center gap-2">
                  <span className="text-xs text-muted w-24">Mastering</span>
                  <Select className="flex-1" value={ps.mastering} onChange={(v) => patchSettings.mutate({ mastering: v })} options={Object.entries(mastering).map(([k, m]) => ({ value: k, label: m.label }))} />
                </div>
                <Slider label="Pace" min={0.6} max={1.6} step={0.05} value={ps.pace} onChange={(v) => patchSettings.mutate({ pace: v })} format={(v) => `${v.toFixed(2)}×`} />
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={ps.bus?.highpass ?? true} onChange={(e) => patchSettings.mutate({ bus: { ...ps.bus, highpass: e.target.checked } })} /> Low-cut (70 Hz)
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={ps.bus?.deesser ?? true} onChange={(e) => patchSettings.mutate({ bus: { ...ps.bus, deesser: e.target.checked } })} /> De-esser
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={ps.bus?.compressor ?? true} onChange={(e) => patchSettings.mutate({ bus: { ...ps.bus, compressor: e.target.checked } })} /> Gentle compression
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={ps.room_tone} onChange={(e) => patchSettings.mutate({ room_tone: e.target.checked })} /> Room tone (glues lines together)
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={ps.stereo_hosts} onChange={(e) => patchSettings.mutate({ stereo_hosts: e.target.checked })} /> Podcast stereo (two hosts panned ±15%)
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={ps.smart_routing} onChange={(e) => patchSettings.mutate({ smart_routing: e.target.checked })} /> Smart engine routing (laughs → Chatterbox, emotion → VoxCPM2)
                </label>
              </div>
            )}
          </Section>
          <Section title="Mixdown preview" actions={<Button size="sm" variant="primary" icon={<Icon.Layers size={13} />} loading={Boolean(mixing)} onClick={() => renderMix.mutate()}>Render mix</Button>}>
            {mixing && (
              <div className="flex flex-col gap-2">
                <div className="text-sm">{mix.data?.message ?? 'Queued…'}</div>
                <Progress value={mix.data?.progress ?? 0} />
              </div>
            )}
            {mix.data?.status === 'failed' && <ErrorBox message={jobError(mix.data)} onRetry={() => renderMix.mutate()} />}
            {mixResult && (
              <div className="flex flex-col gap-2">
                <div className="flex gap-2 flex-wrap">
                  <Badge tone={Math.abs(mixResult.lufs - mixResult.target_lufs) <= 1 ? 'success' : 'warning'}>{mixResult.lufs} LUFS (target {mixResult.target_lufs})</Badge>
                  <Badge>{mixResult.true_peak} dBTP</Badge>
                  <Badge>{fmtMs(mixResult.duration_ms)}</Badge>
                </div>
                {mixResult.warnings.map((w, i) => (
                  <div key={i} className="text-xs text-warning">⚠ {w}</div>
                ))}
                <Waveform url={fileUrl(mixResult.url)} height={56} label="mixdown" />
              </div>
            )}
            {!mixResult && !mixing && <div className="text-xs text-muted">Renders the full mastered mix (voices, music, ducking, loudness) so you can check it before exporting.</div>}
          </Section>
        </div>
      </div>
      <ConfirmDialog open={Boolean(toDelete)} onClose={() => setToDelete(null)} title="Delete asset?" message={<>“{toDelete?.name}” will be removed from the library and any timeline placements.</>} onConfirm={() => toDelete && delAsset.mutate(toDelete.id)} />
    </div>
  )
}
