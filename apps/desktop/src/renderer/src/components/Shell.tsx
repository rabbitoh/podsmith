import { lazy, Suspense, useEffect, useState, type ReactNode } from 'react'
import { api, errorMessage } from '../api/client'
import { toast, useUi, type Route } from '../stores/ui'
import { usePlayback, type GpuSnapshot } from '../stores/playback'
import { useActiveJobs, useHealth } from '../api/queries'
import { Icon } from './icons'
import { cx, Spinner } from './ui'
import { Toasts } from './Toasts'
import { JobsDrawer } from '../features/jobs/JobsDrawer'

const HomePage = lazy(() => import('../features/home/HomePage'))
const VoiceLibrary = lazy(() => import('../features/voices/VoiceLibrary'))
const CloneWizard = lazy(() => import('../features/voices/CloneWizard'))
const DesignStudio = lazy(() => import('../features/voices/DesignStudio'))
const ProjectPage = lazy(() => import('../features/project/ProjectPage'))
const SequenceList = lazy(() => import('../features/sequences/SequenceList'))
const SequencePage = lazy(() => import('../features/sequences/SequencePage'))
const ImagesPage = lazy(() => import('../features/images/ImagesPage'))
const CharactersPage = lazy(() => import('../features/characters/CharactersPage'))
const SettingsPage = lazy(() => import('../features/settings/SettingsPage'))
const FirstRunWizard = lazy(() => import('../features/settings/FirstRunWizard'))

function page(route: Route): ReactNode {
  switch (route.name) {
    case 'home':
      return <HomePage />
    case 'voices':
      return <VoiceLibrary />
    case 'voice-clone':
      return <CloneWizard />
    case 'voice-design':
      return <DesignStudio />
    case 'project':
      return <ProjectPage key={route.id} id={route.id} tab={route.tab ?? 'script'} />
    case 'videos':
      return <SequenceList />
    case 'sequence':
      return <SequencePage key={route.id} id={route.id} />
    case 'images':
      return <ImagesPage />
    case 'characters':
      return <CharactersPage />
    case 'settings':
      return <SettingsPage tab={route.tab} />
    case 'first-run':
      return <FirstRunWizard />
  }
}

function NavItem({ icon, label, active, onClick }: { icon: ReactNode; label: string; active: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      aria-current={active ? 'page' : undefined}
      className={cx(
        'w-full flex flex-col items-center gap-1 py-2.5 rounded-md text-[11px]',
        active ? 'text-accent bg-surface-2' : 'text-muted hover:text-text hover:bg-surface-2'
      )}
    >
      {icon}
      {label}
    </button>
  )
}

export function Shell() {
  const route = useUi((s) => s.route)
  const navigate = useUi((s) => s.navigate)
  const top = route.name === 'project' ? 'home' : route.name.startsWith('voice') ? 'voices' : route.name === 'sequence' ? 'videos' : route.name

  if (route.name === 'first-run') {
    return (
      <Suspense fallback={<CenteredSpinner />}>
        {page(route)}
        <Toasts />
      </Suspense>
    )
  }

  return (
    <div className="h-full flex flex-col">
      <div className="flex-1 flex min-h-0">
        <nav className="w-[72px] shrink-0 border-r border-border bg-surface flex flex-col items-center gap-1 p-2" aria-label="Main">
          <div className="mb-3 mt-1">
            <svg width="30" height="30" viewBox="0 0 40 40" aria-label="Podsmith">
              <rect width="40" height="40" rx="10" fill="var(--accent)" />
              <path d="M11 26V14M16 30V10M21 24V16M26 28V12M31 22V18" stroke="var(--accent-contrast)" strokeWidth="3" strokeLinecap="round" />
            </svg>
          </div>
          <NavItem icon={<Icon.Home size={18} />} label="Projects" active={top === 'home'} onClick={() => navigate({ name: 'home' })} />
          <NavItem icon={<Icon.Voices size={18} />} label="Voices" active={top === 'voices'} onClick={() => navigate({ name: 'voices' })} />
          <NavItem icon={<Icon.Film size={18} />} label="Videos" active={top === 'videos'} onClick={() => navigate({ name: 'videos' })} />
          <NavItem icon={<Icon.Image size={18} />} label="Images" active={top === 'images'} onClick={() => navigate({ name: 'images' })} />
          <NavItem icon={<Icon.Person size={18} />} label="Characters" active={top === 'characters'} onClick={() => navigate({ name: 'characters' })} />
          <div className="flex-1" />
          <NavItem icon={<Icon.Settings size={18} />} label="Settings" active={top === 'settings'} onClick={() => navigate({ name: 'settings' })} />
        </nav>
        <main className="flex-1 min-w-0 min-h-0 flex flex-col">
          <Suspense fallback={<CenteredSpinner />}>{page(route)}</Suspense>
        </main>
        <JobsDrawer />
      </div>
      <StatusBar />
      <Toasts />
    </div>
  )
}

