import { useCallback, useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { jobError } from '../../api/queries'
import type { Job } from '../../api/types'
import { Icon } from '../../components/icons'
import { Badge, Button, ConfirmDialog, ErrorBox, Field, IconButton, Input, Progress, Section, Select, Spinner, Textarea } from '../../components/ui'
import { toast, useUi } from '../../stores/ui'
import { ComfyPanel, useComfyStatus } from '../video/ComfyPanel'
import { Characters } from './Characters'
import { TRANSITION_OPTIONS, mentions } from './types'
import type { Character, Segment, SequenceView, SoundtrackMix, StitchResult } from './types'

const IMAGE_ACCEPT = '.png,.jpg,.jpeg,.webp'
const AUDIO_ACCEPT = '.wav,.mp3,.flac,.m4a,.aac,.ogg,.opus'
const VIDEO_ACCEPT = '.mp4,.mov,.mkv,.webm,.avi,.m4v' // mirrors podsmith.video.sequence.CLIP_EXT
const LENGTHS = [2, 3, 4, 5, 6, 7, 8, 10, 12, 15, 20, 25, 30, 40, 50, 60]
const PART_LENGTHS = [5, 8, 10, 15, 20, 25, 30]
const FADES = [0, 0.5, 1, 2, 3]
const TRANSITION_LENGTHS = [0.25, 0.5, 1, 1.5, 2, 3]
const MIX_OPTIONS: { value: SoundtrackMix; label: string }[] = [
  { value: 'quiet', label: 'Quietly under the segments’ sound (30%)' },
  { value: 'half', label: 'Under the segments’ sound (50%)' },
  { value: 'full', label: 'At full volume with the segments’ sound' },
  { value: 'replace', label: 'Instead of the segments’ sound' }
]
type Flush = () => Promise<void>

/** The options plus ``v`` if it isn't one of them (a value set elsewhere stays selectable). */
function withValue(options: number[], v: number): number[] {
  return options.includes(v) ? options : [...options, v].sort((a, b) => a - b)
}

function fmtLen(s: number): string {
  if (s < 60) return `${Math.round(s * 10) / 10} s`
  return `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`
}

function fmtEta(s: number): string {
  if (s < 90) return `${Math.max(1, Math.round(s))} s`
  const m = Math.round(s / 60)
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`
}

export default function SequencePage({ id }: { id: string }) {
  const qc = useQueryClient()
  const navigate = useUi((s) => s.navigate)
  const key = ['sequence', id]
  const view = useQuery({
    queryKey: key,
    queryFn: () => api.get<SequenceView>(`/sequences/${id}`),
    refetchInterval: (q) => (q.state.data?.jobs.length || q.state.data?.segments.some((s) => s.picture_job) ? 1500 : false)
  })
  const comfy = useComfyStatus(view.data?.comfy_url)
  const flushers = useRef(new Map<string, Flush>())
  const [stitched, setStitched] = useState<StitchResult | null>(null)
  const [stitching, setStitching] = useState(false)
  const [pendingSize, setPendingSize] = useState<string | null>(null)
  const watched = useRef<string[]>([])

  const set = useCallback((v: SequenceView) => qc.setQueryData(['sequence', id], v), [qc, id])
  const call = async (fn: () => Promise<SequenceView>, what: string): Promise<void> => {
    try {
      set(await fn())
    } catch (e) {
      toast.error(what, errorMessage(e))
    }
  }
  const register = useCallback((segId: string, f: Flush | null) => {
    if (f) flushers.current.set(segId, f)
    else flushers.current.delete(segId)
  }, [])
  const flushAll = async (): Promise<void> => {
    await Promise.all([...flushers.current.values()].map((f) => f()))
  }
  const generate = async (body: { segment_ids?: string[]; new_seed?: boolean }): Promise<void> => {
    try {
      await flushAll()
      const r = await api.post<SequenceView & { job_id: string | null; nothing_to_do?: boolean }>(`/sequences/${id}/render`, body)
      set(r)
      if (r.nothing_to_do) toast.info('Everything is up to date')
    } catch (e) {
      toast.error('Could not start', errorMessage(e))
    }
  }

  // when a render or a picture ends, say so if it failed (e.g. ComfyUI not running)
  const jobIds = view.data ? [...view.data.jobs.map((j) => j.id), ...view.data.segments.flatMap((s) => (s.picture_job ? [s.picture_job.id] : []))].join(',') : null
  useEffect(() => {
    if (jobIds === null) return
    const now = jobIds ? jobIds.split(',') : []
    const ended = watched.current.filter((j) => !now.includes(j))
    watched.current = now
    for (const jid of ended) {
      void api.get<Job>(`/jobs/${jid}`).then((j) => {
        if (j.status === 'failed') toast.error(j.type === 'sequence_picture' ? 'The picture was not made' : 'Generation stopped', jobError(j))
      })
    }
    if (ended.length) void qc.invalidateQueries({ queryKey: ['sequences'] })
  }, [jobIds, qc])

  if (view.isLoading || !view.data) {
    return <div className="p-6">{view.isError ? <ErrorBox title="Could not load this video" message={errorMessage(view.error)} /> : <Spinner />}</div>
  }
  const v = view.data
  const segs = v.segments
  const active = v.jobs.find((j) => j.status === 'running') ?? v.jobs[0]
  const todo = segs.filter((s) => s.status !== 'ready' && s.source === 'generate')
  const needVideo = segs.filter((s) => s.source === 'clip' && !s.own).map((s) => s.index + 1)
  const generatedAll = segs.length > 0 && segs.every((s) => s.status === 'ready' || s.status === 'stale')
  const stale = segs.filter((s) => s.status === 'stale').map((s) => s.index + 1)
  const anyClips = segs.some((s) => s.clip_url)
  const comfyOk = Boolean(comfy.data?.ok)

  const stitch = async (): Promise<void> => {
    setStitching(true)
    try {
      const r = await api.post<SequenceView & { result: StitchResult }>(`/sequences/${id}/stitch`)
      set(r)
      setStitched(r.result)
      toast.success('Video stitched', `${r.result.filename} · ${fmtLen(r.result.duration_s)}`)
    } catch (e) {
      toast.error('Could not stitch', errorMessage(e))
    } finally {
      setStitching(false)
    }
  }

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <header className="h-14 shrink-0 border-b border-border flex items-center gap-3 px-4">
        <IconButton label="Back to videos" onClick={() => navigate({ name: 'videos' })}>
          <Icon.Chevron size={16} className="rotate-180" />
        </IconButton>
        <Input
          key={v.name}
          aria-label="Video name"
          defaultValue={v.name}
          className="max-w-[340px] font-semibold"
          onBlur={(e) => {
            if (e.target.value.trim() && e.target.value !== v.name) {
              void call(() => api.put<SequenceView>(`/sequences/${id}`, { name: e.target.value }), 'Could not rename')
              void qc.invalidateQueries({ queryKey: ['sequences'] })
            }
          }}
        />
        <IconButton label="Open this video's folder" title="Its pictures, segment clips and stitched videos (in exports)" onClick={() => void window.podsmith.openFolder(['sequences', id])}>
          <Icon.Folder size={15} />
        </IconButton>
        <div className="flex-1" />
        <span className="text-sm text-muted">
          {segs.length} segment{segs.length === 1 ? '' : 's'} · {fmtLen(v.total_s)}
        </span>
        <Select
          ariaLabel="Video size"
          className="w-[230px]"
          value={v.settings.size}
          options={v.sizes}
          onChange={(size) => (anyClips ? setPendingSize(size) : void call(() => api.put<SequenceView>(`/sequences/${id}`, { size }), 'Could not change size'))}
        />
      </header>

      <div className="flex-1 overflow-auto">
        <div className="max-w-6xl mx-auto p-6 grid grid-cols-[1fr_360px] gap-5 items-start">
          <div className="flex flex-col gap-4">
            <StartImage view={v} onView={set} />
            <LookAndSound view={v} onSave={(patch, what) => void call(() => api.put<SequenceView>(`/sequences/${id}`, patch), what)} />
            <Characters cast={v.characters} onChanged={() => void view.refetch()} />

            {segs.map((s) => (
              <SegmentCard
                key={s.id}
                sid={id}
                seg={s}
                hasImage={Boolean(v.image_url)}
                cast={v.characters}
                size={v.settings.size}
                seedLocked={v.settings.seed_lock}
                canGenerate={comfyOk}
                register={register}
                onView={set}
                onGenerate={(newSeed) => generate({ segment_ids: [s.id], new_seed: newSeed })}
              />
            ))}
            <div className="grid grid-cols-3 gap-3">
              <Button
                size="lg"
                icon={<Icon.Plus size={15} />}
                onClick={async () => {
                  await flushAll()
                  await call(() => api.post<SequenceView>(`/sequences/${id}/segments`, {}), 'Could not add a segment')
                }}
              >
                Continue the shot
              </Button>
              <Button
                size="lg"
                icon={<Icon.Image size={15} />}
                onClick={async () => {
                  await flushAll()
                  await call(() => api.post<SequenceView>(`/sequences/${id}/segments`, { start: 'new', transition: 'fade' }), 'Could not add a shot')
                }}
              >
                Add a new shot
              </Button>
              <Button
                size="lg"
                icon={<Icon.Upload size={15} />}
                onClick={async () => {
                  await flushAll()
                  await call(() => api.post<SequenceView>(`/sequences/${id}/segments`, { start: 'new', transition: 'cut', source: 'clip' }), 'Could not add a segment')
                }}
              >
                Add my video
              </Button>
            </div>
            <div className="text-xs text-faint -mt-2 text-center">
              Continuing picks up from the last frames of segment {segs.length || 1}. A new shot starts from a new image (or its prompt alone), with a cut or transition from the one before. Your own video is stitched in as it is.
            </div>
          </div>

          <div className="flex flex-col gap-4 sticky top-0">
            <ComfyPanel
              url={v.comfy_url}
              onSaved={() => void view.refetch()}
              intro={<>Each segment is generated by LTX-2.3 in your ComfyUI. Podsmith&apos;s speech models are ejected while it runs so ComfyUI gets the whole GPU.</>}
            />

            <Section title="Generate">
              <div className="flex flex-col gap-3">
                <dl className="grid grid-cols-2 gap-y-1 text-sm">
                  <dt className="text-muted">Video length</dt>
                  <dd>{fmtLen(v.total_s)}</dd>
                  <dt className="text-muted">Up to date</dt>
                  <dd>
                    {segs.length - todo.length} of {segs.length}
                  </dd>
                  <dt className="text-muted">Still to generate</dt>
                  <dd>{todo.length ? `about ${fmtEta(v.estimated_s)}` : '–'}</dd>
                </dl>
                {active ? (
                  <div className="flex flex-col gap-2">
                    <div className="text-sm">{active.message ?? 'Queued…'}</div>
                    <Progress value={active.progress} />
                    <Button
                      size="sm"
                      variant="ghost"
                      icon={<Icon.Stop size={12} />}
                      onClick={() => {
                        for (const j of v.jobs) void api.post(`/jobs/${j.id}/cancel`).catch(() => undefined)
                        setTimeout(() => void view.refetch(), 400)
                      }}
                    >
                      Stop (keeps finished segments)
                    </Button>
                  </div>
                ) : (
                  <Button variant="primary" icon={<Icon.Film size={15} />} disabled={!comfyOk || todo.length === 0} onClick={() => void generate({})}>
                    {todo.length ? `Generate ${todo.length === segs.length ? 'all' : 'the rest'} (${todo.length})` : 'All segments up to date'}
                  </Button>
                )}
                <div className="text-xs text-faint">Generating one segment at a time lets you check each before writing the next. Segments run in order, each from the frame the one before ends on.</div>
              </div>
            </Section>

            <Soundtrack view={v} onView={set} onSave={(patch, what) => void call(() => api.put<SequenceView>(`/sequences/${id}`, patch), what)} />

            <Section
              title="Stitch"
              actions={
                v.exports[0] && (
                  <Button size="sm" variant="ghost" onClick={() => void window.podsmith.reveal(v.exports[0].path)}>
                    Show in folder
                  </Button>
                )
              }
            >
              <div className="flex flex-col gap-3">
                <div className="grid grid-cols-2 gap-2">
                  {(['fade_in_s', 'fade_out_s'] as const).map((k) => (
                    <Field key={k} label={k === 'fade_in_s' ? 'Fade in from black' : 'Fade out to black'}>
                      <Select
                        ariaLabel={k === 'fade_in_s' ? 'Fade in' : 'Fade out'}
                        className="h-8 text-xs"
                        value={String(v.settings[k])}
                        options={withValue(FADES, v.settings[k]).map((n) => ({ value: String(n), label: n ? `${n} s` : 'Off' }))}
                        onChange={(x) => void call(() => api.put<SequenceView>(`/sequences/${id}`, { [k]: Number(x) }), 'Could not save the fade')}
                      />
                    </Field>
                  ))}
                </div>
                {stale.length > 0 && (
                  <div className="text-xs text-warning">
                    Segment {stale.join(', ')} {stale.length === 1 ? 'is' : 'are'} out of date, so {stale.length === 1 ? 'it' : 'they'} won&apos;t match {stale.length === 1 ? 'its' : 'their'} settings, and a continuing shot will jump where {stale.length === 1 ? 'it starts' : 'they start'}. Generate {stale.length === 1 ? 'it' : 'them'} again first.
                  </div>
                )}
                <Button variant={generatedAll && !active ? 'primary' : 'secondary'} icon={<Icon.Layers size={14} />} loading={stitching} disabled={!generatedAll} onClick={() => void stitch()}>
                  Stitch into one video
                </Button>
                {!generatedAll && (
                  <div className="text-xs text-faint">
                    Available once every segment has its video{needVideo.length ? ` (add yours to segment ${needVideo.join(', ')})` : ''}.
                  </div>
                )}
                {stitched && (
                  <div className="flex flex-col gap-1.5">
                    <video key={stitched.url} controls className="w-full rounded-md bg-black" src={fileUrl(stitched.url)} />
                    <div className="text-xs text-faint">
                      {stitched.filename} · {fmtLen(stitched.duration_s)} · {stitched.frames} frames
                    </div>
                  </div>
                )}
                {v.exports.length > 0 && (
                  <div className="flex flex-col gap-1.5 max-h-[220px] overflow-auto text-xs">
                    <div className="text-muted">Stitched videos</div>
                    {v.exports.map((e) => (
                      <button key={e.path} className="text-left flex flex-col hover:text-accent" onClick={() => void window.podsmith.openPath(e.path)} title="Open in your video player">
                        <span className="truncate">{e.filename}</span>
                        <span className="text-faint">
                          {new Date(e.created_at).toLocaleString()} · {e.size_mb} MB
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </Section>
          </div>
        </div>
      </div>

      <ConfirmDialog
        open={pendingSize !== null}
        onClose={() => setPendingSize(null)}
        title="Change the video size?"
        confirmLabel="Change size"
        message="Every segment will need generating again at the new size. Your current takes are kept, so switching back brings them back."
        onConfirm={() => pendingSize && void call(() => api.put<SequenceView>(`/sequences/${id}`, { size: pendingSize }), 'Could not change size')}
      />
    </div>
  )
}

function useUpload(onView: (v: SequenceView) => void, what: string) {
  const [busy, setBusy] = useState(false)
  const upload = async (path: string, file: File): Promise<void> => {
    setBusy(true)
    try {
      const fd = new FormData()
      fd.append('file', file)
      onView(await api.upload<SequenceView>(path, fd))
    } catch (e) {
      toast.error(`Could not use that ${what}`, errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return { busy, upload }
}

function StartImage({ view, onView }: { view: SequenceView; onView: (v: SequenceView) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const { busy, upload } = useUpload(onView, 'image')
  const path = `/sequences/${view.id}/image`
  const [w, h] = view.settings.size.split('x').map(Number)
  return (
    <Section title="Start image">
      <div className="flex gap-4 items-start">
        <button
          className="relative w-56 shrink-0 rounded-md overflow-hidden border border-dashed border-border hover:border-accent flex items-center justify-center bg-surface"
          style={{ aspectRatio: `${w} / ${h}`, maxHeight: 220 }}
          aria-label={view.image_url ? 'Replace start image' : 'Add start image'}
          onClick={() => input.current?.click()}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault()
            const f = e.dataTransfer.files[0]
            if (f) void upload(path, f)
          }}
        >
          {busy ? (
            <Spinner />
          ) : view.image_url ? (
            <img src={fileUrl(view.image_url)} alt="Start" className="w-full h-full object-cover" />
          ) : (
            <span className="text-xs text-muted flex flex-col items-center gap-1">
              <Icon.Upload size={18} />
              Drop or choose an image
            </span>
          )}
        </button>
        <input
          ref={input}
          type="file"
          accept={IMAGE_ACCEPT}
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0]
            if (f) void upload(path, f)
            e.target.value = ''
          }}
        />
        <div className="text-sm text-muted flex flex-col gap-2">
          <p>The first frame of your video. Segment 1 starts here; the picture is cropped to the video&apos;s shape.</p>
          <p className="text-xs text-faint">Without one, segment 1 is made from its prompt alone. Replacing the image puts every segment out of date, because they all follow on from it.</p>
          {view.image_url && (
            <button className="text-accent text-xs self-start" onClick={() => void api.del<SequenceView>(path).then(onView, (e: unknown) => toast.error('Could not remove', errorMessage(e)))}>
              Remove image
            </button>
          )}
        </div>
      </div>
    </Section>
  )
}

function Soundtrack({ view, onView, onSave }: { view: SequenceView; onView: (v: SequenceView) => void; onSave: (patch: Record<string, unknown>, what: string) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const { busy, upload } = useUpload(onView, 'audio file')
  const path = `/sequences/${view.id}/soundtrack`
  return (
    <Section title="Soundtrack">
      <div className="flex flex-col gap-2">
        <input
          ref={input}
          type="file"
          accept={AUDIO_ACCEPT}
          className="hidden"
          aria-label="Soundtrack file"
          onChange={(e) => {
            const f = e.target.files?.[0]
            if (f) void upload(path, f)
            e.target.value = ''
          }}
        />
        {view.soundtrack ? (
          <>
            <div className="flex items-center gap-2 text-sm">
              <Icon.Music size={14} />
              <span className="flex-1 truncate">{view.soundtrack.name}</span>
              <IconButton label="Remove soundtrack" onClick={() => void api.del<SequenceView>(path).then(onView, (e: unknown) => toast.error('Could not remove', errorMessage(e)))}>
                <Icon.Trash size={13} />
              </IconButton>
            </div>
            <audio controls className="w-full h-8" src={fileUrl(view.soundtrack.url)} />
            {(view.settings.sound === 'generate' || view.own_sound) && (
              <Select ariaLabel="Soundtrack mix" className="h-8 text-xs" value={view.settings.soundtrack_mix} options={MIX_OPTIONS} onChange={(x) => onSave({ soundtrack_mix: x }, 'Could not save the mix')} />
            )}
          </>
        ) : (
          <Button size="sm" icon={<Icon.Upload size={12} />} loading={busy} onClick={() => input.current?.click()}>
            Add audio
          </Button>
        )}
        <div className="text-xs text-faint">
          Optional. Laid under the stitched video and cut or padded with silence to fit.{' '}
          {view.settings.sound === 'generate'
            ? 'Choose how it sits with the sound LTX makes.'
            : view.own_sound
              ? 'Choose how it sits with your videos’ sound.'
              : 'Without it the video is silent.'}{' '}
          A Podsmith episode export works well here.
        </div>
      </div>
    </Section>
  )
}

function LookAndSound({ view, onSave }: { view: SequenceView; onSave: (patch: Record<string, unknown>, what: string) => void }) {
  const st = view.settings
  return (
    <Section title="Look & sound">
      <div className="flex flex-col gap-3">
        <Field label="Style, added to every segment's prompt" hint="Keeps the look consistent from segment to segment. Changing it puts generated segments out of date.">
          <Textarea
            key={st.style}
            rows={2}
            defaultValue={st.style}
            placeholder="e.g. cinematic, 35 mm film, soft golden-hour light, shallow depth of field"
            onBlur={(e) => e.target.value !== st.style && onSave({ style: e.target.value }, 'Could not save the style')}
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field
            label="Sound"
            hint={
              st.sound === 'generate'
                ? 'LTX makes sound to match each segment: ambience, effects, voices. Describe it in the prompt, e.g. “waves crash, gulls cry”.'
                : 'The picture moves freely with no sound of its own. Add a soundtrack below if you like. Your own videos keep their sound either way.'
            }
          >
            <Select
              ariaLabel="Sound"
              value={st.sound}
              options={[
                { value: 'silent', label: 'Silent (add a soundtrack)' },
                { value: 'generate', label: 'LTX makes the sound' }
              ]}
              onChange={(x) => onSave({ sound: x }, 'Could not change the sound')}
            />
          </Field>
          <Field
            label="Seed"
            hint={
              st.seed_lock
                ? 'Every segment uses this seed, which can help the sound and look stay alike from segment to segment. New takes are off while it’s locked.'
                : 'Each segment has its own seed; a new take picks a new one.'
            }
          >
            <div className="flex items-center gap-2 h-9">
              <label className="flex items-center gap-1.5 text-sm">
                <input type="checkbox" aria-label="Same seed for every segment" checked={st.seed_lock} onChange={(e) => onSave({ seed_lock: e.target.checked }, 'Could not change the seed')} />
                Same for every segment
              </label>
              {st.seed_lock && (
                <>
                  <span className="mono text-xs text-muted">{st.seed}</span>
                  <IconButton label="New seed for every segment" onClick={() => onSave({ new_seed: true }, 'Could not change the seed')}>
                    <Icon.Refresh size={12} />
                  </IconButton>
                </>
              )}
            </div>
          </Field>
        </div>
        <Field
          label="Longest single generation"
          hint="Segments longer than this are made in parts, each carrying on from the end of the one before, and joined into one clip. Shorter parts need less graphics memory; if long segments fail or ComfyUI runs out of memory, lower it."
        >
          <Select
            ariaLabel="Longest single generation"
            className="w-[200px]"
            value={String(st.part_s)}
            options={withValue(PART_LENGTHS, st.part_s).map((n) => ({ value: String(n), label: `${n} s` }))}
            onChange={(x) => onSave({ part_s: Number(x) }, 'Could not change the generation length')}
          />
        </Field>
        <div className="text-[11px] text-faint">Changing the sound, the seed or the longest generation puts generated segments out of date; their takes are kept, so changing back brings them back.</div>
      </div>
    </Section>
  )
}

const STATE_BADGE: Record<Segment['state'], { label: string; tone: 'neutral' | 'accent' | 'success' | 'warning' | 'danger' | 'info'; title?: string }> = {
  ready: { label: 'Ready', tone: 'success' },
  stale: { label: 'Out of date', tone: 'warning', title: 'The prompt, length, seed, size or the frame it starts from has changed since this take was made.' },
  empty: { label: 'Not generated', tone: 'neutral' },
  waiting: { label: 'Not generated', tone: 'neutral', title: 'Needs the segment before it first (it is generated too).' },
  queued: { label: 'Queued', tone: 'info' },
  rendering: { label: 'Generating…', tone: 'accent' }
}

function SegmentCard({
  sid,
  seg,
  hasImage,
  cast,
  size,
  seedLocked,
  canGenerate,
  register,
  onView,
  onGenerate
}: {
  sid: string
  seg: Segment
  hasImage: boolean
  cast: Character[]
  size: string
  seedLocked: boolean
  canGenerate: boolean
  register: (id: string, f: Flush | null) => void
  onView: (v: SequenceView) => void
  onGenerate: (newSeed: boolean) => Promise<void>
}) {
  const [draft, setDraft] = useState(seg.prompt)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [starting, setStarting] = useState(false)
  const saved = useRef(seg.prompt)
  const draftRef = useRef(draft)
  draftRef.current = draft
  useEffect(() => {
    // take the server's prompt when it changes from elsewhere (not our own save echoing back)
    if (seg.prompt !== saved.current) {
      saved.current = seg.prompt
      setDraft(seg.prompt)
    }
  }, [seg.prompt])
  const base = `/sequences/${sid}/segments/${seg.id}`
  const flush = useCallback(async () => {
    const d = draftRef.current
    if (d === saved.current) return
    saved.current = d
    onView(await api.put<SequenceView>(base, { prompt: d }))
  }, [base, onView])
  useEffect(() => {
    register(seg.id, flush)
    return () => {
      register(seg.id, null)
      void flush().catch(() => undefined)
    }
  }, [seg.id, flush, register])

  const busy = seg.state === 'queued' || seg.state === 'rendering'
  const badge = seg.source === 'clip' && !seg.own ? { label: 'No video yet', tone: 'neutral' as const, title: undefined } : STATE_BADGE[seg.state]
  const takeIdx = seg.takes.findIndex((t) => t.id === seg.take_id)
  const lengths = LENGTHS.includes(seg.duration_s) ? LENGTHS : [...LENGTHS, seg.duration_s].sort((a, b) => a - b)
  const save = (patch: Record<string, unknown>, what: string): void => {
    void api.put<SequenceView>(base, patch).then(onView, (e: unknown) => toast.error(what, errorMessage(e)))
  }
  const pick = (i: number): void => {
    const t = seg.takes[i]
    if (t) void api.post<SequenceView>(`${base}/takes/${t.id}/select`).then(onView, (e: unknown) => toast.error('Could not switch take', errorMessage(e)))
  }
  const remove = (): void => {
    register(seg.id, null) // don't save a draft for a segment that's going away
    saved.current = draftRef.current
    void api.del<SequenceView>(base).then(onView, (e: unknown) => toast.error('Could not delete', errorMessage(e)))
  }
  const run = async (newSeed: boolean): Promise<void> => {
    setStarting(true)
    try {
      await onGenerate(newSeed)
    } finally {
      setStarting(false)
    }
  }
  const own = seg.source === 'clip'
  const doomed = [seg.own ? 'its copy of your video' : '', seg.takes.length ? (seg.takes.length === 1 ? 'its generated clip' : `its ${seg.takes.length} takes`) : '']
    .filter(Boolean)
    .join(' and ')
  const newShot = seg.index > 0 && seg.start === 'new'
  const from =
    seg.index === 0
      ? hasImage
        ? 'your start image'
        : 'its prompt alone (no start image)'
      : newShot
        ? seg.image_url
          ? 'its own image (a new shot)'
          : 'its prompt alone (a new shot)'
        : `the last frames of segment ${seg.index}`
  const [w, h] = size.split('x').map(Number)

  return (
    <section className="rounded-lg border border-border bg-surface" aria-label={`Segment ${seg.index + 1}`}>
      <div className="flex items-center gap-2 px-3 h-11 border-b border-border">
        <span className="font-semibold text-sm">Segment {seg.index + 1}</span>
        <Badge tone={badge.tone} title={badge.title}>
          {seg.state === 'rendering' && <Spinner size={10} />} {badge.label}
        </Badge>
        <div className="flex-1" />
        <Select
          ariaLabel={`Source of segment ${seg.index + 1}`}
          className="h-7 text-xs w-[124px]"
          value={seg.source}
          disabled={busy}
          options={[
            { value: 'generate', label: 'Generate' },
            { value: 'clip', label: 'My video' }
          ]}
          onChange={(x) => save({ source: x }, 'Could not switch')}
        />
        {own ? (
          seg.own && <span className="text-xs text-muted w-[60px] text-right">{fmtLen(seg.seconds)}</span>
        ) : (
          <>
            {seg.parts > 1 && (
              <span className="text-[11px] text-faint" title={`Longer than the longest single generation (Look & sound), so it's made in ${seg.parts} parts, each carrying on from the one before, and joined into one clip.`}>
                {seg.parts} parts
              </span>
            )}
            <Select
              ariaLabel={`Length of segment ${seg.index + 1}`}
              className="h-7 text-xs w-[92px]"
              value={String(seg.duration_s)}
              onChange={(x) => save({ duration_s: Number(x) }, 'Could not change the length')}
              options={lengths.map((n) => ({ value: String(n), label: `${n} s` }))}
            />
          </>
        )}
        <IconButton label={`Delete segment ${seg.index + 1}`} disabled={seg.state === 'rendering'} onClick={() => (seg.takes.length || seg.own ? setConfirmDelete(true) : remove())}>
          <Icon.Trash size={13} />
        </IconButton>
      </div>
      {seg.index > 0 && (
        <div className="flex flex-wrap items-center gap-2 px-3 pt-3 text-xs">
          {!own && (
            <Select
              ariaLabel={`How segment ${seg.index + 1} starts`}
              className="h-7 text-xs w-[240px]"
              value={seg.start}
              options={[
                { value: 'continue', label: `Continue from segment ${seg.index}` },
                { value: 'new', label: 'New shot (new image)' }
              ]}
              onChange={(x) => save({ start: x }, 'Could not change how it starts')}
            />
          )}
          {newShot && (
            <>
              <span className={own ? 'text-muted' : 'text-muted ml-2'}>Transition in</span>
              <Select
                ariaLabel={`Transition into segment ${seg.index + 1}`}
                className="h-7 text-xs w-[170px]"
                value={seg.transition}
                options={TRANSITION_OPTIONS}
                onChange={(x) => save({ transition: x }, 'Could not change the transition')}
              />
              {seg.transition !== 'cut' && (
                <Select
                  ariaLabel={`Transition length for segment ${seg.index + 1}`}
                  className="h-7 text-xs w-[84px]"
                  value={String(seg.transition_s)}
                  options={withValue(TRANSITION_LENGTHS, seg.transition_s).map((n) => ({ value: String(n), label: `${n} s` }))}
                  onChange={(x) => save({ transition_s: Number(x) }, 'Could not change the transition')}
                />
              )}
            </>
          )}
        </div>
      )}
      {own ? (
        <OwnVideo seg={seg} base={base} onView={onView} />
      ) : (
      <>
      <div className="p-3 grid grid-cols-[176px_1fr] gap-3">
        <div className="flex flex-col gap-1">
          {newShot ? (
            <ShotImage seg={seg} base={base} aspect={`${w} / ${h}`} onView={onView} />
          ) : (
            <div className="rounded-md overflow-hidden bg-surface-2 border border-border flex items-center justify-center text-faint" style={{ aspectRatio: `${w} / ${h}`, maxHeight: 200 }}>
              {seg.start_url ? <img src={fileUrl(seg.start_url)} alt={`Segment ${seg.index + 1} first frame`} className="w-full h-full object-cover" /> : <span className="text-[11px] text-center px-2">{seg.index === 0 ? 'Text only' : `After segment ${seg.index}`}</span>}
            </div>
          )}
          <div className="text-[11px] text-faint">Starts from {from}</div>
        </div>
        <div className="flex flex-col gap-2 min-w-0">
          <Textarea
            rows={4}
            aria-label={`Prompt for segment ${seg.index + 1}`}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={() => void flush().catch((e: unknown) => toast.error('Could not save the prompt', errorMessage(e)))}
            placeholder={
              seg.index === 0 || newShot
                ? 'What happens in these seconds? e.g. Waves crash against the rocks below the lighthouse as the camera slowly pushes in; spray drifts across the frame.'
                : 'What happens next? e.g. The camera rises past the lighthouse lamp as it flickers on, revealing the stormy sea behind.'
            }
            className="text-sm"
          />
          <div className="text-[11px] text-faint">
            Describe the motion and camera, not just the scene; the picture already sets the scene.
            {seg.parts > 1 && ' Each of its parts follows this same prompt, so for action that changes along the way, split it into several segments.'}
          </div>
          <MentionNote text={draft} cast={cast} pictures={false} />
        </div>
      </div>
      {(seg.index === 0 || newShot) && <ShotPicture seg={seg} base={base} cast={cast} canMake={canGenerate} onView={onView} />}
      </>
      )}
      {seg.clip_url && (
        <div className="px-3">
          <video key={seg.clip_url} controls preload="metadata" className="w-full max-h-[360px] rounded-md bg-black" src={fileUrl(seg.clip_url)} poster={fileUrl(seg.start_url ?? undefined)} />
        </div>
      )}
      {seg.error && seg.state !== 'rendering' && seg.state !== 'queued' && <div className="px-3 pt-2 text-xs text-danger">{seg.error}</div>}
      {own ? (
        <div className="p-3 text-[11px] text-faint">
          {seg.own
            ? `Stitched in as it is${seg.own.has_sound ? ', with its sound' : ''}.${seg.index > 0 ? ' It joins the segment before by the transition above.' : ''} A segment after it can continue from its last frame.`
            : 'Add your video to use it here.'}
        </div>
      ) : (
      <div className="flex items-center gap-2 p-3">
        {busy ? (
          <span className="text-xs text-muted flex items-center gap-1.5">
            {seg.state === 'rendering' ? (
              <>
                <Spinner size={12} /> Generating {fmtLen(seg.seconds)} of video…
              </>
            ) : (
              'Waiting its turn…'
            )}
          </span>
        ) : seg.status === 'ready' ? (
          <Button
            size="sm"
            icon={<Icon.Refresh size={12} />}
            loading={starting}
            disabled={!canGenerate || seedLocked}
            onClick={() => void run(true)}
            title={seedLocked ? 'The seed is locked for this video (Look & sound). Unlock it for a new take.' : 'Generate again with a new seed. The current take is kept.'}
          >
            New take
          </Button>
        ) : (
          <>
            <Button size="sm" variant="primary" icon={<Icon.Film size={12} />} loading={starting} disabled={!canGenerate || !draft.trim()} onClick={() => void run(false)}>
              {seg.status === 'stale' ? 'Update' : 'Generate'}
            </Button>
            {seg.status === 'stale' && !seedLocked && (
              <Button size="sm" variant="ghost" disabled={!canGenerate || !draft.trim()} onClick={() => void run(true)}>
                Update with a new seed
              </Button>
            )}
          </>
        )}
        <div className="flex-1" />
        {seg.takes.length > 1 && (
          <div className="flex items-center gap-1 text-xs text-muted">
            <IconButton label="Previous take" disabled={takeIdx <= 0 || busy} onClick={() => pick(takeIdx - 1)}>
              <Icon.Chevron size={13} className="rotate-180" />
            </IconButton>
            <span title={seg.takes[takeIdx] ? `Seed ${seg.takes[takeIdx].seed}, made ${new Date(seg.takes[takeIdx].created_at).toLocaleString()}` : undefined}>
              Take {takeIdx + 1} of {seg.takes.length}
            </span>
            <IconButton label="Next take" disabled={takeIdx >= seg.takes.length - 1 || busy} onClick={() => pick(takeIdx + 1)}>
              <Icon.Chevron size={13} />
            </IconButton>
          </div>
        )}
        <span className="text-[11px] text-faint mono" title={seedLocked ? 'Every segment uses the video’s seed (Look & sound).' : 'The random seed for this segment. A new take picks a new one.'}>
          seed {seg.seed}
          {seedLocked ? ' (locked)' : ''}
        </span>
      </div>
      )}
      <ConfirmDialog
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        title={`Delete segment ${seg.index + 1}?`}
        message={
          <>
            {doomed.charAt(0).toUpperCase() + doomed.slice(1)} will be deleted (your original file is not touched). The segment after it will start from the one before instead, so it may need generating again.
          </>
        }
        onConfirm={remove}
      />
    </section>
  )
}

