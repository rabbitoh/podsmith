import { fileUrl } from '../../api/client'
import { Icon } from '../../components/icons'
import { Button } from '../../components/ui'
import { useUi } from '../../stores/ui'
import type { Character } from '../sequences/types'

/** A one-line reminder of who can be named as @Name, with a way to the Characters page where they're managed. */
export function CastStrip({ cast }: { cast: Character[] }) {
  const navigate = useUi((s) => s.navigate)
  return (
    <div className="rounded-lg border border-border bg-surface px-4 py-2.5 flex items-center gap-3" role="group" aria-label="Characters">
      <Icon.Person size={15} className="text-muted shrink-0" />
      {cast.length === 0 ? (
        <span className="text-xs text-faint flex-1">
          No characters yet. Add people on the Characters page, then name them as <span className="mono">@Name</span> in prompts.
        </span>
      ) : (
        <div className="flex-1 min-w-0 flex items-center gap-2 overflow-hidden" title="Name them as @Name in a prompt">
          {cast.map((c) => (
            <span key={c.id} className="flex items-center gap-1.5 shrink-0 text-xs" title={c.description || undefined}>
              <span className="w-6 h-6 rounded-full overflow-hidden bg-surface-2 border border-border flex items-center justify-center">
                {c.image_url ? <img src={fileUrl(c.image_url)} alt="" className="w-full h-full object-cover" /> : <Icon.Person size={11} className="text-faint" />}
              </span>
              <span className="mono text-muted">@{c.name}</span>
            </span>
          ))}
        </div>
      )}
      <Button size="sm" variant="ghost" onClick={() => navigate({ name: 'characters' })}>
        {cast.length ? 'Manage' : 'Add characters'}
      </Button>
    </div>
  )
}
