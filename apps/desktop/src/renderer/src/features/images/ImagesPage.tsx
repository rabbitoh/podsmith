import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { jobError } from '../../api/queries'
import type { Job } from '../../api/types'
import { Icon } from '../../components/icons'
import { Badge, Button, Chip, cx, Dialog, Empty, Field, IconButton, Input, Progress, Select, Spinner, Textarea } from '../../components/ui'
import { toast } from '../../stores/ui'
import { mentions, type Character } from '../sequences/types'
import { ImageViewer } from './ImageViewer'
import { formSize, useImageForm } from './store'
import { MODEL_NOTES, SCALES, SHAPES, snapSide, type ImageItem, type ImageJob, type ImageLibrary, type ImageModel, type ModelStatus } from './types'

const IMAGE_ACCEPT = '.png,.jpg,.jpeg,.webp'
type Filter = 'all' | 'qwen' | 'noctq' | 'imported'

export function useImageLibrary() {
  return useQuery({
    queryKey: ['images'],
    queryFn: () => api.get<ImageLibrary>('/images'),
    refetchInterval: (q) => (q.state.data?.jobs.length ? 1500 : false)
  })
}

/** Import picture files into the library; returns the new pictures. */
export async function importFiles(files: File[]): Promise<ImageItem[]> {
  const out: ImageItem[] = []
  for (const f of files) {
    const fd = new FormData()
    fd.append('file', f)
    try {
      out.push((await api.upload<{ image: ImageItem }>('/images/import', fd)).image)
    } catch (e) {
      toast.error(`Could not import ${f.name}`, errorMessage(e))
    }
  }
  return out
}

/** Make pictures with Qwen Image 2.1 or NoctQ V4 (in ComfyUI), keep them in a library, and use them in videos and on
 * characters. Separate from the Videos page, which keeps its own picture making. */