function ShotImage({ seg, base, aspect, onView }: { seg: Segment; base: string; aspect: string; onView: (v: SequenceView) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const { busy, upload } = useUpload(onView, 'image')
  const path = `${base}/image`
  return (
    <>
      <button
        className="relative rounded-md overflow-hidden border border-dashed border-border hover:border-accent flex items-center justify-center bg-surface-2"
        style={{ aspectRatio: aspect, maxHeight: 200 }}
        aria-label={seg.image_url ? `Replace the image for segment ${seg.index + 1}` : `Add an image for segment ${seg.index + 1}`}
        onClick={() => input.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          const f = e.dataTransfer.files[0]
          if (f) void upload(path, f)
        }}
      >
        {busy ? (
          <Spinner />
        ) : seg.image_url ? (
          <img src={fileUrl(seg.image_url)} alt={`Segment ${seg.index + 1} image`} className="w-full h-full object-cover" />
        ) : (
          <span className="text-[11px] text-muted flex flex-col items-center gap-1 px-2 text-center">
            <Icon.Upload size={16} />
            Drop or choose an image
          </span>
        )}
      </button>
      <input
        ref={input}
        type="file"
        accept={IMAGE_ACCEPT}
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0]
          if (f) void upload(path, f)
          e.target.value = ''
        }}
      />
      {seg.image_url && (
        <button className="text-accent text-[11px] self-start" onClick={() => void api.del<SequenceView>(path).then(onView, (e: unknown) => toast.error('Could not remove', errorMessage(e)))}>
          Remove image
        </button>
      )}
    </>
  )
}

