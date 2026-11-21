import { useEffect, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { useVoice } from '../../api/hooks'
import { useEngines, waitForJob } from '../../api/queries'
import type { Voice } from '../../api/types'
import { Icon } from '../../components/icons'
import { Badge, Button, ConfirmDialog, Field, IconButton, Input, Select, Spinner, Textarea } from '../../components/ui'
import { Waveform } from '../../components/Waveform'
import { toast } from '../../stores/ui'
import { ACCENTS } from './VoiceLibrary'
import { VoiceEffectsPanel } from './VoiceEffects'

const CONSENT: Record<string, string> = {
  self: 'My own voice',
  consented: 'Person who consented',
  licensed: 'Licensed sample',
  designed: 'Designed (synthetic)'
}

export function VoiceDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const voice = useVoice(id)
  const engines = useEngines()
  const qc = useQueryClient()
  const [draft, setDraft] = useState<Partial<Voice>>({})
  const [confirm, setConfirm] = useState(false)
  const [previewEngine, setPreviewEngine] = useState<string>('')
  const [previewing, setPreviewing] = useState(false)
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const v = voice.data

  useEffect(() => {
    if (v) {
      setDraft({ name: v.name, accent: v.accent, tags: v.tags, default_engine: v.default_engine, anchor_transcript: v.anchor_transcript, description: v.description })
      setPreviewEngine(v.default_engine)
      setPreviewUrl(null)
    }
  }, [v])

  const save = useMutation({
    mutationFn: (patch: Partial<Voice>) => api.patch<Voice>(`/voices/${id}`, patch),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['voices'] })
      toast.success('Voice saved')
    },
    onError: (e) => toast.error('Could not save', errorMessage(e))
  })
  const del = useMutation({
    mutationFn: () => api.del(`/voices/${id}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['voices'] })
      toast.info('Voice moved to trash (purged after 30 days)')
      onClose()
    }
  })
  const dup = useMutation({
    mutationFn: () => api.post<Voice>(`/voices/${id}/duplicate`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['voices'] })
  })
  const exp = useMutation({
    mutationFn: () => api.post<{ path: string; filename: string }>(`/voices/${id}/export`),
    onSuccess: (r) => {
      toast.success(`Exported ${r.filename}`)
      void window.podsmith.reveal(r.path)
    },
    onError: (e) => toast.error('Export failed', errorMessage(e))
  })

  const preview = async (): Promise<void> => {
    setPreviewing(true)
    try {
      const { job_id } = await api.post<{ job_id: string }>(`/voices/${id}/preview`, { engine: previewEngine })
      const job = await waitForJob(job_id)
      setPreviewUrl((job.result?.url as string) ?? null)
      const warnings = (job.result?.warnings as string[]) ?? []
      if (warnings.length) toast.warning('Preview rendered with notes', warnings.join('; '))
      void qc.invalidateQueries({ queryKey: ['voices'] })
    } catch (e) {
      toast.error('Preview failed', errorMessage(e))
    } finally {
      setPreviewing(false)
    }
  }

  const cloneEngines = (engines.data ?? []).filter((e) => e.capabilities?.clone && e.kind !== 'tools')

  return (
    <aside className="w-[400px] shrink-0 border-l border-border bg-surface flex flex-col" aria-label="Voice details">
      <header className="h-12 flex items-center px-4 border-b border-border gap-2">
        <h2 className="font-semibold flex-1 truncate">{v?.name ?? 'Voice'}</h2>
        <IconButton label="Close" onClick={onClose}>
          <Icon.X />
        </IconButton>
      </header>
      {!v ? (
        <div className="p-6">
          <Spinner />
        </div>
      ) : (
        <div className="flex-1 overflow-auto p-4 flex flex-col gap-4">
          <div className="flex gap-1.5 flex-wrap">
            <Badge tone={v.kind === 'cloned' ? 'info' : 'accent'}>{v.kind}</Badge>
            <Badge tone="success" title={`Recorded ${new Date(v.consent_at).toLocaleString()}`}>
              <Icon.Shield size={11} className="mr-1" /> {CONSENT[v.consent_source]}
              {v.consent_subject ? ` — ${v.consent_subject}` : ''}
            </Badge>
          </div>
          <Field label="Reference clip (anchor)">
            <Waveform url={fileUrl(v.anchor_url)} height={48} label="reference clip" />
          </Field>
          <Field label="Name">
            <Input value={draft.name ?? ''} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Accent">
              <Select
                value={draft.accent ?? ''}
                onChange={(val) => setDraft({ ...draft, accent: val || null })}
                options={[{ value: '', label: '—' }, ...ACCENTS]}
              />
            </Field>
            <Field label="Default engine">
              <Select
                value={draft.default_engine ?? ''}
                onChange={(val) => setDraft({ ...draft, default_engine: val })}
                options={cloneEngines.map((e) => ({ value: e.id, label: e.name + (e.status === 'not_installed' ? ' (not installed)' : '') }))}
              />
            </Field>
          </div>
          <Field label="Tags" hint="Comma separated">
            <Input
              value={(draft.tags ?? []).join(', ')}
              onChange={(e) => setDraft({ ...draft, tags: e.target.value.split(',').map((t) => t.trim()).filter(Boolean) })}
            />
          </Field>
          {v.kind === 'designed' && (
            <Field label="Design description">
              <Textarea rows={3} value={draft.description ?? ''} onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
            </Field>
          )}
          <Field label="Reference transcript" hint="Exactly what is said in the reference clip. Accuracy improves cloning.">
            <Textarea rows={3} value={draft.anchor_transcript ?? ''} onChange={(e) => setDraft({ ...draft, anchor_transcript: e.target.value })} />
          </Field>
          <Button variant="primary" loading={save.isPending} onClick={() => save.mutate(draft)}>
            Save changes
          </Button>
          <div className="border-t border-border pt-4 flex flex-col gap-2">
            <div className="text-xs font-medium text-muted">Preview on engine</div>
            <div className="flex gap-2">
              <Select
                className="flex-1"
                value={previewEngine}
                onChange={setPreviewEngine}
                options={cloneEngines.map((e) => ({ value: e.id, label: e.name, disabled: !(e.status === 'available' || e.status === 'running') }))}
              />
              <Button icon={<Icon.Play size={12} />} loading={previewing} onClick={() => void preview()}>
                Render
              </Button>
            </div>
            {(previewUrl || v.preview_url) && <Waveform url={fileUrl(previewUrl ?? v.preview_url)} height={40} label="preview" />}
          </div>
          <VoiceEffectsPanel voice={v} />
          <div className="border-t border-border pt-4 flex gap-2 flex-wrap">
            <Button size="sm" icon={<Icon.Copy size={13} />} onClick={() => dup.mutate()}>
              Duplicate
            </Button>
            <Button size="sm" icon={<Icon.Download size={13} />} loading={exp.isPending} onClick={() => exp.mutate()}>
              Export
            </Button>
            <div className="flex-1" />
            <Button size="sm" variant="danger" icon={<Icon.Trash size={13} />} onClick={() => setConfirm(true)}>
              Delete
            </Button>
          </div>
        </div>
      )}
      <ConfirmDialog
        open={confirm}
        onClose={() => setConfirm(false)}
        title="Delete voice?"
        message={
          <>
            “{v?.name}” will be moved to the trash and permanently removed after 30 days. Projects using it will need a new voice.
          </>
        }
        onConfirm={() => del.mutate()}
      />
    </aside>
  )
}
