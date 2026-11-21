import { useEffect, useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import { useEngines, useHealth, waitForJob } from '../../api/queries'
import { useShowMock } from '../../api/useShowMock'
import type { Job } from '../../api/types'
import { Logo } from '../../App'
import { Icon } from '../../components/icons'
import { Badge, Button, ErrorBox, Input, Progress, Spinner, cx } from '../../components/ui'
import { usePlayback } from '../../stores/playback'
import { useUi } from '../../stores/ui'

type Step = 'welcome' | 'system' | 'engines' | 'install' | 'voices' | 'done'
const ORDER: Step[] = ['welcome', 'system', 'engines', 'install', 'voices', 'done']
const RECOMMENDED = new Set(['qwen3', 'tools'])

export default function FirstRunWizard() {
  const navigate = useUi((s) => s.navigate)
  const qc = useQueryClient()
  const health = useHealth()
  const engines = useEngines()
  const play = usePlayback((s) => s.play)
  const [step, setStep] = useState<Step>('welcome')
  const [dataDir, setDataDir] = useState('')
  const [ffmpegBusy, setFfmpegBusy] = useState(false)
  const [ffmpegMsg, setFfmpegMsg] = useState<string | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set(RECOMMENDED))
  const [progress, setProgress] = useState<Record<string, { job?: Job; error?: string; done?: boolean; test?: string }>>({})
  const [installing, setInstalling] = useState(false)
  const [starter, setStarter] = useState<{ job?: Job; error?: string; done?: boolean }>({})

  useEffect(() => {
    void window.podsmith.getConfig().then((c) => setDataDir(c.dataDir))
  }, [])

  const showMock = useShowMock() // dev builds and e2e only; installs never offer the mock engine
  const list = useMemo(() => (engines.data ?? []).filter((e) => showMock || e.kind !== 'mock'), [engines.data, showMock])
  const totalGb = list.filter((e) => selected.has(e.id) && e.status === 'not_installed').reduce((a, e) => a + (e.download_gb ?? 0), 0)

  const installAll = async (): Promise<void> => {
    setInstalling(true)
    for (const e of list.filter((x) => selected.has(x.id))) {
      try {
        if (e.status === 'not_installed' || e.status === 'unavailable') {
          const { job_id } = await api.post<{ job_id: string }>(`/engines/${e.id}/install`)
          await waitForJob(job_id, (j) => setProgress((p) => ({ ...p, [e.id]: { ...p[e.id], job: j } })))
        }
        // every engine is self-tested (speech engines render audio; the tools engine checks it can load)
        const { job_id } = await api.post<{ job_id: string }>(`/engines/${e.id}/selftest`)
        const j = await waitForJob(job_id, (jj) => setProgress((p) => ({ ...p, [e.id]: { ...p[e.id], job: jj } })))
        setProgress((p) => ({ ...p, [e.id]: { ...p[e.id], done: true, test: j.result?.url as string | undefined } }))
      } catch (err) {
        setProgress((p) => ({ ...p, [e.id]: { ...p[e.id], error: errorMessage(err) } }))
      }
      void qc.invalidateQueries({ queryKey: ['engines'] })
    }
    setInstalling(false)
  }

  const makeStarters = async (): Promise<void> => {
    try {
      const { job_id } = await api.post<{ job_id: string }>('/voices/starter', { engine: 'qwen3' })
      await waitForJob(job_id, (j) => setStarter({ job: j }))
      setStarter({ done: true })
      void qc.invalidateQueries({ queryKey: ['voices'] })
    } catch (e) {
      setStarter({ error: errorMessage(e) })
    }
  }

  const finish = async (): Promise<void> => {
    await api.put('/settings', { first_run_complete: true })
    await window.podsmith.setFirstRunDone(true)
    navigate({ name: 'home' })
  }

  const h = health.data
  const qwenReady = (engines.data ?? []).some((e) => e.id === 'qwen3' && (e.status === 'available' || e.status === 'running'))
  const idx = ORDER.indexOf(step)

  return (
    <div className="h-full overflow-auto flex items-start justify-center py-12">
      <div className="w-[720px] flex flex-col gap-6">
        <Logo />
        <ol className="flex gap-1.5" aria-label="Setup steps">
          {ORDER.slice(0, -1).map((s, i) => (
            <li key={s} className={cx('h-1.5 flex-1 rounded-full', i <= idx ? 'bg-accent' : 'bg-surface-3')} />
          ))}
        </ol>

        {step === 'welcome' && (
          <section className="flex flex-col gap-4">
            <h1 className="text-xl font-semibold">Welcome to Podsmith</h1>
            <p className="text-muted">
              Podsmith runs voice cloning, voice design and podcast production entirely on your own GPU. Let's set up where your voices, projects and AI models live — models need roughly 15–60 GB depending on which engines you choose.
            </p>
            <div className="flex gap-2 items-center">
              <Input value={dataDir} readOnly className="flex-1 mono text-xs" aria-label="Data folder" />
              <Button
                onClick={async () => {
                  const dir = await window.podsmith.chooseFolder('Choose Podsmith data folder')
                  if (dir) {
                    const cfg = await window.podsmith.setDataDir(dir)
                    setDataDir(cfg.dataDir)
                  }
                }}
              >
                Change…
              </Button>
            </div>
            <div className="flex justify-end">
              <Button variant="primary" onClick={() => setStep('system')}>
                Continue
              </Button>
            </div>
          </section>
        )}

        {step === 'system' && (
          <section className="flex flex-col gap-4">
            <h1 className="text-xl font-semibold">System check</h1>
            {!h ? (
              <Spinner />
            ) : (
              <div className="flex flex-col gap-2">
                <Check ok={Boolean(h.gpu)} label={h.gpu ? `${h.gpu.name} — ${(h.gpu.vram_total_mb / 1024).toFixed(0)} GB VRAM` : 'No NVIDIA GPU detected'} hint={h.gpu ? undefined : 'Podsmith needs an NVIDIA GPU with recent drivers.'} />
                <Check ok={h.ffmpeg} label={h.ffmpeg ? `FFmpeg found (${h.ffmpeg_version?.split(' ').slice(0, 3).join(' ')})` : 'FFmpeg not found'}>
                  {!h.ffmpeg && (
                    <Button
                      size="sm"
                      loading={ffmpegBusy}
                      onClick={async () => {
                        setFfmpegBusy(true)
                        const r = await window.podsmith.installFfmpeg()
                        setFfmpegBusy(false)
                        setFfmpegMsg(r.ok ? 'Installed — restarting the engine…' : `winget failed: ${r.output}`)
                        if (r.ok) {
                          await window.podsmith.restartBackend()
                          setTimeout(() => window.location.reload(), 4000)
                        }
                      }}
                    >
                      Install FFmpeg (winget)
                    </Button>
                  )}
                </Check>
                {ffmpegMsg && <div className="text-xs text-muted whitespace-pre-wrap">{ffmpegMsg}</div>}
                <Check ok label={`Data folder: ${h.data_dir}`} />
              </div>
            )}
            <div className="flex justify-between">
              <Button variant="ghost" onClick={() => setStep('welcome')}>
                Back
              </Button>
              <Button variant="primary" disabled={!h?.ffmpeg} onClick={() => setStep('engines')}>
                Continue
              </Button>
            </div>
          </section>
        )}

        {step === 'engines' && (
          <section className="flex flex-col gap-4">
            <h1 className="text-xl font-semibold">Choose speech engines</h1>
            <p className="text-muted text-sm">All are licensed for commercial use. You can add more later from Settings → Engines.</p>
            <div className="flex flex-col gap-2">
              {list.map((e) => (
                <label key={e.id} className={cx('flex items-start gap-3 rounded-lg border p-3 cursor-pointer', selected.has(e.id) ? 'border-accent bg-accent/5' : 'border-border')}>
                  <input
                    type="checkbox"
                    className="mt-1"
                    checked={selected.has(e.id)}
                    onChange={(ev) => {
                      const next = new Set(selected)
                      if (ev.target.checked) next.add(e.id)
                      else next.delete(e.id)
                      setSelected(next)
                    }}
                  />
                  <div className="flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-semibold">{e.name}</span>
                      {RECOMMENDED.has(e.id) && <Badge tone="accent">Recommended</Badge>}
                      {e.experimental && <Badge tone="warning">Experimental</Badge>}
                      {e.watermark && <Badge>Watermarked ({e.watermark})</Badge>}
                      {e.licence && <Badge tone="info">{e.licence}</Badge>}
                      {e.status !== 'not_installed' && <Badge tone="success">{e.status}</Badge>}
                    </div>
                    <div className="text-xs text-muted mt-1">{e.description}</div>
                  </div>
                  <span className="text-xs text-faint">{e.download_gb ? `~${e.download_gb} GB` : ''}</span>
                </label>
              ))}
            </div>
            <div className="flex justify-between items-center">
              <Button variant="ghost" onClick={() => setStep('system')}>
                Back
              </Button>
              <span className="text-xs text-muted">~{totalGb} GB to download (plus ~4 GB per Python environment)</span>
              <Button
                variant="primary"
                disabled={selected.size === 0}
                onClick={() => {
                  setStep('install')
                  void installAll()
                }}
              >
                Install
              </Button>
            </div>
          </section>
        )}

        {step === 'install' && (
          <section className="flex flex-col gap-4">
            <h1 className="text-xl font-semibold">Installing</h1>
            <p className="text-muted text-sm">This downloads Python environments and model weights; it can take a while on the first run. You can keep this window open.</p>
            {list
              .filter((e) => selected.has(e.id))
              .map((e) => {
                const p = progress[e.id]
                return (
                  <div key={e.id} className="rounded-lg border border-border bg-surface p-3 flex flex-col gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-medium flex-1">{e.name}</span>
                      {p?.done ? <Badge tone="success">Ready</Badge> : p?.error ? <Badge tone="danger">Failed</Badge> : p?.job ? <Spinner size={13} /> : <Badge>Waiting</Badge>}
                      {p?.test && (
                        <Button size="sm" variant="ghost" icon={<Icon.Play size={11} />} onClick={() => play(`wiz-${e.id}`, fileUrl(p.test))}>
                          Hear self-test
                        </Button>
                      )}
                    </div>
                    {p?.job && !p.done && !p.error && (
                      <>
                        <Progress value={p.job.status === 'running' ? p.job.progress : 0} />
                        <div className="text-xs text-muted">{p.job.message ?? p.job.status}</div>
                      </>
                    )}
                    {p?.error && <ErrorBox title={`${e.name} could not be installed`} message={p.error} />}
                  </div>
                )
              })}
            <div className="flex justify-end">
              <Button variant="primary" disabled={installing} onClick={() => setStep('voices')}>
                Continue
              </Button>
            </div>
          </section>
        )}

        {step === 'voices' && (
          <section className="flex flex-col gap-4">
            <h1 className="text-xl font-semibold">Starter voices</h1>
            <p className="text-muted text-sm">
              Podsmith can design four starter voices for you (Australian female and male hosts, a British narrator and an American guest). You can always clone your own or design more later.
            </p>
            {starter.job && !starter.done && (
              <div className="flex flex-col gap-1">
                <Progress value={starter.job.progress} />
                <div className="text-xs text-muted">{starter.job.message}</div>
              </div>
            )}
            {starter.done && <div className="text-sm text-success flex items-center gap-2"><Icon.Check /> Starter voices added to your library.</div>}
            {starter.error && <ErrorBox message={starter.error} />}
            <div className="flex justify-between">
              <Button variant="ghost" onClick={() => setStep('done')}>
                Skip
              </Button>
              <Button variant="primary" disabled={!qwenReady || Boolean(starter.job && !starter.done)} onClick={() => (starter.done ? setStep('done') : void makeStarters())}>
                {starter.done ? 'Continue' : 'Create starter voices'}
              </Button>
            </div>
            {!qwenReady && <div className="text-xs text-warning">Needs Qwen3-TTS installed.</div>}
          </section>
        )}

        {step === 'done' && (
          <section className="flex flex-col gap-4">
            <h1 className="text-xl font-semibold">You're ready</h1>
            <ul className="text-sm text-muted list-disc pl-5 flex flex-col gap-1">
              <li>Clone or design voices in the <b>Voice Library</b>.</li>
              <li>Create a <b>project</b>, add your cast, then write, import or AI-generate a script.</li>
              <li>Press <b>Render</b>, review on the <b>Timeline</b>, add music in <b>Mix</b>, and <b>Export</b>.</li>
            </ul>
            <div className="flex justify-end">
              <Button variant="primary" onClick={() => void finish()}>
                Open Podsmith
              </Button>
            </div>
          </section>
        )}
      </div>
    </div>
  )
}

function Check({ ok, label, hint, children }: { ok: boolean; label: string; hint?: string; children?: React.ReactNode }) {
  return (
    <div className="flex items-center gap-3 rounded-md border border-border bg-surface p-3">
      {ok ? <Icon.Check className="text-success" /> : <Icon.Alert className="text-warning" />}
      <div className="flex-1">
        <div className="text-sm">{label}</div>
        {hint && <div className="text-xs text-muted">{hint}</div>}
      </div>
      {children}
    </div>
  )
}
