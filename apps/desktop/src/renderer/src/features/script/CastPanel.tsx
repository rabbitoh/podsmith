import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { useVoices } from '../../api/hooks'
import { useEngines } from '../../api/queries'
import type { Line, Speaker } from '../../api/types'
import { Icon } from '../../components/icons'
import { Button, ConfirmDialog, IconButton, Input, Select, Slider } from '../../components/ui'
import { usePlayback } from '../../stores/playback'
import { toast, useUi } from '../../stores/ui'

export function CastPanel({ pid, speakers, lines }: { pid: string; speakers: Speaker[]; lines: Line[] }) {
  const voices = useVoices()
  const engines = useEngines()
  const qc = useQueryClient()
  const navigate = useUi((s) => s.navigate)
  const play = usePlayback((s) => s.play)
  const [expanded, setExpanded] = useState<string | null>(null)
  const [toDelete, setToDelete] = useState<Speaker | null>(null)
  const invalidate = (): void => {
    void qc.invalidateQueries({ queryKey: ['project', pid] })
  }
  const update = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Partial<Speaker> }) => api.patch(`/projects/${pid}/speakers/${id}`, patch),
    onSuccess: invalidate,
    onError: (e) => toast.error('Could not update speaker', errorMessage(e))
  })
  const add = useMutation({
    mutationFn: () => api.post(`/projects/${pid}/speakers`, { name: `Speaker ${speakers.length + 1}` }),
    onSuccess: invalidate,
    onError: (e) => toast.error('Could not add speaker', errorMessage(e))
  })
  const del = useMutation({
    mutationFn: (id: string) => api.del(`/projects/${pid}/speakers/${id}`),
    onSuccess: invalidate
  })
  const cloneEngines = (engines.data ?? []).filter((e) => e.capabilities?.clone && e.kind !== 'tools')

  return (
    <aside className="w-[250px] shrink-0 border-r border-border bg-surface flex flex-col" aria-label="Cast">
      <div className="h-11 flex items-center px-3 border-b border-border">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted flex-1">Cast</h2>
        <IconButton label="Add speaker" onClick={() => add.mutate()} disabled={speakers.length >= 8}>
          <Icon.Plus size={15} />
        </IconButton>
      </div>
      <div className="flex-1 overflow-auto p-2 flex flex-col gap-2">
        {speakers.map((s) => {
          const voice = voices.data?.find((v) => v.id === s.voice_id)
          const count = lines.filter((l) => l.speaker_id === s.id).length
          const open = expanded === s.id
          return (
            <div key={s.id} className="rounded-md border border-border bg-surface-2 p-2.5 flex flex-col gap-2">
              <div className="flex items-center gap-2">
                <span className="h-3 w-3 rounded-full shrink-0" style={{ background: s.color }} />
                <Input
                  defaultValue={s.name}
                  aria-label="Speaker name"
                  onBlur={(e) => e.target.value.trim() && e.target.value !== s.name && update.mutate({ id: s.id, patch: { name: e.target.value.trim() } })}
                  className="h-7 flex-1 bg-transparent border-transparent hover:border-border font-semibold px-1"
                />
                <IconButton label={open ? 'Collapse' : 'More options'} onClick={() => setExpanded(open ? null : s.id)}>
                  <Icon.ChevronDown size={14} className={open ? 'rotate-180' : ''} />
                </IconButton>
              </div>
              <div className="flex gap-1.5 items-center">
                <Select
                  className="flex-1 h-7 text-xs"
                  ariaLabel={`Voice for ${s.name}`}
                  value={s.voice_id ?? ''}
                  onChange={(v) => update.mutate({ id: s.id, patch: { voice_id: v || null } })}
                  options={[{ value: '', label: '— choose voice —' }, ...(voices.data ?? []).map((v) => ({ value: v.id, label: v.name }))]}
                />
                <IconButton label={`Preview ${voice?.name ?? 'voice'}`} disabled={!voice} onClick={() => voice && play(`voice-${voice.id}`, fileUrl(voice.preview_url ?? voice.anchor_url))}>
                  <Icon.Play size={12} />
                </IconButton>
              </div>
              {!s.voice_id && (
                <button className="text-[11px] text-accent text-left" onClick={() => navigate({ name: 'voices' })}>
                  No voice — open Voice Library
                </button>
              )}
              <div className="text-[11px] text-faint">
                {count} line{count === 1 ? '' : 's'}
                {voice ? ` · ${s.engine ?? voice.default_engine}` : ''}
              </div>
              {open && (
                <div className="flex flex-col gap-2 border-t border-border pt-2">
                  <Select
                    className="h-7 text-xs"
                    ariaLabel="Engine"
                    value={s.engine ?? ''}
                    onChange={(v) => update.mutate({ id: s.id, patch: { engine: v || null } })}
                    options={[{ value: '', label: `Voice default${voice ? ` (${voice.default_engine})` : ''}` }, ...cloneEngines.map((e) => ({ value: e.id, label: e.name }))]}
                  />
                  <Slider label="Pan" min={-1} max={1} step={0.05} value={s.pan} onChange={(v) => update.mutate({ id: s.id, patch: { pan: v } })} format={(v) => (v === 0 ? 'C' : v < 0 ? `L${Math.round(-v * 100)}` : `R${Math.round(v * 100)}`)} />
                  <Slider label="Gain" min={-12} max={12} step={0.5} value={s.gain_db} onChange={(v) => update.mutate({ id: s.id, patch: { gain_db: v } })} format={(v) => `${v > 0 ? '+' : ''}${v} dB`} />
                  <Input
                    defaultValue={s.persona ?? ''}
                    placeholder="Persona for AI writer (e.g. curious host)"
                    onBlur={(e) => e.target.value !== (s.persona ?? '') && update.mutate({ id: s.id, patch: { persona: e.target.value || null } })}
                    className="h-7 text-xs"
                  />
                  <Button size="sm" variant="ghost" icon={<Icon.Trash size={12} />} onClick={() => setToDelete(s)}>
                    Remove speaker
                  </Button>
                </div>
              )}
            </div>
          )
        })}
        {speakers.length === 0 && (
          <Button variant="primary" icon={<Icon.Plus size={13} />} onClick={() => add.mutate()}>
            Add a speaker
          </Button>
        )}
      </div>
      <ConfirmDialog
        open={Boolean(toDelete)}
        onClose={() => setToDelete(null)}
        title="Remove speaker?"
        message={<>Lines spoken by “{toDelete?.name}” will keep their text but lose their speaker.</>}
        confirmLabel="Remove"
        onConfirm={() => toDelete && del.mutate(toDelete.id)}
      />
    </aside>
  )
}