export default function ImagesPage() {
  const qc = useQueryClient()
  const lib = useImageLibrary()
  const models = useQuery({
    queryKey: ['images', 'models'],
    queryFn: () => api.get<ModelStatus>('/images/models'),
    refetchInterval: (q) => (q.state.data?.reachable ? 60000 : 10000)
  })
  const [filter, setFilter] = useState<Filter>('all')
  const [viewing, setViewing] = useState<string | null>(null)
  const [dropping, setDropping] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)
  const watched = useRef<string[]>([])

  // when a job ends, say so if it failed (e.g. ComfyUI not running, or a model missing)
  const jobIds = lib.data ? lib.data.jobs.map((j) => j.id).join(',') : null
  useEffect(() => {
    if (jobIds === null) return
    const now = jobIds ? jobIds.split(',') : []
    const ended = watched.current.filter((j) => !now.includes(j))
    watched.current = now
    for (const jid of ended) {
      void api.get<Job>(`/jobs/${jid}`).then((j) => {
        if (j.status === 'failed') toast.error('The pictures were not made', jobError(j))
      })
    }
    if (ended.length) void qc.invalidateQueries({ queryKey: ['images'] })
  }, [jobIds, qc])

  const doImport = async (files: File[]): Promise<void> => {
    if (!files.length) return
    const added = await importFiles(files)
    if (added.length) toast.success(added.length === 1 ? 'Picture added' : `${added.length} pictures added`)
    void qc.invalidateQueries({ queryKey: ['images'] })
  }

  const all = lib.data?.images ?? []
  const shown = all.filter((i) => (filter === 'all' ? true : filter === 'imported' ? i.source === 'imported' : i.source === 'generated' && i.model === filter))
  const counts: Record<Filter, number> = {
    all: all.length,
    qwen: all.filter((i) => i.source === 'generated' && i.model === 'qwen').length,
    noctq: all.filter((i) => i.source === 'generated' && i.model === 'noctq').length,
    imported: all.filter((i) => i.source === 'imported').length
  }

  return (
    <div className="flex-1 min-h-0 flex">
      <aside className="w-[380px] shrink-0 border-r border-border bg-surface overflow-auto">
        {lib.data ? <CreatePanel lib={lib.data} status={models.data} /> : <div className="p-6"><Spinner /></div>}
      </aside>
      <div
        className={cx('flex-1 min-w-0 overflow-auto', dropping && 'outline outline-2 -outline-offset-4 outline-accent')}
        onDragOver={(e) => {
          if (![...e.dataTransfer.types].includes('Files')) return
          e.preventDefault()
          setDropping(true)
        }}
        onDragLeave={() => setDropping(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDropping(false)
          void doImport([...e.dataTransfer.files])
        }}
      >
        <div className="px-6 py-6 flex flex-col gap-4">
          <div className="flex items-center gap-3">
            <div className="flex-1">
              <h1 className="text-lg font-semibold">Images</h1>
              <div className="text-sm text-muted">Pictures you make here stay in your library. Save them anywhere, or use one as a video&apos;s start image, a shot&apos;s picture or a character&apos;s picture.</div>
            </div>
            <Button variant="ghost" icon={<Icon.Folder size={14} />} title="Every picture in your library, as PNG files" onClick={() => void window.podsmith.openFolder(['images'])}>
              Open images folder
            </Button>
            <Button icon={<Icon.Upload size={14} />} onClick={() => fileInput.current?.click()} title="Add your own pictures, e.g. to edit them or use them as references">
              Import
            </Button>
            <input
              ref={fileInput}
              type="file"
              accept={IMAGE_ACCEPT}
              multiple
              className="hidden"
              onChange={(e) => {
                void doImport([...(e.target.files ?? [])])
                e.target.value = ''
              }}
            />
          </div>
          {all.length > 0 && (
            <div className="flex gap-1.5 flex-wrap" role="group" aria-label="Show">
              {(
                [
                  ['all', 'All'],
                  ['qwen', 'Qwen Image 2.1'],
                  ['noctq', 'NoctQ V4'],
                  ['imported', 'Imported']
                ] as const
              ).map(([k, label]) => (
                <Chip key={k} active={filter === k} onClick={() => setFilter(k)}>
                  {label} · {counts[k]}
                </Chip>
              ))}
            </div>
          )}
          {lib.isLoading && <Spinner />}
          {lib.data && all.length === 0 && lib.data.jobs.length === 0 && (
            <Empty icon={<Icon.Image size={40} />} title="No pictures yet">
              Describe a picture on the left, pick Qwen Image 2.1 or NoctQ V4, and press Make. You can also drop your own pictures here to edit them or use them as references.
            </Empty>
          )}
          <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))' }}>
            {lib.data?.jobs.map((j) => <JobTiles key={j.id} job={j} models={lib.data.models} />)}
            {shown.map((img) => (
              <button
                key={img.id}
                onClick={() => setViewing(img.id)}
                className="group relative aspect-square rounded-lg overflow-hidden border border-border bg-surface-2 hover:border-accent text-left"
                aria-label={`Open picture: ${img.prompt || img.name}`}
              >
                <img src={fileUrl(img.url)} alt="" loading="lazy" className="w-full h-full object-cover" />
                <div className="absolute inset-x-0 bottom-0 p-2 bg-gradient-to-t from-black/80 to-transparent opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100 transition-opacity">
                  <div className="text-[11px] text-white line-clamp-2">{img.source === 'imported' ? img.name : img.prompt}</div>
                  <div className="text-[10px] text-white/70 mt-0.5">
                    {img.source === 'imported' ? 'Imported' : img.model_label} · {img.width}×{img.height}
                  </div>
                </div>
              </button>
            ))}
          </div>
          {all.length > 0 && shown.length === 0 && <div className="text-sm text-muted">Nothing here with this filter.</div>}
        </div>
      </div>
      {viewing && lib.data && (
        <ImageViewer
          id={viewing}
          list={shown.some((i) => i.id === viewing) ? shown : all}
          lib={lib.data}
          onNavigate={setViewing}
          onClose={() => setViewing(null)}
        />
      )}
    </div>
  )
}

