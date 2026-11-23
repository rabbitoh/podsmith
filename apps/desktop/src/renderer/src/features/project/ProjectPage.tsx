import { lazy, Suspense, useEffect, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage } from '../../api/client'
import { useLines, useProject } from '../../api/hooks'
import { Icon } from '../../components/icons'
import { ErrorBox, IconButton, Input, Spinner, cx, fmtMs } from '../../components/ui'
import { usePlayer } from '../../audio/player'
import { toast, useUi } from '../../stores/ui'
import { useTransport } from './transport'
import { ScriptTab } from '../script/ScriptTab'
import { flushScript } from './useScript'
import { RenderButton } from './RenderButton'

const TimelineTab = lazy(() => import('../timeline/TimelineTab'))
const MixTab = lazy(() => import('../mixer/MixTab'))
const ExportTab = lazy(() => import('../export/ExportTab'))
const AiWriter = lazy(() => import('../ai-writer/AiWriter'))
const VideoTab = lazy(() => import('../video/VideoTab'))

type Tab = 'script' | 'timeline' | 'mix' | 'export' | 'video' | 'ai'
const TABS: { id: Tab; label: string; icon: React.ReactNode }[] = [
  { id: 'script', label: 'Script', icon: <Icon.List size={14} /> },
  { id: 'timeline', label: 'Timeline', icon: <Icon.Timeline size={14} /> },
  { id: 'mix', label: 'Mix', icon: <Icon.Sliders size={14} /> },
  { id: 'export', label: 'Export', icon: <Icon.Export size={14} /> },
  { id: 'video', label: 'Video', icon: <Icon.Film size={14} /> },
  { id: 'ai', label: 'AI writer', icon: <Icon.Sparkle size={14} /> }
]

export default function ProjectPage({ id, tab }: { id: string; tab: string }) {
  const project = useProject(id)
  const lines = useLines(id)
  const navigate = useUi((s) => s.navigate)
  const qc = useQueryClient()
  const [active, setActive] = useState<Tab>((tab as Tab) || 'script')
  const [name, setName] = useState('')
  const { playFrom, stop, playing } = useTransport(id)
  const pos = usePlayer((s) => s.positionMs)
  const dur = usePlayer((s) => s.durationMs)

  useEffect(() => setActive((tab as Tab) || 'script'), [tab])
  useEffect(() => {
    if (project.data) setName(project.data.name)
  }, [project.data])
  useEffect(() => () => usePlayer.getState().stop(), [])
  // Ctrl+E opens Export (MASTER_PROMPT §9.3)
  useEffect(() => {
    const onKey = (e: KeyboardEvent): void => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'e') {
        e.preventDefault()
        setActive('export')
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const rename = useMutation({
    mutationFn: (n: string) => api.patch(`/projects/${id}`, { name: n }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['project', id] })
      void qc.invalidateQueries({ queryKey: ['projects'] })
    }
  })
  const renderAll = useMutation({
    // engine: undefined = keep the current choice; null = each voice's own engine; an id = every line with that engine
    mutationFn: async (engine?: string | null) => {
      await flushScript(id, qc)
      return api.post<{ queued: number }>(`/projects/${id}/render`, { only_stale: true, ...(engine !== undefined ? { engine } : {}) })
    },
    onSuccess: (r) => {
      toast.info(r.queued ? `Rendering ${r.queued} line${r.queued === 1 ? '' : 's'}…` : 'Everything is already rendered')
      void qc.invalidateQueries({ queryKey: ['project', id] })
    },
    onError: (e) => toast.error('Cannot render yet', errorMessage(e))
  })

  if (project.isError) return <div className="p-6"><ErrorBox message={errorMessage(project.error)} onRetry={() => void project.refetch()} /></div>
  if (!project.data) return <div className="p-6"><Spinner /></div>

  const all = lines.data ?? []
  const speech = all.filter((l) => l.kind === 'speech' || l.kind === 'backchannel')
  const pending = speech.filter((l) => ['draft', 'stale', 'error'].includes(l.status) && l.text.trim()).length
  const working = speech.filter((l) => l.status === 'queued' || l.status === 'rendering').length
  const failed = speech.filter((l) => l.status === 'qa_failed').length

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <header className="h-12 shrink-0 border-b border-border flex items-center gap-2 px-3">
        <IconButton label="Back to projects" onClick={() => navigate({ name: 'home' })}>
          <Icon.Chevron size={16} className="rotate-180" />
        </IconButton>
        <Input
          aria-label="Project name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          onBlur={() => name.trim() && name !== project.data.name && rename.mutate(name.trim())}
          onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
          className="w-64 bg-transparent border-transparent hover:border-border font-semibold"
        />
        <nav className="flex gap-1 ml-2" aria-label="Project sections">
          {TABS.map((t) => (
            <button
              key={t.id}
              onClick={() => {
                setActive(t.id)
                navigate({ name: 'project', id, tab: t.id })
              }}
              className={cx('h-8 px-3 rounded-md flex items-center gap-1.5 text-[13px]', active === t.id ? 'bg-surface-3 text-text' : 'text-muted hover:text-text')}
            >
              {t.icon}
              {t.label}
            </button>
          ))}
        </nav>
        <div className="flex-1" />
        <IconButton label="Open this project's folder" onClick={() => void window.podsmith.openFolder(['projects', id])}>
          <Icon.Folder size={15} />
        </IconButton>
        <div className="text-xs text-muted flex gap-3 mr-2">
          {working > 0 && (
            <span className="flex items-center gap-1.5 text-accent">
              <Spinner size={11} /> {working} rendering
            </span>
          )}
          {failed > 0 && <span className="text-warning">{failed} failed QA</span>}
          {pending > 0 && <span>{pending} to render</span>}
        </div>
        <div className="flex items-center gap-1 bg-surface-2 rounded-md px-1.5 h-8 border border-border">
          <IconButton label={playing ? 'Stop playback' : 'Play from start'} onClick={() => (playing ? stop() : void playFrom({ ms: 0 }))}>
            {playing ? <Icon.Stop size={13} /> : <Icon.Play size={13} />}
          </IconButton>
          <span className="mono text-xs text-muted w-[110px] text-center">
            {fmtMs(pos)} / {fmtMs(dur)}
          </span>
        </div>
        <RenderButton current={project.data.settings.render_engine ?? null} pending={pending} loading={renderAll.isPending} onRender={(engine) => renderAll.mutate(engine)} />
      </header>
      <div className="flex-1 min-h-0 flex">
        <Suspense fallback={<div className="p-6"><Spinner /></div>}>
          {active === 'script' && <ScriptTab pid={id} project={project.data} />}
          {active === 'timeline' && <TimelineTab pid={id} />}
          {active === 'mix' && <MixTab pid={id} />}
          {active === 'export' && <ExportTab pid={id} />}
          {active === 'video' && <VideoTab pid={id} />}
          {active === 'ai' && <AiWriter pid={id} onDone={() => { setActive('script'); navigate({ name: 'project', id, tab: 'script' }) }} />}
        </Suspense>
      </div>
    </div>
  )
}
