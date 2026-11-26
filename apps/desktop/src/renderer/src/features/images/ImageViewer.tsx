import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { Icon } from '../../components/icons'
import { Button, ConfirmDialog, Dialog, Field, Input, Select, Spinner } from '../../components/ui'
import { toast, useUi } from '../../stores/ui'
import type { Character, SequenceSummary, SequenceView } from '../sequences/types'
import { useImageForm } from './store'
import { fileName, type ImageItem, type ImageLibrary } from './types'

/** One picture large, with how it was made and what to do with it. ←/→ step through ``list``. */
export function ImageViewer({
  id,
  list,
  lib,
  onNavigate,
  onClose
}: {
  id: string
  list: ImageItem[]
  lib: ImageLibrary
  onNavigate: (id: string) => void
  onClose: () => void
}) {
  const qc = useQueryClient()
  const form = useImageForm()
  const [confirm, setConfirm] = useState(false)
  const [useIn, setUseIn] = useState<'video' | 'character' | null>(null)
  const at = list.findIndex((i) => i.id === id)
  const img = list[at]
  const byId = new Map(lib.images.map((i) => [i.id, i]))

  useEffect(() => {
    if (useIn || confirm) return
    const onKey = (e: KeyboardEvent): void => {
      if ((e.target as HTMLElement | null)?.closest('input, textarea, select')) return
      if (e.key === 'ArrowLeft' && at > 0) onNavigate(list[at - 1].id)
      if (e.key === 'ArrowRight' && at < list.length - 1) onNavigate(list[at + 1].id)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [at, list, onNavigate, useIn, confirm])

  useEffect(() => {
    if (!img) onClose() // deleted
  }, [img, onClose])
  if (!img) return null

  const remove = async (): Promise<void> => {
    const next = list[at + 1] ?? list[at - 1]
    try {
      qc.setQueryData(['images'], await api.del<ImageLibrary>(`/images/${img.id}`))
      if (next) onNavigate(next.id)
      else onClose()
    } catch (e) {
      toast.error('Could not delete', errorMessage(e))
    }
  }
  const generated = img.source === 'generated'
  const refs = img.refs.map((r) => byId.get(r))

  return (
    // while a dialog of its own is open, Escape closes only that one
    <Dialog open onClose={useIn || confirm ? () => undefined : onClose} title={generated ? `${img.model_label || 'Picture'} · ${img.width}×${img.height}` : img.name || 'Imported picture'} width={1100}>
      <div className="flex gap-5 min-h-0">
        <div className="flex-1 min-w-0 flex flex-col gap-2">
          <div className="relative bg-surface-2 rounded-md flex items-center justify-center" style={{ height: '64vh' }}>
            <img src={fileUrl(img.url)} alt={img.prompt || img.name} className="max-w-full max-h-full object-contain" />
            {at > 0 && (
              <button
                className="absolute left-2 top-1/2 -translate-y-1/2 h-9 w-9 rounded-full bg-black/60 text-white flex items-center justify-center hover:bg-black/80"
                aria-label="Previous picture"
                onClick={() => onNavigate(list[at - 1].id)}
              >
                <Icon.Chevron size={16} className="rotate-180" />
              </button>
            )}
            {at < list.length - 1 && (
              <button
                className="absolute right-2 top-1/2 -translate-y-1/2 h-9 w-9 rounded-full bg-black/60 text-white flex items-center justify-center hover:bg-black/80"
                aria-label="Next picture"
                onClick={() => onNavigate(list[at + 1].id)}
              >
                <Icon.Chevron size={16} />
              </button>
            )}
          </div>
          <div className="text-[11px] text-faint text-center">
            {at + 1} of {list.length} · ← → to step through
          </div>
        </div>

        <div className="w-[300px] shrink-0 flex flex-col gap-4 overflow-auto" style={{ maxHeight: '68vh' }}>
          {generated ? (
            <>
              <div className="flex flex-col gap-1">
                <div className="flex items-center gap-2">
                  <span className="text-xs text-muted flex-1">Prompt</span>
                  <button className="text-[11px] text-muted hover:text-text flex items-center gap-1" onClick={() => void navigator.clipboard.writeText(img.prompt).then(() => toast.success('Prompt copied'))}>
                    <Icon.Copy size={11} /> Copy
                  </button>
                </div>
                <div className="text-sm whitespace-pre-wrap break-words max-h-48 overflow-auto">{img.prompt}</div>
              </div>
              <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
                <dt className="text-muted">Model</dt>
                <dd>{img.model_label}</dd>
                <dt className="text-muted">Size</dt>
                <dd>
                  {img.width} × {img.height}
                </dd>
                <dt className="text-muted">Seed</dt>
                <dd className="mono">{img.seed}</dd>
                <dt className="text-muted">Steps</dt>
                <dd>{img.steps}</dd>
                <dt className="text-muted">Guidance</dt>
                <dd>{img.cfg}</dd>
                {img.negative && (
                  <>
                    <dt className="text-muted">Negative</dt>
                    <dd className="break-words">{img.negative}</dd>
                  </>
                )}
                <dt className="text-muted">Made</dt>
                <dd>{new Date(img.created_at).toLocaleString()}</dd>
              </dl>
              {refs.length > 0 && (
                <div className="flex flex-col gap-1">
                  <span className="text-xs text-muted">References</span>
                  <div className="flex gap-1.5 flex-wrap">
                    {refs.map((r, k) =>
                      r ? (
                        <button key={r.id} onClick={() => onNavigate(r.id)} className="w-12 h-12 rounded overflow-hidden border border-border" title={`<image${k + 1}>`}>
                          <img src={fileUrl(r.url)} alt={`<image${k + 1}>`} className="w-full h-full object-cover" />
                        </button>
                      ) : (
                        <span key={k} className="w-12 h-12 rounded border border-dashed border-border text-[10px] text-faint flex items-center justify-center text-center">
                          deleted
                        </span>
                      )
                    )}
                  </div>
                </div>
              )}
            </>
          ) : (
            <div className="text-xs text-muted">
              Imported {new Date(img.created_at).toLocaleString()} · {img.width} × {img.height}
            </div>
          )}

          <div className="flex flex-col gap-1.5">
            <span className="text-xs text-muted">Make more</span>
            {generated && (
              <Button
                icon={<Icon.Refresh size={13} />}
                className="justify-start"
                title="Fill in the form with this picture's prompt, model, size, seed and references"
                onClick={() => {
                  form.reuse(img)
                  onClose()
                  toast.info('Settings filled in', 'Change the prompt or clear the seed for a new variation.')
                }}
              >
                Use these settings again
              </Button>
            )}
            <Button
              icon={<Icon.Image size={13} />}
              className="justify-start"
              title="Edit this picture, or combine it with others"
              onClick={() => {
                if (form.addRef(img.id, lib.limits.refs)) {
                  onClose()
                  toast.info(`Added as <image${useImageForm.getState().refs.indexOf(img.id) + 1}>`, 'Say in the prompt what to change, or how to use it.')
                } else toast.info(`At most ${lib.limits.refs} reference pictures`)
              }}
            >
              Use as a reference
            </Button>
          </div>

          <div className="flex flex-col gap-1.5">
            <span className="text-xs text-muted">Use it</span>
            <Button icon={<Icon.Film size={13} />} className="justify-start" onClick={() => setUseIn('video')}>
              In a video…
            </Button>
            <Button icon={<Icon.Voices size={13} />} className="justify-start" onClick={() => setUseIn('character')}>
              As a character&apos;s picture…
            </Button>
            <Button
              icon={<Icon.Download size={13} />}
              className="justify-start"
              onClick={async () => {
                const to = await window.podsmith.saveCopy(img.path, fileName(img))
                if (to) toast.success('Saved', to)
              }}
            >
              Save a copy…
            </Button>
            <Button
              icon={<Icon.Copy size={13} />}
              className="justify-start"
              onClick={async () => {
                if (await window.podsmith.copyImage(img.path)) toast.success('Picture copied', 'Paste it into any app.')
                else toast.error('Could not copy the picture')
              }}
            >
              Copy picture
            </Button>
            <Button icon={<Icon.Folder size={13} />} className="justify-start" onClick={() => void window.podsmith.reveal(img.path)}>
              Show in folder
            </Button>
            <Button variant="ghost" icon={<Icon.Trash size={13} />} className="justify-start text-danger" onClick={() => setConfirm(true)}>
              Delete
            </Button>
          </div>
        </div>
      </div>
      <ConfirmDialog
        open={confirm}
        onClose={() => setConfirm(false)}
        title="Delete this picture?"
        message="It's removed from your library and its file deleted. Videos and characters that use it keep their own copy."
        onConfirm={() => void remove()}
      />
      {useIn === 'video' && <UseInVideo img={img} onClose={() => setUseIn(null)} />}
      {useIn === 'character' && <UseOnCharacter img={img} onClose={() => setUseIn(null)} />}
    </Dialog>
  )
}

const NEW = '__new__'

/** Use a picture as a video's start image or a new shot's picture, or start a new video from it. */
function UseInVideo({ img, onClose }: { img: ImageItem; onClose: () => void }) {
  const qc = useQueryClient()
  const navigate = useUi((s) => s.navigate)
  const videos = useQuery({ queryKey: ['sequences'], queryFn: () => api.get<SequenceSummary[]>('/sequences') })
  const [sid, setSid] = useState<string>('')
  const [segId, setSegId] = useState<string>('')
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!sid && videos.data) setSid(videos.data[0]?.id ?? NEW)
  }, [sid, videos.data])
  const seq = useQuery({ queryKey: ['sequence', sid], queryFn: () => api.get<SequenceView>(`/sequences/${sid}`), enabled: Boolean(sid) && sid !== NEW })
  // shots that start from a picture of their own: segment 1, and new shots that are generated (not your own video)
  const shots = (seq.data?.segments ?? []).filter((s) => s.index === 0 || (s.start === 'new' && s.source === 'generate'))
  useEffect(() => setSegId(''), [sid])
  const target = shots.find((s) => s.id === segId) ?? shots[0]
  const replaces = target ? Boolean(target.index === 0 ? seq.data?.image_url : target.image_url) : false
  const landscape = img.width >= img.height

  const go = async (): Promise<void> => {
    setBusy(true)
    try {
      let id = sid
      if (sid === NEW) {
        const v = await api.post<SequenceView>('/sequences', { name: name.trim() || 'Untitled video', size: landscape ? '1280x704' : '704x1280' })
        id = v.id
      }
      const r = await api.post<{ message: string }>(`/images/${img.id}/use`, { target: 'video', sequence_id: id, segment_id: sid === NEW ? null : (target?.id ?? null) })
      void qc.invalidateQueries({ queryKey: ['sequences'] })
      void qc.invalidateQueries({ queryKey: ['sequence', id] })
      onClose()
      if (sid === NEW) navigate({ name: 'sequence', id })
      else toast.success(r.message)
    } catch (e) {
      toast.error('Could not use the picture', errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open
      onClose={onClose}
      title="Use in a video"
      width={480}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={busy} disabled={!sid || (sid !== NEW && !target)} onClick={() => void go()}>
            {sid === NEW ? 'Create the video' : 'Use the picture'}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {videos.isLoading ? (
          <Spinner />
        ) : (
          <Field label="Video">
            <Select
              value={sid}
              onChange={setSid}
              options={[...(videos.data ?? []).map((v) => ({ value: v.id, label: v.name })), { value: NEW, label: '+ A new video from this picture' }]}
            />
          </Field>
        )}
        {sid === NEW ? (
          <Field label="Name" hint={`A ${landscape ? 'landscape (1280×704)' : 'vertical (704×1280)'} video that starts from this picture. You can change its size later.`}>
            <Input autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Lighthouse at dusk" onKeyDown={(e) => e.key === 'Enter' && void go()} />
          </Field>
        ) : seq.isLoading ? (
          <Spinner />
        ) : (
          <>
            <Field label="Where" hint="Only segment 1 and segments that start a new shot begin from a picture.">
              <Select
                value={target?.id ?? ''}
                onChange={setSegId}
                options={shots.map((s) => ({ value: s.id, label: s.index === 0 ? 'Start image (segment 1)' : `New shot at segment ${s.index + 1}` }))}
              />
            </Field>
            {replaces && <div className="text-xs text-warning">This replaces the picture there now, so the segments that start from it will need generating again.</div>}
            <div className="text-xs text-faint">The picture is copied and cropped to the video&apos;s shape when it&apos;s generated.</div>
          </>
        )}
      </div>
    </Dialog>
  )
}

/** Use a picture as an existing character's picture, or add a new character with it. */
function UseOnCharacter({ img, onClose }: { img: ImageItem; onClose: () => void }) {
  const qc = useQueryClient()
  const cast = useQuery({ queryKey: ['characters'], queryFn: () => api.get<Character[]>('/characters') })
  const [cid, setCid] = useState('')
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!cid && cast.data) setCid(cast.data[0]?.id ?? NEW)
  }, [cid, cast.data])
  const current = cast.data?.find((c) => c.id === cid)

  const go = async (): Promise<void> => {
    setBusy(true)
    try {
      const body = cid === NEW ? { target: 'character', name, description } : { target: 'character', character_id: cid }
      const r = await api.post<{ message: string }>(`/images/${img.id}/use`, body)
      void qc.invalidateQueries({ queryKey: ['characters'] })
      void qc.invalidateQueries({ queryKey: ['sequence'] })
      toast.success(r.message)
      onClose()
    } catch (e) {
      toast.error('Could not use the picture', errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open
      onClose={onClose}
      title="Use as a character's picture"
      width={480}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={busy} disabled={!cid || (cid === NEW && !name.trim())} onClick={() => void go()}>
            {cid === NEW ? 'Add the character' : 'Use the picture'}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <div className="text-xs text-faint">Characters are shared by your videos and pictures and named as @Name in prompts; their picture keeps them looking the same from shot to shot.</div>
        {cast.isLoading ? (
          <Spinner />
        ) : (
          <Field label="Character">
            <Select value={cid} onChange={setCid} options={[...(cast.data ?? []).map((c) => ({ value: c.id, label: `@${c.name}` })), { value: NEW, label: '+ A new character' }]} />
          </Field>
        )}
        {cid === NEW ? (
          <>
            <Field label="Name">
              <Input autoFocus value={name} maxLength={40} onChange={(e) => setName(e.target.value)} placeholder="e.g. Mara" />
            </Field>
            <Field label="Look (optional)" hint="Added to video prompts where they're named.">
              <Input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="e.g. woman in her 30s, short red hair, green raincoat" />
            </Field>
          </>
        ) : (
          current?.image_url && <div className="text-xs text-warning">Replaces @{current.name}&apos;s picture. Shots that name them will draw them from the new one next time.</div>
        )}
      </div>
    </Dialog>
  )
}
