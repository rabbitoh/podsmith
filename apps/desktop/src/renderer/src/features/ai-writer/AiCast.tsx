import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage } from '../../api/client'
import { useVoices } from '../../api/hooks'
import type { Speaker } from '../../api/types'
import { Icon } from '../../components/icons'
import { Button, ConfirmDialog, IconButton, Input, Select } from '../../components/ui'
import { toast } from '../../stores/ui'

const MAX_SPEAKERS = 8

/** Cast editor for the AI writer: the writer needs names and personas, so they're editable here, not just in the Script tab. */
export function AiCast({ pid, speakers, wanted }: { pid: string; speakers: Speaker[]; wanted?: number }) {
  const voices = useVoices()
  const qc = useQueryClient()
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
    mutationFn: () => {
      const taken = new Set(speakers.map((s) => s.name))
      let n = speakers.length + 1
      while (taken.has(`Speaker ${n}`)) n++
      return api.post(`/projects/${pid}/speakers`, { name: `Speaker ${n}` })
    },
    onSuccess: invalidate,
    onError: (e) => toast.error('Could not add speaker', errorMessage(e))
  })
  const del = useMutation({
    mutationFn: (id: string) => api.del(`/projects/${pid}/speakers/${id}`),
    onSuccess: invalidate,
    onError: (e) => toast.error('Could not remove speaker', errorMessage(e))
  })

  return (
    <div className="flex flex-col gap-2">
      {speakers.map((s) => (
        <div key={s.id} className="rounded-md border border-border bg-surface-2 p-2 flex flex-col gap-1.5">
          <div className="flex items-center gap-2">
            <span className="h-2.5 w-2.5 rounded-full shrink-0" style={{ background: s.color }} />
            <Input
              defaultValue={s.name}
              aria-label="Speaker name"
              onBlur={(e) => e.target.value.trim() && e.target.value.trim() !== s.name && update.mutate({ id: s.id, patch: { name: e.target.value.trim() } })}
              className="h-7 flex-1 font-semibold px-1.5"
            />
            <IconButton label={`Remove ${s.name}`} onClick={() => setToDelete(s)}>
              <Icon.Trash size={13} />
            </IconButton>
          </div>
          <Select
            className="h-7 text-xs"
            ariaLabel={`Voice for ${s.name}`}
            value={s.voice_id ?? ''}
            onChange={(v) => update.mutate({ id: s.id, patch: { voice_id: v || null } })}
            options={[{ value: '', label: '— choose voice (can do later) —' }, ...(voices.data ?? []).map((v) => ({ value: v.id, label: v.name }))]}
          />
          <Input
            defaultValue={s.persona ?? ''}
            aria-label={`Persona for ${s.name}`}
            placeholder="Persona, e.g. curious host, sceptical scientist"
            onBlur={(e) => e.target.value.trim() !== (s.persona ?? '') && update.mutate({ id: s.id, patch: { persona: e.target.value.trim() || null } })}
            className="h-7 text-xs"
          />
        </div>
      ))}
      {wanted !== undefined && speakers.length < wanted && (
        <div className="text-xs text-warning">This format is written for {wanted} speakers — add {wanted - speakers.length} more, or pick another format.</div>
      )}
      <Button size="sm" variant={speakers.length === 0 ? 'primary' : 'secondary'} icon={<Icon.Plus size={12} />} loading={add.isPending} disabled={speakers.length >= MAX_SPEAKERS} onClick={() => add.mutate()}>
        Add speaker
      </Button>
      <ConfirmDialog
        open={Boolean(toDelete)}
        onClose={() => setToDelete(null)}
        title="Remove speaker?"
        message={<>Lines spoken by “{toDelete?.name}” will keep their text but lose their speaker.</>}
        confirmLabel="Remove"
        onConfirm={() => toDelete && del.mutate(toDelete.id)}
      />
    </div>
  )
}
