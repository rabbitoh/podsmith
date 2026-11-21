import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { useAssets } from '../../api/hooks'
import { useEngines } from '../../api/queries'
import { EMOTIONS, type Delivery, type Emotion, type Line, type Speaker, type TakeSummary } from '../../api/types'
import { Icon } from '../../components/icons'
import { Badge, Button, Chip, Field, IconButton, Input, Select, Slider, Textarea, cx, fmtMs } from '../../components/ui'
import { usePlayback } from '../../stores/playback'
import { toast } from '../../stores/ui'
import type { LineFields } from '../project/useScript'
import { AuditionDialog } from '../audition/AuditionDialog'

interface Props {
  pid: string
  line: Line | null
  lines: Line[]
  speakers: Speaker[]
  onChange: (fields: LineFields) => void
  onRegenerate: () => void
  onRender: () => void
  onAddBackchannel: (speakerId: string, text: string) => void
}

const QUICK_BC = ['yeah', 'mm-hm', 'right', 'totally', 'oh wow', 'exactly', 'ha']

export function Inspector({ pid, line, lines, speakers, onChange, onRegenerate, onRender, onAddBackchannel }: Props) {
  const engines = useEngines()
  const assets = useAssets(pid)
  const [bcSpeaker, setBcSpeaker] = useState<string>('')
  const [auditionOpen, setAuditionOpen] = useState(false)
  if (!line) {
    return (
      <aside className="w-[320px] shrink-0 border-l border-border bg-surface p-4 text-muted text-sm" aria-label="Inspector">
        Select a line to adjust its delivery, timing, engine and takes.
        <div className="mt-6 text-xs text-faint flex flex-col gap-1.5">
          <div><span className="mono">Enter</span> new line · <span className="mono">Tab</span> switch speaker</div>
          <div><span className="mono">[</span> non-verbal tags · <span className="mono">Ctrl+Enter</span> render line</div>
          <div><span className="mono">Ctrl+R</span> new take · <span className="mono">Alt+↑/↓</span> move line</div>
          <div><span className="mono">Space</span> play/stop · <span className="mono">Ctrl+Z / Ctrl+Y</span> undo/redo</div>
        </div>
      </aside>
    )
  }
  const d: Delivery = line.delivery ?? {}
  const setD = (patch: Partial<Delivery>): void => onChange({ delivery: { ...d, ...patch } })
  const isSpeech = line.kind === 'speech' || line.kind === 'backchannel'
  const cloneEngines = (engines.data ?? []).filter((e) => e.capabilities?.clone && e.kind !== 'tools')
  const speaker = speakers.find((s) => s.id === line.speaker_id)
  const others = speakers.filter((s) => s.id !== line.speaker_id)

  return (
    <aside className="w-[320px] shrink-0 border-l border-border bg-surface overflow-auto" aria-label="Inspector">
      <div className="p-4 flex flex-col gap-4">
        <div className="flex gap-2">
          <Field label="Type" className="flex-1">
            <Select
              value={line.kind}
              onChange={(v) => onChange({ kind: v as Line['kind'], ...(v === 'backchannel' ? { anchor_ratio: line.anchor_ratio ?? 0.6 } : {}) })}
              options={[
                { value: 'speech', label: 'Speech' },
                { value: 'backchannel', label: 'Backchannel (over previous line)' },
                { value: 'chapter', label: 'Chapter marker' },
                { value: 'music_cue', label: 'Music cue' },
                { value: 'sfx_cue', label: 'Sound effect cue' },
                { value: 'pause', label: 'Pause' }
              ]}
            />
          </Field>
        </div>

        {isSpeech && (
          <>
            <Field label="Speaker">
              <Select value={line.speaker_id ?? ''} onChange={(v) => onChange({ speaker_id: v || null })} options={[{ value: '', label: '—' }, ...speakers.map((s) => ({ value: s.id, label: s.name }))]} />
            </Field>
            <div className="flex flex-col gap-2">
              <div className="text-xs font-medium text-muted">Emotion</div>
              <div className="flex flex-wrap gap-1.5">
                {EMOTIONS.map((e) => (
                  <Chip key={e} active={(d.emotion ?? 'neutral') === e} onClick={() => setD({ emotion: e as Emotion })}>
                    {e}
                  </Chip>
                ))}
              </div>
              <Slider label="Intensity" min={0} max={1} step={0.05} value={d.intensity ?? 0.5} onChange={(v) => setD({ intensity: v })} format={(v) => `${Math.round(v * 100)}%`} />
              <Slider label="Speed" min={0.7} max={1.4} step={0.05} value={d.speed ?? 1} onChange={(v) => setD({ speed: v })} format={(v) => `${v.toFixed(2)}×`} />
              <Field label="Direction" hint="Free text, e.g. “leaning in, conspiratorial” (used by engines with instructed delivery)">
                <Input value={d.direction ?? ''} onChange={(e) => setD({ direction: e.target.value || null })} />
              </Field>
            </div>
            <div className="flex flex-col gap-2">
              <div className="flex items-center justify-between">
                <div className="text-xs font-medium text-muted">{line.kind === 'backchannel' ? 'Position over previous line' : 'Gap before this line'}</div>
                {line.kind !== 'backchannel' && (
                  <button className="text-xs text-accent" onClick={() => onChange({ gap_ms: line.gap_ms == null ? 0 : null })}>
                    {line.gap_ms == null ? 'Set manually' : 'Auto'}
                  </button>
                )}
              </div>
              {line.kind === 'backchannel' ? (
                <Slider label="At" min={0} max={1} step={0.05} value={line.anchor_ratio ?? 0.6} onChange={(v) => onChange({ anchor_ratio: v })} format={(v) => `${Math.round(v * 100)}%`} />
              ) : line.gap_ms == null ? (
                <div className="text-xs text-faint">Automatic natural turn-taking gap (project pace applies).</div>
              ) : (
                <Slider label={line.gap_ms < 0 ? 'Overlap' : 'Gap'} min={-1500} max={3000} step={20} value={line.gap_ms} onChange={(v) => onChange({ gap_ms: Math.round(v) })} format={(v) => `${Math.round(v)} ms`} />
              )}
            </div>
            <Field label="Engine for this line">
              <Select
                value={line.engine_override ?? ''}
                onChange={(v) => onChange({ engine_override: v || null })}
                options={[{ value: '', label: `Speaker default${speaker?.engine ? ` (${speaker.engine})` : ''}` }, ...cloneEngines.map((e) => ({ value: e.id, label: e.name, disabled: !(e.status === 'available' || e.status === 'running') }))]}
              />
            </Field>
            {line.engine_override && <div className="text-[11px] text-warning -mt-2">Different engines can sound slightly different for the same voice.</div>}
            <div className="flex gap-2">
              <Button size="sm" variant="primary" icon={<Icon.Bolt size={13} />} onClick={onRender}>
                Render
              </Button>
              <Button size="sm" icon={<Icon.Refresh size={13} />} onClick={onRegenerate} disabled={!line.take}>
                New take
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setAuditionOpen(true)} disabled={!line.speaker_id || !line.text.trim()}>
                Audition engines
              </Button>
            </div>
            {auditionOpen && <AuditionDialog line={line} open={auditionOpen} onClose={() => setAuditionOpen(false)} />}
            {line.kind === 'speech' && others.length > 0 && (
              <div className="flex flex-col gap-2 border-t border-border pt-3">
                <div className="text-xs font-medium text-muted">Add a backchannel over this line</div>
                <Select value={bcSpeaker || others[0].id} onChange={setBcSpeaker} options={others.map((s) => ({ value: s.id, label: s.name }))} />
                <div className="flex flex-wrap gap-1.5">
                  {QUICK_BC.map((t) => (
                    <Chip key={t} onClick={() => onAddBackchannel(bcSpeaker || others[0].id, t)}>
                      {t}
                    </Chip>
                  ))}
                </div>
              </div>
            )}
            <TakesPanel line={line} />
          </>
        )}

        {line.kind === 'chapter' && <div className="text-xs text-muted">Chapters appear in exported MP3/M4A files, chapters.json and the timeline ruler.</div>}

        {(line.kind === 'music_cue' || line.kind === 'sfx_cue') && (
          <div className="flex flex-col gap-3">
            <Field label="Asset">
              <Select
                value={line.cue?.asset ?? ''}
                onChange={(v) => onChange({ cue: { ...(line.cue ?? {}), asset: v } })}
                options={[{ value: '', label: '— choose —' }, { value: 'stop', label: 'Stop music' }, ...(assets.data ?? []).filter((a) => a.kind === (line.kind === 'music_cue' ? 'music' : 'sfx')).map((a) => ({ value: a.name.replace(/\.[^.]+$/, ''), label: a.name }))]}
              />
            </Field>
            <Slider label="Gain" min={-30} max={6} step={0.5} value={line.cue?.gain_db ?? 0} onChange={(v) => onChange({ cue: { ...(line.cue ?? {}), gain_db: v } })} format={(v) => `${v} dB`} />
            <Slider label="Fade" min={0} max={8000} step={100} value={line.cue?.fade_ms ?? 0} onChange={(v) => onChange({ cue: { ...(line.cue ?? {}), fade_ms: v } })} format={(v) => `${(v / 1000).toFixed(1)} s`} />
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={line.cue?.duck ?? line.kind === 'music_cue'} onChange={(e) => onChange({ cue: { ...(line.cue ?? {}), duck: e.target.checked } })} />
              Duck under speech
            </label>
            {line.kind === 'music_cue' && (
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={Boolean(line.cue?.loop)} onChange={(e) => onChange({ cue: { ...(line.cue ?? {}), loop: e.target.checked } })} />
                Loop until next music cue
              </label>
            )}
            <div className="text-xs text-faint">Import music and SFX in the Mix tab.</div>
          </div>
        )}

        {line.kind === 'pause' && (
          <Slider label="Length" min={200} max={10000} step={100} value={line.cue?.ms ?? 1000} onChange={(v) => onChange({ cue: { ms: v } })} format={(v) => `${(v / 1000).toFixed(1)} s`} />
        )}
        <div className="text-[10px] text-faint mono">#{lines.findIndex((l) => l.id === line.id) + 1} · {line.id}</div>
      </div>
    </aside>
  )
}