/** Your own video for a segment: drop or choose one (it's fitted to the video's size and frame rate), replace or
 * remove it. */
function OwnVideo({ seg, base, onView }: { seg: Segment; base: string; onView: (v: SequenceView) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const { busy, upload } = useUpload(onView, 'video')
  const path = `${base}/clip`
  const choose = (): void => input.current?.click()
  return (
    <div className="p-3 flex flex-col gap-2">
      {seg.own ? (
        <div className="flex items-center gap-2 text-sm min-w-0">
          <Icon.Film size={14} />
          <span className="flex-1 truncate" title={seg.own.name}>
            {seg.own.name}
          </span>
          <span className="text-xs text-muted shrink-0">
            {fmtLen(seg.seconds)} · {seg.own.has_sound ? 'with sound' : 'no sound'}
          </span>
          <Button size="sm" variant="ghost" loading={busy} onClick={choose}>
            Replace
          </Button>
          <IconButton label={`Remove the video from segment ${seg.index + 1}`} disabled={busy} onClick={() => void api.del<SequenceView>(path).then(onView, (e: unknown) => toast.error('Could not remove', errorMessage(e)))}>
            <Icon.Trash size={13} />
          </IconButton>
        </div>
      ) : (
        <button
          className="h-32 rounded-md border border-dashed border-border hover:border-accent flex items-center justify-center bg-surface-2 text-xs text-muted"
          aria-label={`Add your video to segment ${seg.index + 1}`}
          disabled={busy}
          onClick={choose}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault()
            const f = e.dataTransfer.files[0]
            if (f) void upload(path, f)
          }}
        >
          {busy ? (
            <span className="flex items-center gap-2">
              <Spinner size={14} /> Fitting your video…
            </span>
          ) : (
            <span className="flex flex-col items-center gap-1">
              <Icon.Upload size={18} />
              Drop or choose a video (MP4, MOV, MKV, WebM)
            </span>
          )}
        </button>
      )}
      <input
        ref={input}
        type="file"
        accept={VIDEO_ACCEPT}
        className="hidden"
        aria-label={`Video file for segment ${seg.index + 1}`}
        onChange={(e) => {
          const f = e.target.files?.[0]
          if (f) void upload(path, f)
          e.target.value = ''
        }}
      />
      <div className="text-[11px] text-faint">Fitted to the video&apos;s size (cropped to fill) and 24 frames a second. Your file is copied, never changed; a different video size fits it again when you stitch.</div>
    </div>
  )
}

