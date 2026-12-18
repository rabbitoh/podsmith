import { useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage } from '../../api/client'
import { useProjects, useVoices } from '../../api/hooks'
import type { Project, ProjectType } from '../../api/types'
import { Icon } from '../../components/icons'
import { Badge, Button, ConfirmDialog, Dialog, Empty, Field, IconButton, Input, Select, Spinner } from '../../components/ui'
import { toast, useUi } from '../../stores/ui'

const TYPES: { value: ProjectType; label: string; hint: string }[] = [
  { value: 'podcast', label: 'Podcast', hint: 'Multi-host episodes, chapters, −16 LUFS' },
  { value: 'dialogue', label: 'Dialogue / scene', hint: 'Tighter pacing, room tone' },
  { value: 'narration', label: 'Narration', hint: 'Single voice, relaxed pacing' },
  { value: 'social', label: 'Social clip', hint: 'Short, punchy, −14 LUFS' }
]

export default function HomePage() {
  const projects = useProjects()
  const navigate = useUi((s) => s.navigate)
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [aiMode, setAiMode] = useState(false)
  const [toDelete, setToDelete] = useState<Project | null>(null)
  const del = useMutation({
    mutationFn: (id: string) => api.del(`/projects/${id}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects'] }),
    onError: (e) => toast.error('Couldn’t delete the project', errorMessage(e))
  })
  const dup = useMutation({
    mutationFn: (id: string) => api.post<Project>(`/projects/${id}/duplicate`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects'] })
  })
  const backup = useMutation({
    mutationFn: (id: string) => api.post<{ path: string; filename: string }>(`/projects/${id}/backup`),
    onSuccess: (r) => {
      toast.success('Project backed up', `${r.filename} holds the script, takes, assets and voices.`)
      void window.podsmith.reveal(r.path)
    },
    onError: (e) => toast.error('Backup failed', errorMessage(e))
  })
  const restoreInput = useRef<HTMLInputElement>(null)
  const restore = useMutation({
    mutationFn: (file: File) => {
      const fd = new FormData()
      fd.append('file', file)
      return api.upload<{ project_id?: string; id?: string; name?: string }>('/projects/restore', fd)
    },
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: ['projects'] })
      void qc.invalidateQueries({ queryKey: ['voices'] })
      toast.success('Project restored', r.name ? `“${r.name}” is in your projects.` : undefined)
    },
    onError: (e) => toast.error('Restore failed', errorMessage(e))
  })
  return (
    <div className="flex-1 min-h-0 overflow-auto">
      <div className="max-w-6xl mx-auto px-6 py-6 flex flex-col gap-5">
        <div className="flex items-center gap-3">
          <h1 className="text-lg font-semibold flex-1">Projects</h1>
          <input
            ref={restoreInput}
            type="file"
            accept=".podsmith"
            className="hidden"
            aria-label="Backup file to restore"
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) restore.mutate(f)
              e.target.value = ''
            }}
          />
          <Button variant="ghost" icon={<Icon.Folder size={14} />} title="Each project is a folder in here, named by its ID" onClick={() => void window.podsmith.openFolder(['projects'])}>
            Open projects folder
          </Button>
          <Button variant="ghost" icon={<Icon.Upload size={14} />} loading={restore.isPending} onClick={() => restoreInput.current?.click()}>
            Restore backup
          </Button>
          <Button
            icon={<Icon.Sparkle size={14} />}
            onClick={() => {
              setAiMode(true)
              setOpen(true)
            }}
          >
            New with AI script
          </Button>
          <Button
            variant="primary"
            icon={<Icon.Plus size={14} />}
            onClick={() => {
              setAiMode(false)
              setOpen(true)
            }}
          >
            New project
          </Button>
        </div>
        {projects.isLoading && <Spinner />}
        {projects.data?.length === 0 && (
          <Empty
            icon={<Icon.Folder size={40} />}
            title="No projects yet"
            action={
              <Button variant="primary" icon={<Icon.Plus size={14} />} onClick={() => setOpen(true)}>
                Create your first project
              </Button>
            }
          >
            A project holds a cast of voices and a script. Write or import a dialogue, or let AI draft a podcast from a topic, articles or documents.
          </Empty>
        )}
        <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))' }}>
          {projects.data?.map((p) => (
            <div
              key={p.id}
              role="button"
              tabIndex={0}
              onClick={() => navigate({ name: 'project', id: p.id })}
              onKeyDown={(e) => e.key === 'Enter' && navigate({ name: 'project', id: p.id })}
              className="rounded-lg border border-border bg-surface p-4 flex flex-col gap-3 cursor-pointer hover:border-[#3a4252] group"
            >
              <div className="flex items-start gap-2">
                <div className="flex-1 min-w-0">
                  <div className="font-semibold truncate">{p.name}</div>
                  <div className="text-xs text-muted">Edited {new Date(p.updated_at).toLocaleString()}</div>
                </div>
                <div className="opacity-0 group-hover:opacity-100 flex">
                  <IconButton
                    label="Duplicate project"
                    onClick={(e) => {
                      e.stopPropagation()
                      dup.mutate(p.id)
                    }}
                  >
                    <Icon.Copy size={14} />
                  </IconButton>
                  <IconButton
                    label="Back up project (.podsmith)"
                    onClick={(e) => {
                      e.stopPropagation()
                      backup.mutate(p.id)
                    }}
                  >
                    <Icon.Download size={14} />
                  </IconButton>
                  <IconButton
                    label="Delete project"
                    onClick={(e) => {
                      e.stopPropagation()
                      setToDelete(p)
                    }}
                  >
                    <Icon.Trash size={14} />
                  </IconButton>
                </div>
              </div>
              <div className="flex gap-1.5">
                <Badge tone="accent">{TYPES.find((t) => t.value === p.type)?.label}</Badge>
                <Badge>{p.speaker_count ?? 0} speakers</Badge>
                <Badge>{p.line_count ?? 0} lines</Badge>
              </div>
            </div>
          ))}
        </div>
      </div>
      <NewProjectDialog open={open} ai={aiMode} onClose={() => setOpen(false)} />
      <ConfirmDialog
        open={Boolean(toDelete)}
        onClose={() => setToDelete(null)}
        title="Delete project?"
        message={<>“{toDelete?.name}” will be deleted permanently, with its rendered audio and the exports saved in it. Export or back it up first if you want to keep anything. This can’t be undone.</>}
        onConfirm={() => toDelete && del.mutate(toDelete.id)}
      />
    </div>
  )
}

function NewProjectDialog({ open, ai, onClose }: { open: boolean; ai: boolean; onClose: () => void }) {
  const voices = useVoices()
  const navigate = useUi((s) => s.navigate)
  const qc = useQueryClient()
  const [name, setName] = useState('')
  const [type, setType] = useState<ProjectType>('podcast')
  const [speakers, setSpeakers] = useState<{ name: string; voice_id: string }[]>([
    { name: 'Host', voice_id: '' },
    { name: 'Guest', voice_id: '' }
  ])
  const create = useMutation({
    mutationFn: () =>
      api.post<Project>('/projects', {
        name: name || 'Untitled episode',
        type,
        speakers: speakers.filter((s) => s.name.trim()).map((s) => ({ name: s.name.trim(), voice_id: s.voice_id || null }))
      }),
    onSuccess: (p) => {
      void qc.invalidateQueries({ queryKey: ['projects'] })
      onClose()
      navigate({ name: 'project', id: p.id, tab: ai ? 'ai' : 'script' })
    },
    onError: (e) => toast.error('Could not create project', errorMessage(e))
  })
  const voiceOptions = [{ value: '', label: '— choose voice —' }, ...(voices.data ?? []).map((v) => ({ value: v.id, label: v.name }))]
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={ai ? 'New project with AI script' : 'New project'}
      width={560}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={create.isPending} onClick={() => create.mutate()}>
            {ai ? 'Create & open AI writer' : 'Create'}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <Field label="Name">
          <Input autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Episode 12 — The surf trip" />
        </Field>
        <div className="grid grid-cols-2 gap-2">
          {TYPES.map((t) => (
            <button
              key={t.value}
              type="button"
              onClick={() => {
                setType(t.value)
                if (t.value === 'narration') setSpeakers([{ name: 'Narrator', voice_id: speakers[0]?.voice_id ?? '' }])
              }}
              className={`text-left rounded-md border p-2.5 ${type === t.value ? 'border-accent bg-accent/5' : 'border-border hover:border-[#3a4252]'}`}
            >
              <div className="font-medium">{t.label}</div>
              <div className="text-xs text-muted">{t.hint}</div>
            </button>
          ))}
        </div>
        <div className="flex flex-col gap-2">
          <div className="text-xs font-medium text-muted">Cast</div>
          {speakers.map((s, i) => (
            <div key={i} className="flex gap-2">
              <Input value={s.name} onChange={(e) => setSpeakers(speakers.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} className="w-40" aria-label="Speaker name" />
              <Select
                className="flex-1"
                ariaLabel="Voice"
                value={s.voice_id}
                onChange={(v) => setSpeakers(speakers.map((x, j) => (j === i ? { ...x, voice_id: v } : x)))}
                options={voiceOptions}
              />
              <IconButton label="Remove speaker" onClick={() => setSpeakers(speakers.filter((_, j) => j !== i))}>
                <Icon.X size={14} />
              </IconButton>
            </div>
          ))}
          {speakers.length < 8 && (
            <Button size="sm" variant="ghost" icon={<Icon.Plus size={13} />} onClick={() => setSpeakers([...speakers, { name: `Speaker ${speakers.length + 1}`, voice_id: '' }])}>
              Add speaker
            </Button>
          )}
          {voices.data?.length === 0 && <div className="text-xs text-warning">You have no voices yet — you can assign them later from the cast panel.</div>}
        </div>
      </div>
    </Dialog>
  )
}