/** Placeholders for pictures a job is making: one tile per picture, with its progress. */
function JobTiles({ job, models }: { job: ImageJob; models: ImageModel[] }) {
  const label = models.find((m) => m.key === job.model)?.label ?? job.model
  const [stopping, setStopping] = useState(false)
  return (
    <>
      {Array.from({ length: job.count || 1 }, (_, k) => (
        <div key={k} className="relative aspect-square rounded-lg border border-dashed border-border bg-surface-2 flex flex-col items-center justify-center gap-2 p-3 text-center">
          {job.status === 'running' ? <Spinner /> : <Icon.Image size={20} className="text-faint" />}
          <div className="text-xs text-muted">{job.status === 'running' ? (job.message ?? `${label}: starting…`) : `${label}: waiting its turn`}</div>
          <div className="text-[11px] text-faint line-clamp-2">{job.prompt}</div>
          {job.status === 'running' && <Progress value={job.progress} className="w-3/4" />}
          {k === 0 && (
            <div className="absolute top-1 right-1">
              <IconButton
                label="Stop making these pictures"
                disabled={stopping}
                onClick={async () => {
                  setStopping(true)
                  try {
                    await api.post(`/jobs/${job.id}/cancel`)
                  } catch (e) {
                    toast.error('Could not stop', errorMessage(e))
                    setStopping(false)
                  }
                }}
              >
                <Icon.X size={13} />
              </IconButton>
            </div>
          )}
        </div>
      ))}
    </>
  )
}

