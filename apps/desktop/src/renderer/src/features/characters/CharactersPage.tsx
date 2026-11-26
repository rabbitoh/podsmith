import { useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { Icon } from '../../components/icons'
import { Button, ConfirmDialog, Dialog, Empty, IconButton, Input, Spinner, Textarea, cx } from '../../components/ui'
import { toast, useUi } from '../../stores/ui'
import { useImageForm } from '../images/store'
import type { ImageLibrary } from '../images/types'
import type { Character } from '../sequences/types'

const IMAGE_ACCEPT = '.png,.jpg,.jpeg,.webp'

export function useCharacters() {
  // always refetch on arrival: where a character is named changes on other pages without touching this query
  return useQuery({ queryKey: ['characters'], queryFn: () => api.get<Character[]>('/characters'), refetchOnMount: 'always' })
}

/** The cast shared by everything that makes pictures or video: named as @Name in video prompts, shot pictures and
 * the Images page. A character's picture keeps them looking the same wherever they appear. */
export default function CharactersPage() {
  const qc = useQueryClient()
  const cast = useCharacters()
  const [name, setName] = useState('')
  const [adding, setAdding] = useState(false)
  const [search, setSearch] = useState('')
  const all = cast.data ?? []
  const shown = search.trim() ? all.filter((c) => `${c.name} ${c.description}`.toLowerCase().includes(search.trim().toLowerCase())) : all

  const add = async (): Promise<void> => {
    if (!name.trim()) return
    setAdding(true)
    try {
      qc.setQueryData(['characters'], await api.post<Character[]>('/characters', { name }))
      setName('')
    } catch (e) {
      toast.error('Could not add the character', errorMessage(e))
    } finally {
      setAdding(false)
    }
  }

  return (
    <div className="flex-1 min-h-0 overflow-auto">
      <div className="max-w-6xl mx-auto px-6 py-6 flex flex-col gap-5">
        <div className="flex items-start gap-3">
          <div className="flex-1">
            <h1 className="text-lg font-semibold">Characters</h1>
            <div className="text-sm text-muted">
              Write <span className="mono">@Name</span> in any video prompt, shot picture or Images prompt. Video prompts get the character&apos;s description, and pictures are drawn from their picture, so they look the same everywhere.
            </div>
          </div>
          <Button variant="ghost" icon={<Icon.Folder size={14} />} title="Each character's picture is in a folder in here, named by its ID" onClick={() => void window.podsmith.openFolder(['characters'])}>
            Open characters folder
          </Button>
        </div>
        <div className="flex gap-2">
          <Input
            aria-label="New character name"
            placeholder="Name, e.g. Mara"
            value={name}
            maxLength={40}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && void add()}
            className="w-72"
          />
          <Button variant="primary" icon={<Icon.Plus size={14} />} loading={adding} disabled={!name.trim()} onClick={() => void add()}>
            Add a character
          </Button>
          <div className="flex-1" />
          {all.length > 6 && (
            <div className="relative">
              <Icon.Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-faint" />
              <Input aria-label="Find a character" placeholder="Find" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-8 w-56" />
            </div>
          )}
        </div>
        {cast.isLoading && <Spinner />}
        {cast.data && all.length === 0 && (
          <Empty icon={<Icon.Person size={40} />} title="No characters yet">
            Add someone who appears in your videos or pictures, describe how they look, and give them a picture: upload one, choose one from Images, or make one there.
          </Empty>
        )}
        <div className="grid gap-4" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))' }}>
          {shown.map((c) => (
            <CharacterCard key={c.id} c={c} />
          ))}
        </div>
        {all.length > 0 && shown.length === 0 && <div className="text-sm text-muted">No character matches “{search}”.</div>}
      </div>
    </div>
  )
}