/** Which characters a prompt names (and @words that aren't one). With ``pictures``, also which of them have a
 * picture to go by. */
function MentionNote({ text, cast, pictures }: { text: string; cast: Character[]; pictures: boolean }) {
  const { named, unknown } = mentions(text, cast)
  if (!named.length && !unknown.length) return null
  const withPicture = named.filter((c) => c.image_url)
  const without = named.filter((c) => !c.image_url)
  return (
    <div className="text-[11px] flex flex-wrap gap-x-3 gap-y-0.5">
      {named.length > 0 && !pictures && <span className="text-muted">Characters: {named.map((c) => c.name).join(', ')}</span>}
      {pictures && withPicture.length > 0 && <span className="text-muted">Drawn from their pictures: {withPicture.map((c) => c.name).join(', ')}</span>}
      {pictures && without.length > 0 && <span className="text-faint">No picture, described in words: {without.map((c) => c.name).join(', ')}</span>}
      {unknown.length > 0 && (
        <span className="text-warning">
          {unknown.map((u) => `@${u}`).join(', ')} {unknown.length === 1 ? "isn't a character" : "aren't characters"} yet; add {unknown.length === 1 ? 'it' : 'them'} under Characters
        </span>
      )}
    </div>
  )
}

/** A shot's starting picture made by Qwen Image from a description, with the characters it names drawn from their
 * pictures. Segment 1's picture is the video's start image. */
