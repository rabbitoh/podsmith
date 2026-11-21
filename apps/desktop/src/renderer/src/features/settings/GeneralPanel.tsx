import { useEffect, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage } from '../../api/client'
import { useEngines, useHealth, useSettings } from '../../api/queries'
import type { Settings } from '../../api/types'
import { Button, Field, Input, Section, Select, Slider, Textarea } from '../../components/ui'
import { toast } from '../../stores/ui'

export function GeneralPanel() {
  const settings = useSettings()
  const health = useHealth()
  const engines = useEngines()
  const qc = useQueryClient()
  const [draft, setDraft] = useState<Settings | null>(null)
  const [dataDir, setDataDir] = useState('')

  useEffect(() => {
    if (settings.data) setDraft(settings.data)
  }, [settings.data])
  useEffect(() => {
    void window.podsmith.getConfig().then((c) => setDataDir(c.dataDir))
  }, [])

  const save = useMutation({
    mutationFn: (s: Partial<Settings>) => api.put<Settings>('/settings', s),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['settings'] })
      toast.success('Settings saved')
    },
    onError: (e) => toast.error('Could not save settings', errorMessage(e))
  })

  if (!draft) return null
  const ttsEngines = (engines.data ?? []).filter((e) => e.kind !== 'tools' && e.capabilities?.clone)

  return (
    <div className="max-w-3xl flex flex-col gap-4">
      <h2 className="text-lg font-semibold">General &amp; audio</h2>
      <Section title="Data location">
        <div className="flex flex-col gap-3">
          <Field label="Data folder" hint="Voices, projects, models and Python environments live here. Changing it restarts the engine; existing data is not moved.">
            <div className="flex gap-2">
              <Input value={dataDir} readOnly className="flex-1 mono text-xs" />
              <Button
                onClick={async () => {
                  const dir = await window.podsmith.chooseFolder('Choose Podsmith data folder')
                  if (dir) {
                    await window.podsmith.setDataDir(dir)
                    setDataDir(dir)
                    toast.info('Data folder changed — engine restarting')
                  }
                }}
              >
                Change…
              </Button>
              <Button variant="ghost" onClick={() => void window.podsmith.openPath(dataDir)}>
                Open
              </Button>
            </div>
          </Field>
          <div className="text-xs text-muted">Backend data dir: <span className="mono">{health.data?.data_dir}</span></div>
        </div>
      </Section>
      <Section title="Defaults">
        <div className="grid grid-cols-2 gap-4">
          <Field label="Default engine for new voices">
            <Select
              value={draft.default_engine}
              onChange={(v) => setDraft({ ...draft, default_engine: v })}
              options={ttsEngines.map((e) => ({ value: e.id, label: `${e.name}${e.status === 'not_installed' ? ' (not installed)' : ''}` }))}
            />
          </Field>
          <Field label="Audition text (voice previews)" className="col-span-2">
            <Textarea rows={3} value={draft.audition_text} onChange={(e) => setDraft({ ...draft, audition_text: e.target.value })} />
          </Field>
        </div>
      </Section>
      <Section title="Automatic quality checks">
        <div className="flex flex-col gap-3">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={draft.qa.enabled} onChange={(e) => setDraft({ ...draft, qa: { ...draft.qa, enabled: e.target.checked } })} />
            Transcribe every rendered line and retry takes that fail (needs the Tools engine)
          </label>
          <Slider label="Max retries" min={0} max={5} step={1} value={draft.qa.max_retries} format={(v) => String(v)} onChange={(v) => setDraft({ ...draft, qa: { ...draft.qa, max_retries: v } })} />
          <Slider label="Max WER" min={0.05} max={0.5} step={0.01} value={draft.qa.wer_max} format={(v) => `${Math.round(v * 100)}%`} onChange={(v) => setDraft({ ...draft, qa: { ...draft.qa, wer_max: v } })} />
        </div>
      </Section>
      <div className="flex justify-end">
        <Button variant="primary" loading={save.isPending} onClick={() => save.mutate({ default_engine: draft.default_engine, audition_text: draft.audition_text, qa: draft.qa })}>
          Save
        </Button>
      </div>
    </div>
  )
}