function CenteredSpinner() {
  return (
    <div className="flex-1 h-full flex items-center justify-center text-muted">
      <Spinner />
    </div>
  )
}

/** Stop the speech engines so their models leave the GPU (e.g. before using ComfyUI); they restart when needed. */
function EjectButton() {
  const [busy, setBusy] = useState(false)
  return (
    <button
      className="flex items-center gap-1 hover:text-text disabled:opacity-50"
      title="Unload Podsmith's speech models and free their GPU memory. They load again on the next render."
      disabled={busy}
      onClick={async () => {
        setBusy(true)
        try {
          const r = await api.post<{ ejected: boolean; busy: boolean } & GpuSnapshot>('/engines/eject')
          usePlayback.getState().setGpu(r)
          if (r.busy) toast.info('A job is using the GPU', 'Try again when it finishes.')
          else toast.success('Speech models ejected', 'GPU memory freed.')
        } catch (e) {
          toast.error('Could not eject', errorMessage(e))
        } finally {
          setBusy(false)
        }
      }}
    >
      <Icon.Eject size={12} /> Eject
    </button>
  )
}

function StatusBar() {
  const health = useHealth()
  const jobs = useActiveJobs()
  const gpu = usePlayback((s) => s.gpu)
  const setJobsOpen = useUi((s) => s.setJobsOpen)
  const jobsOpen = useUi((s) => s.jobsOpen)
  const active = jobs.data ?? []
  const running = active.find((j) => j.status === 'running')
  const h = health.data
  const loaded = gpu?.loaded.map((l) => `${l.engine}/${l.model}`).join(', ')
  const holding = Boolean(gpu?.loaded.length || gpu?.workers?.length)
  useEffect(() => {
    // GPU state arrives by websocket on change; fetch it once so a reloaded window knows what's loaded
    if (!usePlayback.getState().gpu) void api.get<GpuSnapshot>('/gpu').then((g) => usePlayback.getState().setGpu(g)).catch(() => undefined)
  }, [])
  return (
    <footer className="h-7 shrink-0 border-t border-border bg-surface flex items-center gap-4 px-3 text-[11px] text-muted" role="status">
      <span className="flex items-center gap-1.5">
        <span className={cx('h-2 w-2 rounded-full', h ? 'bg-success' : health.isError ? 'bg-danger' : 'bg-warning')} />
        {h ? 'Backend connected' : health.isError ? 'Backend unreachable' : 'Connecting…'}
      </span>
      {h?.gpu && (
        <span className="flex items-center gap-1.5" title={loaded ? `Loaded: ${loaded}` : undefined}>
          <Icon.Cpu size={12} /> GPU: {h.gpu.name} · {Math.round((gpu?.gpu?.vram_used_mb ?? h.gpu.vram_used_mb) / 1024)}/
          {Math.round(h.gpu.vram_total_mb / 1024)} GB
        </span>
      )}
      {h && <span>FFmpeg {h.ffmpeg ? '✓' : '✗'}</span>}
      {loaded && <span className="truncate max-w-[320px]">Loaded: {loaded}</span>}
      {holding && <EjectButton />}
      <div className="flex-1" />
      <button className={cx('flex items-center gap-1.5 hover:text-text', jobsOpen && 'text-accent')} onClick={() => setJobsOpen(!jobsOpen)}>
        {active.length > 0 ? <Spinner size={11} /> : <Icon.Jobs size={12} />}
        {active.length > 0 ? `${active.length} job${active.length === 1 ? '' : 's'}${running?.message ? ` · ${running.message}` : ''}` : 'No active jobs'}
      </button>
    </footer>
  )
}