function CharacterCard({ c }: { c: Character }) {
  const qc = useQueryClient()
  const navigate = useUi((s) => s.navigate)
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [picking, setPicking] = useState(false)
  const [dropping, setDropping] = useState(false)
  const base = `/characters/${c.id}`
  const run = async (fn: () => Promise<Character[] | unknown>, what: string): Promise<void> => {
    setBusy(true)
    try {
      const r = await fn()
      if (Array.isArray(r)) qc.setQueryData(['characters'], r)
      else void qc.invalidateQueries({ queryKey: ['characters'] })
      void qc.invalidateQueries({ queryKey: ['sequence'] }) // a rename or new description changes video prompts
    } catch (e) {
      toast.error(what, errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const upload = (f: File): void => {
    const fd = new FormData()
    fd.append('file', f)
    void run(() => api.upload<Character[]>(`${base}/image`, fd), 'Could not use that picture')
  }
  const used = c.used_in
  return (
    <div className="rounded-lg border border-border bg-surface overflow-hidden flex flex-col" role="group" aria-label={`Character ${c.name}`}>
      <div
        className={cx('relative aspect-[4/5] bg-surface-2 flex items-center justify-center group', dropping && 'outline outline-2 -outline-offset-2 outline-accent')}
        onDragOver={(e) => {
          e.preventDefault()
          setDropping(true)
        }}
        onDragLeave={() => setDropping(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDropping(false)
          const f = e.dataTransfer.files[0]
          if (f) upload(f)
        }}
      >
        {c.image_url ? (
          <img src={fileUrl(c.image_url)} alt={c.name} className="w-full h-full object-cover" />
        ) : (
          <div className="flex flex-col items-center gap-2 text-faint text-xs text-center px-6">
            <Icon.Person size={36} />
            No picture yet: they&apos;re described in words only. Drop a picture here.
          </div>
        )}
        {busy && (
          <div className="absolute inset-0 bg-black/40 flex items-center justify-center">
            <Spinner />
          </div>
        )}
        {c.image_url && (
          <div className="absolute top-2 right-2 opacity-0 group-hover:opacity-100 focus-within:opacity-100">
            <IconButton label={`Remove ${c.name}'s picture`} className="bg-black/60 text-white hover:bg-black/80" onClick={() => void run(() => api.del<Character[]>(`${base}/image`), 'Could not remove the picture')}>
              <Icon.X size={13} />
            </IconButton>
          </div>
        )}
      </div>
      <input
        ref={input}
        type="file"
        accept={IMAGE_ACCEPT}
        className="hidden"
        aria-label={`Picture file for ${c.name}`}
        onChange={(e) => {
          const f = e.target.files?.[0]
          if (f) upload(f)
          e.target.value = ''
        }}
      />
      <div className="flex gap-1 p-2 border-b border-border">
        <Button size="sm" variant="ghost" icon={<Icon.Upload size={12} />} onClick={() => input.current?.click()} title="A clear picture of the character, ideally the face and clothes">
          Upload
        </Button>
        <Button size="sm" variant="ghost" icon={<Icon.Image size={12} />} onClick={() => setPicking(true)}>
          From Images
        </Button>
        <Button
          size="sm"
          variant="ghost"
          icon={<Icon.Sparkle size={12} />}
          title="Open Images with a portrait prompt for this character"
          onClick={() => {
            useImageForm.getState().set({
              prompt: `A clear portrait of @${c.name}, from the waist up, facing the camera, even soft light, plain light grey background`,
              shape: '3:4',
              count: Math.max(useImageForm.getState().count, 2)
            })
            navigate({ name: 'images' })
            toast.info(
              'Portrait prompt filled in',
              `${c.description.trim() ? '' : `${c.name} has no description yet, so add how they look to the prompt. `}When you like a picture, open it and choose “As a character's picture”.`
            )
          }}
        >
          Make one
        </Button>
      </div>
      <div className="p-3 flex flex-col gap-2">
        <div className="flex items-center gap-1.5">
          <span className="mono text-muted">@</span>
          <Input
            key={c.name}
            aria-label={`Name of ${c.name}`}
            defaultValue={c.name}
            maxLength={40}
            className="flex-1 h-8 font-medium"
            onBlur={(e) => {
              const v = e.target.value.trim()
              if (v && v !== c.name) void run(() => api.put<Character[]>(base, { name: v }), 'Could not rename')
              else e.target.value = c.name
            }}
            onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
          />
          <IconButton label={`Copy @${c.name}`} onClick={() => void navigator.clipboard.writeText(`@${c.name}`).then(() => toast.success(`@${c.name} copied`))}>
            <Icon.Copy size={13} />
          </IconButton>
          <IconButton label={`Delete ${c.name}`} onClick={() => setConfirm(true)}>
            <Icon.Trash size={13} />
          </IconButton>
        </div>
        <Textarea
          key={c.description}
          aria-label={`Description of ${c.name}`}
          defaultValue={c.description}
          rows={2}
          placeholder="Look, e.g. woman in her 30s, short red hair, green raincoat"
          className="text-xs"
          onBlur={(e) => e.target.value.trim() !== c.description && void run(() => api.put<Character[]>(base, { description: e.target.value }), 'Could not save the description')}
        />
        {used && (used.videos.length > 0 || used.pictures > 0) ? (
          <div className="text-[11px] text-muted flex flex-wrap items-center gap-1">
            {used.videos.length > 0 && <span>In</span>}
            {used.videos.map((v) => (
              <button key={v.id} className="underline decoration-dotted hover:text-text" onClick={() => navigate({ name: 'sequence', id: v.id })}>
                {v.name}
              </button>
            ))}
            {used.pictures > 0 && (
              <span>
                {used.videos.length > 0 ? '· ' : ''}named in {used.pictures} picture{used.pictures === 1 ? '' : 's'}
              </span>
            )}
          </div>
        ) : (
          <div className="text-[11px] text-faint">Not named anywhere yet.</div>
        )}
      </div>
      <ConfirmDialog
        open={confirm}
        onClose={() => setConfirm(false)}
        title={`Delete ${c.name}?`}
        message={<>Prompts that name @{c.name} keep the name but lose the description and picture. Pictures and clips already made are kept.</>}
        onConfirm={() => void run(() => api.del<Character[]>(base), 'Could not delete')}
      />
      {picking && <FromImages c={c} onClose={() => setPicking(false)} onPicked={(fn) => void run(fn, 'Could not use that picture')} />}
    </div>
  )
}

/** Pick a picture from the Images library for a character. */
function FromImages({ c, onClose, onPicked }: { c: Character; onClose: () => void; onPicked: (fn: () => Promise<unknown>) => void }) {
  const navigate = useUi((s) => s.navigate)
  const lib = useQuery({ queryKey: ['images'], queryFn: () => api.get<ImageLibrary>('/images') })
  const images = lib.data?.images ?? []
  return (
    <Dialog open onClose={onClose} title={`A picture of @${c.name} from Images`} width={720}>
      {lib.isLoading ? (
        <Spinner />
      ) : images.length === 0 ? (
        <div className="flex flex-col items-start gap-3 text-sm text-muted">
          Your Images library is empty.
          <Button
            icon={<Icon.Image size={13} />}
            onClick={() => {
              onClose()
              navigate({ name: 'images' })
            }}
          >
            Go to Images
          </Button>
        </div>
      ) : (
        <div className="grid gap-2 max-h-[60vh] overflow-auto" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(120px, 1fr))' }}>
          {images.map((img) => (
            <button
              key={img.id}
              className="aspect-square rounded-md overflow-hidden border-2 border-transparent hover:border-accent"
              aria-label={`Use ${img.prompt || img.name}`}
              title={img.prompt || img.name}
              onClick={() => {
                onClose()
                onPicked(() => api.post(`/images/${img.id}/use`, { target: 'character', character_id: c.id }))
              }}
            >
              <img src={fileUrl(img.url)} alt="" loading="lazy" className="w-full h-full object-cover" />
            </button>
          ))}
        </div>
      )}
    </Dialog>
  )
}