function CreatePanel({ lib, status }: { lib: ImageLibrary; status: ModelStatus | undefined }) {
  const qc = useQueryClient()
  const f = useImageForm()
  const cast = useQuery({ queryKey: ['characters'], queryFn: () => api.get<Character[]>('/characters') })
  const [more, setMore] = useState(f.steps !== 25 || f.cfg !== 1 || Boolean(f.negative))
  const [picking, setPicking] = useState(false)
  const [busy, setBusy] = useState(false)
  const lim = lib.limits
  const size = formSize(f)
  const tooBig = size.width * size.height > lim.max_pixels
  const byId = new Map(lib.images.map((i) => [i.id, i]))
  const refs = f.refs.filter((r) => byId.has(r))
  const named = mentions(f.prompt, cast.data ?? [])
  const charPics = named.named.filter((c) => c.image_url)
  const totalRefs = refs.length + charPics.length
  const model = status?.models.find((m) => m.key === f.model)
  const reachable = status?.reachable

  useEffect(() => {
    // pictures removed from the library drop out of the references
    if (refs.length !== f.refs.length) f.set({ refs })
  }, [refs.length, f.refs.length]) // eslint-disable-line react-hooks/exhaustive-deps

  const make = async (): Promise<void> => {
    if (!f.prompt.trim() || busy) return
    setBusy(true)
    try {
      const body = {
        prompt: f.prompt,
        model: f.model,
        ...size,
        count: f.count,
        seed: f.seed.trim() === '' ? null : Number(f.seed),
        steps: f.steps,
        cfg: f.cfg,
        negative: f.negative,
        refs
      }
      qc.setQueryData(['images'], await api.post<ImageLibrary & { job_id: string }>('/images/generate', body))
    } catch (e) {
      toast.error('Could not start', errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="p-4 flex flex-col gap-4">
      <div className="text-xs font-semibold uppercase tracking-wide text-muted">Make a picture</div>
      {status && !reachable && (
        <div className="rounded-md border border-warning/40 bg-warning/10 p-2.5 text-xs text-muted flex gap-2">
          <Icon.Alert size={14} className="text-warning shrink-0 mt-0.5" />
          <span>
            ComfyUI isn&apos;t answering at <span className="mono">{status.comfy_url}</span>. Start it before making pictures (the address is set on the Videos page).
          </span>
        </div>
      )}

      <div className="flex flex-col gap-1.5">
        <span className="text-xs text-muted">Model</span>
        <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label="Model">
          {lib.models.map((m) => {
            const st = status?.models.find((x) => x.key === m.key)
            const active = f.model === m.key
            return (
              <button
                key={m.key}
                role="radio"
                aria-checked={active}
                onClick={() => f.set({ model: m.key })}
                title={m.file}
                className={cx(
                  'rounded-md border p-2.5 text-left flex flex-col gap-0.5',
                  active ? 'border-accent bg-accent/10' : 'border-border bg-surface-2 hover:border-[#3a4252]'
                )}
              >
                <span className={cx('text-sm font-medium', active && 'text-accent')}>{m.label}</span>
                <span className="text-[11px] text-faint">{MODEL_NOTES[m.key] ?? m.file}</span>
                {st?.available === false && <span className="text-[11px] text-warning">Not found in ComfyUI</span>}
              </button>
            )
          })}
        </div>
        {model?.available === false && (
          <span className="text-[11px] text-warning">
            ComfyUI doesn&apos;t list <span className="mono">{model.file}</span>. Put it in ComfyUI&apos;s models/diffusion_models folder and restart ComfyUI.
          </span>
        )}
      </div>

      <Field label="Prompt">
        <Textarea
          aria-label="Prompt"
          rows={6}
          value={f.prompt}
          maxLength={8000}
          placeholder="Describe the picture: subject, setting, light, style, framing. E.g. A lighthouse on a rocky point at dusk, waves breaking, warm lamp glow, painterly"
          onChange={(e) => f.set({ prompt: e.target.value })}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void make()
          }}
        />
      </Field>
      {(named.named.length > 0 || named.unknown.length > 0) && (
        <div className="text-[11px] flex flex-wrap gap-x-3 gap-y-0.5 -mt-2">
          {charPics.length > 0 && <span className="text-muted">Drawn from their pictures: {charPics.map((c) => c.name).join(', ')}</span>}
          {named.named.some((c) => !c.image_url) && (
            <span className="text-faint">
              Described in words: {named.named.filter((c) => !c.image_url).map((c) => c.name).join(', ')}
            </span>
          )}
          {named.unknown.length > 0 && <span className="text-warning">{named.unknown.map((u) => `@${u}`).join(', ')}: not a character (add characters on a video&apos;s page)</span>}
        </div>
      )}

      <div className="flex flex-col gap-1.5">
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted flex-1">Reference pictures (optional)</span>
          <span className="text-[11px] text-faint">
            {totalRefs}/{lim.refs}
          </span>
        </div>
        <div className="flex gap-2 flex-wrap">
          {refs.map((r, k) => {
            const img = byId.get(r)!
            return (
              <div key={r} className="relative w-16 h-16 rounded-md overflow-hidden border border-border group">
                <img src={fileUrl(img.url)} alt="" className="w-full h-full object-cover" />
                <span className="absolute bottom-0 inset-x-0 text-[10px] mono text-center bg-black/70 text-white">&lt;image{k + 1}&gt;</span>
                <button
                  className="absolute top-0.5 right-0.5 h-5 w-5 rounded bg-black/70 text-white flex items-center justify-center opacity-0 group-hover:opacity-100 focus:opacity-100"
                  aria-label={`Remove reference ${k + 1}`}
                  onClick={() => f.removeRef(r)}
                >
                  <Icon.X size={11} />
                </button>
              </div>
            )
          })}
          {totalRefs < lim.refs && (
            <button
              className="w-16 h-16 rounded-md border border-dashed border-border hover:border-accent flex flex-col items-center justify-center gap-0.5 text-muted text-[10px]"
              onClick={() => setPicking(true)}
              aria-label="Add a reference picture"
            >
              <Icon.Plus size={14} />
              Add
            </button>
          )}
        </div>
        <span className="text-[11px] text-faint">
          {refs.length > 0
            ? `Name them in the prompt as ${refs.map((_, k) => `<image${k + 1}>`).join(', ')}, e.g. "the woman from <image1> in the room from <image2>". With one picture you can just say what to change.`
            : 'To edit a picture or combine several, add them here. Characters named as @Name with a picture are added for you.'}
        </span>
      </div>

      <div className="flex flex-col gap-1.5">
        <span className="text-xs text-muted">Shape</span>
        <div className="flex gap-1.5 flex-wrap">
          {SHAPES.map((s) => (
            <Chip key={s.key} active={f.shape === s.key} onClick={() => f.set({ shape: s.key })}>
              {s.label}
            </Chip>
          ))}
          <Chip
            active={f.shape === 'custom'}
            onClick={() => f.set({ shape: 'custom', ...(f.shape === 'custom' ? {} : formSize(f)) })}
          >
            Custom
          </Chip>
        </div>
      </div>
      {f.shape === 'custom' ? (
        <div className="flex gap-2 items-end">
          <Field label="Width" className="flex-1">
            <Input
              type="number"
              step={32}
              min={lim.min_side}
              max={lim.max_side}
              key={`w${f.width}`}
              defaultValue={f.width}
              onBlur={(e) => f.set({ width: snapSide(Number(e.target.value), lim.min_side, lim.max_side) })}
            />
          </Field>
          <span className="pb-2 text-muted">×</span>
          <Field label="Height" className="flex-1">
            <Input
              type="number"
              step={32}
              min={lim.min_side}
              max={lim.max_side}
              key={`h${f.height}`}
              defaultValue={f.height}
              onBlur={(e) => f.set({ height: snapSide(Number(e.target.value), lim.min_side, lim.max_side) })}
            />
          </Field>
        </div>
      ) : (
        <Field label="Size" hint={`${size.width} × ${size.height} pixels`}>
          <Select value={f.scale} onChange={(v) => f.set({ scale: v as typeof f.scale })} options={SCALES.map((s) => ({ value: s.value, label: s.label }))} />
        </Field>
      )}
      {f.shape === 'custom' && (
        <span className={cx('text-[11px] -mt-2', tooBig ? 'text-danger' : 'text-faint')}>
          {tooBig ? `Too big: at most ${(lim.max_pixels / 1e6).toFixed(1)} million pixels, e.g. 2048 × 2048.` : `Multiples of 32, ${lim.min_side}–${lim.max_side}. Qwen Image works best near 1–2 million pixels.`}
        </span>
      )}

      <div className="flex gap-3 items-end">
        <div className="flex flex-col gap-1.5">
          <span className="text-xs text-muted">Pictures</span>
          <div className="flex gap-1.5" role="radiogroup" aria-label="How many pictures">
            {Array.from({ length: lim.count }, (_, k) => k + 1).map((n) => (
              <Chip key={n} active={f.count === n} onClick={() => f.set({ count: n })}>
                {n}
              </Chip>
            ))}
          </div>
        </div>
        <Field label="Seed" className="flex-1">
          <div className="flex gap-1">
            <Input
              aria-label="Seed"
              inputMode="numeric"
              placeholder="Random"
              value={f.seed}
              onChange={(e) => f.set({ seed: e.target.value.replace(/\D/g, '').slice(0, 10) })}
              className="flex-1 min-w-0"
            />
            <IconButton label="Random seed each time" onClick={() => f.set({ seed: '' })} disabled={!f.seed} className="h-8 w-8">
              <Icon.Refresh size={13} />
            </IconButton>
          </div>
        </Field>
      </div>
      {f.count > 1 && <span className="text-[11px] text-faint -mt-2">Made one after another with seeds that count up from the first, so any of them can be made again.</span>}

      <button className="flex items-center gap-1.5 text-xs text-muted hover:text-text self-start" onClick={() => setMore(!more)} aria-expanded={more}>
        <Icon.Chevron size={12} className={cx('transition-transform', more && 'rotate-90')} />
        More settings
      </button>
      {more && (
        <div className="flex flex-col gap-3 pl-3 border-l border-border">
          <Field label="Steps" hint={`More steps add detail and take longer. Default ${lim.default_steps}.`}>
            <Input
              type="number"
              min={1}
              max={lim.steps}
              key={`s${f.steps}`}
              defaultValue={f.steps}
              onBlur={(e) => f.set({ steps: Math.min(lim.steps, Math.max(1, Math.round(Number(e.target.value)) || lim.default_steps)) })}
            />
          </Field>
          <Field label={`Guidance (CFG): ${f.cfg.toFixed(1)}`} hint="1 is the template's setting. Above 1 the negative prompt takes effect and each picture takes about twice as long.">
            <input type="range" aria-label="Guidance" min={1} max={lim.cfg} step={0.5} value={f.cfg} onChange={(e) => f.set({ cfg: Number(e.target.value) })} />
          </Field>
          <Field label="Negative prompt" hint={f.cfg > 1 ? 'What to keep out of the picture.' : 'Only used when guidance is above 1.'}>
            <Textarea rows={2} value={f.negative} placeholder="e.g. text, watermark, blurry" onChange={(e) => f.set({ negative: e.target.value })} />
          </Field>
        </div>
      )}

      <Button variant="primary" size="lg" icon={<Icon.Sparkle size={15} />} loading={busy} disabled={!f.prompt.trim() || tooBig} onClick={() => void make()}>
        {f.count > 1 ? `Make ${f.count} pictures` : 'Make the picture'}
      </Button>
      <div className="text-[11px] text-faint -mt-2">
        Ctrl+Enter in the prompt also makes it. Podsmith&apos;s speech models are unloaded first, and ComfyUI frees the GPU when the pictures are done.
      </div>
      <RefPicker open={picking} onClose={() => setPicking(false)} lib={lib} max={lim.refs - charPics.length} />
    </div>
  )
}

