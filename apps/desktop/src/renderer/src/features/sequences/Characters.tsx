import { useRef, useState } from 'react'
import { api, errorMessage, fileUrl } from '../../api/client'
import { Icon } from '../../components/icons'
import { Button, ConfirmDialog, IconButton, Input, Section, Spinner } from '../../components/ui'
import { toast } from '../../stores/ui'
import type { Character } from './types'

const IMAGE_ACCEPT = '.png,.jpg,.jpeg,.webp'

/** The cast shared by every video: a name used as @Name, a look description and a reference picture. Every change
 * returns the new list; ``onChanged`` refreshes the video (prompts that name a character may now be out of date). */
export function Characters({ cast, onChanged }: { cast: Character[]; onChanged: () => void }) {
  const [name, setName] = useState('')
  const [adding, setAdding] = useState(false)
  const add = async (): Promise<void> => {
    if (!name.trim()) return
    setAdding(true)
    try {
      await api.post<Character[]>('/characters', { name })
      setName('')
      onChanged()
    } catch (e) {
      toast.error('Could not add the character', errorMessage(e))
    } finally {
      setAdding(false)
    }
  }
  return (
    <Section title="Characters">
      <div className="flex flex-col gap-3">
        <div className="text-xs text-faint">
          Shared by all your videos. Write <span className="mono text-muted">@Name</span> in a prompt: the segment&apos;s prompt gets their description, and a shot&apos;s picture uses their picture so they look the same from shot to shot.
        </div>
        {cast.map((c) => (
          <CharacterRow key={c.id} c={c} onChanged={onChanged} />
        ))}
        <div className="flex gap-2">
          <Input
            aria-label="New character name"
            placeholder="Name, e.g. Mara"
            value={name}
            maxLength={40}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && void add()}
            className="flex-1"
          />
          <Button size="sm" icon={<Icon.Plus size={12} />} loading={adding} disabled={!name.trim()} onClick={() => void add()}>
            Add a character
          </Button>
        </div>
      </div>
    </Section>
  )
}

function CharacterRow({ c, onChanged }: { c: Character; onChanged: () => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const base = `/characters/${c.id}`
  const run = async (fn: () => Promise<unknown>, what: string): Promise<void> => {
    try {
      await fn()
    } catch (e) {
      toast.error(what, errorMessage(e))
    }
    onChanged()
  }
  const upload = async (f: File): Promise<void> => {
    setBusy(true)
    const fd = new FormData()
    fd.append('file', f)
    await run(() => api.upload<Character[]>(`${base}/image`, fd), 'Could not use that picture')
    setBusy(false)
  }
  return (
    <div className="flex gap-3 items-start" role="group" aria-label={`Character ${c.name}`}>
      <button
        className="relative w-16 h-16 shrink-0 rounded-md overflow-hidden border border-dashed border-border hover:border-accent flex items-center justify-center bg-surface-2"
        aria-label={c.image_url ? `Replace the picture of ${c.name}` : `Add a picture of ${c.name}`}
        title="A clear picture of the character, ideally the face and clothes"
        onClick={() => input.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          const f = e.dataTransfer.files[0]
          if (f) void upload(f)
        }}
      >
        {busy ? <Spinner /> : c.image_url ? <img src={fileUrl(c.image_url)} alt={c.name} className="w-full h-full object-cover" /> : <Icon.Upload size={14} className="text-muted" />}
      </button>
      <input
        ref={input}
        type="file"
        accept={IMAGE_ACCEPT}
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0]
          if (f) void upload(f)
          e.target.value = ''
        }}
      />
      <div className="flex-1 min-w-0 flex flex-col gap-1.5">
        <div className="flex items-center gap-2">
          <span className="mono text-muted text-sm">@</span>
          <Input
            key={c.name}
            aria-label={`Name of ${c.name}`}
            defaultValue={c.name}
            maxLength={40}
            className="flex-1 h-7 text-sm font-medium"
            onBlur={(e) => {
              const v = e.target.value.trim()
              if (v && v !== c.name) void run(() => api.put<Character[]>(base, { name: v }), 'Could not rename')
              else e.target.value = c.name
            }}
          />
          <IconButton label={`Delete ${c.name}`} onClick={() => setConfirm(true)}>
            <Icon.Trash size={13} />
          </IconButton>
        </div>
        <Input
          key={c.description}
          aria-label={`Description of ${c.name}`}
          defaultValue={c.description}
          placeholder="Look, e.g. woman in her 30s, short red hair, green raincoat"
          className="h-7 text-xs"
          onBlur={(e) => e.target.value.trim() !== c.description && void run(() => api.put<Character[]>(base, { description: e.target.value }), 'Could not save the description')}
        />
        {!c.image_url && <span className="text-[11px] text-faint">No picture yet: shots describe {c.name} in words only.</span>}
      </div>
      <ConfirmDialog
        open={confirm}
        onClose={() => setConfirm(false)}
        title={`Delete ${c.name}?`}
        message={<>Prompts that name @{c.name} keep the name but lose the description and picture. Pictures and clips already made are kept.</>}
        onConfirm={() => void run(() => api.del<Character[]>(base), 'Could not delete')}
      />
    </div>
  )
}
