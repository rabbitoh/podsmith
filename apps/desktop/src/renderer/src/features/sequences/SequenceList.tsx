import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { Icon } from '../../components/icons'
import { Badge, Button, ConfirmDialog, Dialog, Empty, Field, IconButton, Input, Select, Spinner } from '../../components/ui'
import { toast, useUi } from '../../stores/ui'
import { SIZE_OPTIONS, type SequenceSummary, type SequenceView } from './types'

/** Videos built from an image, one prompted segment at a time (independent of podcast projects). */
export default function SequenceList() {
  const navigate = useUi((s) => s.navigate)
  const qc = useQueryClient()
  // always refetch on arrival: segments, images and names change in the editor without touching this query
  const list = useQuery({ queryKey: ['sequences'], queryFn: () => api.get<SequenceSummary[]>('/sequences'), refetchOnMount: 'always' })
  const [open, setOpen] = useState(false)
  const [toDelete, setToDelete] = useState<SequenceSummary | null>(null)
  const del = useMutation({
    mutationFn: (id: string) => api.del(`/sequences/${id}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['sequences'] }),
    onError: (e) => toast.error('Could not delete', errorMessage(e))
  })
  return (
    <div className="flex-1 min-h-0 overflow-auto">
      <div className="max-w-6xl mx-auto px-6 py-6 flex flex-col gap-5">
        <div className="flex items-center gap-3">
          <div className="flex-1">
            <h1 className="text-lg font-semibold">Videos</h1>
            <div className="text-sm text-muted">Start from a picture and prompt the video one segment at a time; each segment carries on from the last frame of the one before.</div>
          </div>
          <Button variant="ghost" icon={<Icon.Folder size={14} />} title="Each video is a folder in here, named by its ID; stitched videos are in its exports folder" onClick={() => void window.podsmith.openFolder(['sequences'])}>
            Open videos folder
          </Button>
          <Button variant="primary" icon={<Icon.Plus size={14} />} onClick={() => setOpen(true)}>
            New video
          </Button>
        </div>
        {list.isLoading && <Spinner />}
        {list.data?.length === 0 && (
          <Empty
            icon={<Icon.Film size={40} />}
            title="No videos yet"
            action={
              <Button variant="primary" icon={<Icon.Plus size={14} />} onClick={() => setOpen(true)}>
                Make your first video
              </Button>
            }
          >
            Add a start image, describe what happens next, and generate. When a segment looks right, write the next one — it starts exactly where the last one ended. Podsmith stitches them into one video.
          </Empty>
        )}
        <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))' }}>
          {list.data?.map((s) => (
            <div
              key={s.id}
              role="button"
              tabIndex={0}
              onClick={() => navigate({ name: 'sequence', id: s.id })}
              onKeyDown={(e) => e.key === 'Enter' && navigate({ name: 'sequence', id: s.id })}
              className="rounded-lg border border-border bg-surface overflow-hidden flex flex-col cursor-pointer hover:border-[#3a4252] group"
            >
              <div className="aspect-video bg-surface-2 flex items-center justify-center text-faint">
                {s.image_url ? <img src={fileUrl(s.image_url)} alt="" className="w-full h-full object-cover" /> : <Icon.Film size={28} />}
              </div>
              <div className="p-3 flex flex-col gap-2">
                <div className="flex items-start gap-2">
                  <div className="flex-1 min-w-0">
                    <div className="font-semibold truncate">{s.name}</div>
                    <div className="text-xs text-muted">Edited {new Date(s.updated_at).toLocaleString()}</div>
                  </div>
                  <div className="opacity-0 group-hover:opacity-100 focus-within:opacity-100">
                    <IconButton
                      label="Delete video"
                      onClick={(e) => {
                        e.stopPropagation()
                        setToDelete(s)
                      }}
                    >
                      <Icon.Trash size={14} />
                    </IconButton>
                  </div>
                </div>
                <div className="flex gap-1.5">
                  <Badge>
                    {s.generated}/{s.segments} segment{s.segments === 1 ? '' : 's'}
                  </Badge>
                  <Badge>{s.size.replace('x', '×')}</Badge>
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>
      <NewSequenceDialog open={open} onClose={() => setOpen(false)} />
      <ConfirmDialog
        open={Boolean(toDelete)}
        onClose={() => setToDelete(null)}
        title="Delete video?"
        message={<>“{toDelete?.name}”, every generated segment and its stitched videos will be deleted from disk. This can&apos;t be undone.</>}
        onConfirm={() => toDelete && del.mutate(toDelete.id)}
      />
    </div>
  )
}

function NewSequenceDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useUi((s) => s.navigate)
  const qc = useQueryClient()
  const [name, setName] = useState('')
  const [size, setSize] = useState('1280x704')
  const create = useMutation({
    mutationFn: () => api.post<SequenceView>('/sequences', { name: name || 'Untitled video', size }),
    onSuccess: (v) => {
      void qc.invalidateQueries({ queryKey: ['sequences'] })
      onClose()
      setName('')
      navigate({ name: 'sequence', id: v.id })
    },
    onError: (e) => toast.error('Could not create video', errorMessage(e))
  })
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="New video"
      width={460}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={create.isPending} onClick={() => create.mutate()}>
            Create
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <Field label="Name">
          <Input autoFocus value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && create.mutate()} placeholder="e.g. Lighthouse at dusk" />
        </Field>
        <Field label="Video size" hint="Your start image is cropped to this shape. You can change it later, but every segment then needs generating again.">
          <Select value={size} onChange={setSize} options={SIZE_OPTIONS} />
        </Field>
      </div>
    </Dialog>
  )
}