/** Choose library pictures (or import new ones) as references. */
function RefPicker({ open, onClose, lib, max }: { open: boolean; onClose: () => void; lib: ImageLibrary; max: number }) {
  const qc = useQueryClient()
  const f = useImageForm()
  const input = useRef<HTMLInputElement>(null)
  const [importing, setImporting] = useState(false)
  const add = (id: string): void => {
    if (!f.addRef(id, max)) toast.info(`At most ${max} reference pictures`)
  }
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Reference pictures"
      width={720}
      footer={
        <>
          <Button
            icon={<Icon.Upload size={13} />}
            loading={importing}
            onClick={() => input.current?.click()}
          >
            Import from your computer
          </Button>
          <div className="flex-1" />
          <Button variant="primary" onClick={onClose}>
            Done
          </Button>
        </>
      }
    >
      <input
        ref={input}
        type="file"
        accept={IMAGE_ACCEPT}
        multiple
        className="hidden"
        onChange={async (e) => {
          const files = [...(e.target.files ?? [])]
          e.target.value = ''
          setImporting(true)
          const added = await importFiles(files)
          setImporting(false)
          added.forEach((i) => add(i.id))
          void qc.invalidateQueries({ queryKey: ['images'] })
        }}
      />
      <div className="text-sm text-muted mb-3">Pick in the order you&apos;ll name them: the first is &lt;image1&gt;, the next &lt;image2&gt;, and so on.</div>
      {lib.images.length === 0 ? (
        <div className="text-sm text-faint">Your library is empty. Import a picture to use it as a reference.</div>
      ) : (
        <div className="grid gap-2 max-h-[55vh] overflow-auto" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(110px, 1fr))' }}>
          {lib.images.map((img) => {
            const k = f.refs.indexOf(img.id)
            return (
              <button
                key={img.id}
                onClick={() => (k >= 0 ? f.removeRef(img.id) : add(img.id))}
                aria-pressed={k >= 0}
                aria-label={img.prompt || img.name}
                className={cx('relative aspect-square rounded-md overflow-hidden border-2', k >= 0 ? 'border-accent' : 'border-transparent hover:border-border')}
              >
                <img src={fileUrl(img.url)} alt="" loading="lazy" className="w-full h-full object-cover" />
                {k >= 0 && (
                  <span className="absolute top-1 left-1">
                    <Badge tone="accent">{`<image${k + 1}>`}</Badge>
                  </span>
                )}
              </button>
            )
          })}
        </div>
      )}
    </Dialog>
  )
}