function TakesPanel({ line }: { line: Line }) {
  const qc = useQueryClient()
  const play = usePlayback((s) => s.play)
  const playing = usePlayback((s) => s.playingKey)
  const takes = useQuery({
    queryKey: ['takes', line.id, line.take_count, line.selected_take_id],
    queryFn: () => api.get<TakeSummary[]>(`/lines/${line.id}/takes`),
    enabled: (line.take_count ?? 0) > 0
  })
  const select = useMutation({
    mutationFn: (takeId: string) => api.post(`/lines/${line.id}/select-take`, { take_id: takeId }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['project', line.project_id] })
    },
    onError: (e) => toast.error('Could not select take', errorMessage(e))
  })
  if (!line.take_count) return <div className="text-xs text-faint border-t border-border pt-3">No takes yet — render this line.</div>
  const qa = line.take?.qa
  return (
    <div className="flex flex-col gap-2 border-t border-border pt-3">
      <div className="text-xs font-medium text-muted">Takes</div>
      {qa && (
        <div className={cx('rounded-md p-2 text-xs', qa.passed ? 'bg-success/10' : 'bg-danger/10')}>
          <div className="font-medium">{qa.passed ? 'Passed quality check' : 'Failed quality check'}</div>
          {qa.reasons.map((r, i) => (
            <div key={i}>• {r}</div>
          ))}
          <div className="text-faint mt-1 mono">
            {qa.wer != null && `WER ${(qa.wer * 100).toFixed(0)}% · `}
            {qa.cps != null && `${qa.cps} chars/s`}
            {qa.skipped?.length ? ` · skipped: ${qa.skipped.join(', ')}` : ''}
          </div>
          {qa.transcript && <div className="text-muted mt-1 italic">“{qa.transcript}”</div>}
        </div>
      )}
      {takes.data?.map((t, i) => (
        <div key={t.id} className={cx('flex items-center gap-2 rounded-md px-2 py-1.5 border', t.id === line.selected_take_id ? 'border-accent bg-accent/5' : 'border-border')}>
          <IconButton label={`Play take ${takes.data.length - i}`} onClick={() => play(`take-${t.id}`, fileUrl(t.url))} active={playing === `take-${t.id}`}>
            {playing === `take-${t.id}` ? <Icon.Stop size={12} /> : <Icon.Play size={12} />}
          </IconButton>
          <div className="flex-1 min-w-0 text-xs">
            <div>
              Take {takes.data.length - i} · {fmtMs(t.duration_ms, true)}
            </div>
            <div className="text-faint">
              {t.engine} · seed {t.seed}
            </div>
          </div>
          {t.qa && <Badge tone={t.qa.passed ? 'success' : 'danger'}>{t.qa.passed ? 'QA ✓' : 'QA ✗'}</Badge>}
          {t.id !== line.selected_take_id && (
            <Button size="sm" variant="ghost" onClick={() => select.mutate(t.id)}>
              Use
            </Button>
          )}
        </div>
      ))}
      <Textarea readOnly value={line.take?.warnings?.join('\n') ?? ''} rows={line.take?.warnings?.length ? 2 : 1} className={cx('text-xs', !line.take?.warnings?.length && 'hidden')} />
    </div>
  )
}