function ShotPicture({ seg, base, cast, canMake, onView }: { seg: Segment; base: string; cast: Character[]; canMake: boolean; onView: (v: SequenceView) => void }) {
  const [draft, setDraft] = useState(seg.picture_prompt)
  const [starting, setStarting] = useState(false)
  const saved = useRef(seg.picture_prompt)
  useEffect(() => {
    if (seg.picture_prompt !== saved.current) {
      saved.current = seg.picture_prompt
      setDraft(seg.picture_prompt)
    }
  }, [seg.picture_prompt])
  const busy = Boolean(seg.picture_job)
  const hasPicture = Boolean(seg.index === 0 ? seg.start_url : seg.image_url)
  const what = seg.index === 0 ? 'start image' : "shot's picture"
  const make = async (): Promise<void> => {
    setStarting(true)
    try {
      saved.current = draft
      onView(await api.post<SequenceView>(`${base}/picture`, { picture_prompt: draft }))
    } catch (e) {
      toast.error('Could not make the picture', errorMessage(e))
    } finally {
      setStarting(false)
    }
  }
  return (
    <div className="mx-3 mb-1 rounded-md border border-border bg-surface-2 p-2.5 flex flex-col gap-2" aria-label={`Qwen Image, segment ${seg.index + 1}`} role="group">
      <div className="flex items-center gap-2">
        <Icon.Sparkle size={13} className="text-accent" />
        <span className="text-xs font-medium">Make the {what} with Qwen Image</span>
      </div>
      <Textarea
        rows={2}
        aria-label={`Describe the picture for segment ${seg.index + 1}`}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => {
          if (draft === saved.current) return
          saved.current = draft
          void api.put<SequenceView>(base, { picture_prompt: draft }).then(onView, (e: unknown) => toast.error('Could not save the picture description', errorMessage(e)))
        }}
        placeholder="What the first frame shows, e.g. @Mara and @Joe sit at a café table by the window at dusk, medium shot"
        className="text-sm"
      />
      <MentionNote text={draft} cast={cast} pictures />
      <div className="flex items-center gap-2">
        <Button size="sm" icon={<Icon.Sparkle size={12} />} loading={starting || busy} disabled={!canMake || !draft.trim() || busy} onClick={() => void make()}>
          {busy ? (seg.picture_job?.status === 'running' ? 'Making the picture…' : 'Waiting its turn…') : hasPicture ? 'Make a new picture' : 'Make the picture'}
        </Button>
        <span className="text-[11px] text-faint">
          {hasPicture ? `Replaces the ${what}, so this shot's segments will need generating again.` : 'Name characters with @ to draw them from their pictures.'}
        </span>
      </div>
    </div>
  )
}
