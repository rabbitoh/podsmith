import { useMemo, useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { useVoices } from '../../api/hooks'
import { useEngines } from '../../api/queries'
import type { Voice } from '../../api/types'
import { Icon } from '../../components/icons'
import { Badge, Button, Chip, Empty, IconButton, Input, Spinner, cx } from '../../components/ui'
import { usePlayback } from '../../stores/playback'
import { toast, useUi } from '../../stores/ui'
import { VoiceDrawer } from './VoiceDrawer'

export const ACCENTS: { value: string; label: string }[] = [
  { value: 'en-AU', label: 'Australian' },
  { value: 'en-GB', label: 'British' },
  { value: 'en-US', label: 'American' },
  { value: 'en-NZ', label: 'New Zealand' },
  { value: 'en-IE', label: 'Irish' },
  { value: 'en-ZA', label: 'South African' },
  { value: 'en-CA', label: 'Canadian' },
  { value: 'en-IN', label: 'Indian' },
  { value: 'en', label: 'Other English' }
]

export function accentLabel(a: string | null): string | null {
  return a ? (ACCENTS.find((x) => x.value === a)?.label ?? a) : null
}

export default function VoiceLibrary() {
  const voices = useVoices()
  const engines = useEngines()
  const navigate = useUi((s) => s.navigate)
  const qc = useQueryClient()
  const [q, setQ] = useState('')
  const [kind, setKind] = useState<'all' | 'cloned' | 'designed'>('all')
  const [accent, setAccent] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const importVoice = useMutation({
    mutationFn: (f: File) => {
      const fd = new FormData()
      fd.append('file', f)
      return api.upload<{ voice: Voice }>('/voices/import', fd)
    },
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: ['voices'] })
      toast.success(`Imported “${r.voice.name}”`)
    },
    onError: (e) => toast.error('Import failed', errorMessage(e))
  })

  const list = useMemo(() => {
    const ql = q.trim().toLowerCase()
    return (voices.data ?? []).filter(
      (v) =>
        (kind === 'all' || v.kind === kind) &&
        (!accent || v.accent === accent) &&
        (!ql || v.name.toLowerCase().includes(ql) || (v.description ?? '').toLowerCase().includes(ql) || v.tags.some((t) => t.toLowerCase().includes(ql)))
    )
  }, [voices.data, q, kind, accent])

  const hasTts = (engines.data ?? []).some((e) => e.kind === 'tts' && (e.status === 'available' || e.status === 'running'))

  return (
    <div className="flex-1 min-h-0 flex">
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="px-6 pt-5 pb-4 border-b border-border flex flex-col gap-3">
          <div className="flex items-center gap-3">
            <h1 className="text-lg font-semibold flex-1">Voice Library</h1>
            <Button icon={<Icon.Upload size={14} />} onClick={() => fileRef.current?.click()} loading={importVoice.isPending}>
              Import
            </Button>
            <Button icon={<Icon.Sparkle size={14} />} onClick={() => navigate({ name: 'voice-design' })}>
              Design from description
            </Button>
            <Button variant="primary" icon={<Icon.Mic size={14} />} onClick={() => navigate({ name: 'voice-clone' })}>
              Clone a voice
            </Button>
            <input
              ref={fileRef}
              type="file"
              accept=".podsmith-voice,.zip"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) importVoice.mutate(f)
                e.target.value = ''
              }}
            />
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <div className="relative">
              <Icon.Search size={14} className="absolute left-2.5 top-2 text-faint" />
              <Input placeholder="Search voices…" value={q} onChange={(e) => setQ(e.target.value)} className="pl-8 w-64" aria-label="Search voices" />
            </div>
            <Chip active={kind === 'all'} onClick={() => setKind('all')}>
              All
            </Chip>
            <Chip active={kind === 'cloned'} onClick={() => setKind('cloned')}>
              Cloned
            </Chip>
            <Chip active={kind === 'designed'} onClick={() => setKind('designed')}>
              Designed
            </Chip>
            <span className="w-px h-5 bg-border mx-1" />
            {ACCENTS.slice(0, 4).map((a) => (
              <Chip key={a.value} active={accent === a.value} onClick={() => setAccent(accent === a.value ? null : a.value)}>
                {a.label}
              </Chip>
            ))}
          </div>
          {!hasTts && engines.data && (
            <div className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm flex items-center gap-3">
              <Icon.Alert className="text-warning" />
              <span className="flex-1">No speech engine is installed yet. Install Qwen3-TTS (and Tools for cleanup) to clone and design voices.</span>
              <Button size="sm" onClick={() => navigate({ name: 'settings', tab: 'engines' })}>
                Open Engines
              </Button>
            </div>
          )}
        </header>
        <div className="flex-1 overflow-auto p-6">
          {voices.isLoading && <Spinner />}
          {voices.data && voices.data.length === 0 && (
            <Empty
              icon={<Icon.Voices size={40} />}
              title="No voices yet"
              action={
                <div className="flex gap-2">
                  <Button variant="primary" icon={<Icon.Mic size={14} />} onClick={() => navigate({ name: 'voice-clone' })}>
                    Clone a voice
                  </Button>
                  <Button icon={<Icon.Sparkle size={14} />} onClick={() => navigate({ name: 'voice-design' })}>
                    Design one
                  </Button>
                </div>
              }
            >
              Clone a voice from a recording or upload, or design a brand-new voice by describing it.
            </Empty>
          )}
          <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))' }}>
            {list.map((v) => (
              <VoiceCard key={v.id} voice={v} selected={selected === v.id} onSelect={() => setSelected(v.id)} />
            ))}
          </div>
        </div>
      </div>
      {selected && <VoiceDrawer id={selected} onClose={() => setSelected(null)} />}
    </div>
  )
}

export function VoiceCard({ voice, selected, onSelect }: { voice: Voice; selected?: boolean; onSelect?: () => void }) {
  const play = usePlayback((s) => s.play)
  const playing = usePlayback((s) => s.playingKey) === `voice-${voice.id}`
  const url = voice.preview_url ?? voice.anchor_url
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={onSelect}
      onKeyDown={(e) => e.key === 'Enter' && onSelect?.()}
      className={cx(
        'rounded-lg border bg-surface p-3.5 flex flex-col gap-2.5 cursor-pointer transition-colors',
        selected ? 'border-accent' : 'border-border hover:border-[#3a4252]'
      )}
    >
      <div className="flex items-start gap-3">
        <IconButton
          label={playing ? `Stop ${voice.name}` : `Play ${voice.name}`}
          className="h-9 w-9 rounded-full bg-surface-3 shrink-0"
          active={playing}
          onClick={(e) => {
            e.stopPropagation()
            play(`voice-${voice.id}`, fileUrl(url))
          }}
        >
          {playing ? <Icon.Stop size={14} /> : <Icon.Play size={14} />}
        </IconButton>
        <div className="min-w-0 flex-1">
          <div className="font-semibold truncate">{voice.name}</div>
          <div className="text-xs text-muted truncate">{voice.description || voice.anchor_transcript || '—'}</div>
        </div>
      </div>
      <div className="flex gap-1.5 flex-wrap">
        <Badge tone={voice.kind === 'cloned' ? 'info' : 'accent'}>{voice.kind === 'cloned' ? 'Cloned' : 'Designed'}</Badge>
        {voice.accent && <Badge>{accentLabel(voice.accent)}</Badge>}
        <Badge>{voice.default_engine}</Badge>
        {voice.tags.slice(0, 3).map((t) => (
          <Badge key={t}>#{t}</Badge>
        ))}
      </div>
    </div>
  )
}
