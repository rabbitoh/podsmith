import { useEffect, useState, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage } from '../../api/client'
import { useSettings } from '../../api/queries'
import type { LlmProvider, Settings } from '../../api/types'
import { Badge, Button, ErrorBox, Field, Input, Section, Select } from '../../components/ui'
import { toast } from '../../stores/ui'
import { PROVIDERS, useLocalModels, type LocalOpenAi } from './llmProviders'

type Llm = Settings['llm']

function SecretField({ label, hint, placeholder, stored, onStore }: {
  label: string
  hint: string
  placeholder: string
  stored: boolean
  onStore: (key: string | null) => Promise<boolean>
}) {
  const [key, setKey] = useState('')
  return (
    <Field label={label} hint={hint}>
      <div className="flex gap-2 items-center">
        <Input type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder={stored ? '•••••••• (saved)' : placeholder} className="flex-1" />
        <Button
          onClick={async () => {
            try {
              const now = await onStore(key.trim() || null)
              setKey('')
              toast.success(now ? 'Key saved' : 'Key removed')
            } catch (e) {
              toast.error('Could not store key', errorMessage(e))
            }
          }}
        >
          {key.trim() ? 'Save key' : stored ? 'Remove key' : 'Save'}
        </Button>
        {stored && <Badge tone="success">Key stored</Badge>}
      </div>
    </Field>
  )
}

function ModelPicker({ provider, llm, setLlm, url, hint }: { provider: LlmProvider; llm: Llm; setLlm: (v: Llm) => void; url?: string; hint: string }) {
  const field = `${provider}_model` as 'ollama_model' | 'lmstudio_model' | 'unsloth_model'
  const name = PROVIDERS.find((p) => p.value === provider)?.short ?? provider
  const models = useLocalModels(provider, url)
  if (models.isError) return <ErrorBox title={`${name} not reachable`} message={errorMessage(models.error)} onRetry={() => void models.refetch()} />
  const current = llm[field]
  const options = (models.data ?? []).map((m) => ({ value: m.name, label: m.label }))
  if (current && !options.some((o) => o.value === current)) options.unshift({ value: current, label: `${current} (not listed)` })
  return (
    <Field label="Model" hint={hint}>
      <div className="flex gap-2 items-center">
        <Select value={current} onChange={(v) => setLlm({ ...llm, [field]: v })} options={[{ value: '', label: models.isLoading ? 'Loading…' : '— choose —' }, ...options]} className="flex-1" />
        <Button size="sm" onClick={() => void models.refetch()} loading={models.isFetching}>
          Refresh
        </Button>
      </div>
    </Field>
  )
}

function LocalOpenAiSection({ provider, llm, setLlm, children }: { provider: LocalOpenAi; llm: Llm; setLlm: (v: Llm) => void; children?: ReactNode }) {
  const urlField = `${provider}_url` as const
  const [probe, setProbe] = useState(llm[urlField])
  const lm = provider === 'lmstudio'
  return (
    <Section title={lm ? 'LM Studio' : 'Unsloth Studio'}>
      <div className="flex flex-col gap-3">
        <Field
          label="Server address"
          hint={lm ? 'Developer tab → Start Server in LM Studio (default port 1234).' : 'Shown in the console when Unsloth Studio starts (usually port 8888).'}
        >
          <Input value={llm[urlField]} onChange={(e) => setLlm({ ...llm, [urlField]: e.target.value })} onBlur={() => setProbe(llm[urlField])} />
        </Field>
        {children}
        <ModelPicker
          provider={provider}
          llm={llm}
          setLlm={setLlm}
          url={probe}
          hint={
            lm
              ? 'Downloaded models are listed; LM Studio loads the one you pick on demand. Load it with a context length of 32k+ for long episodes. It stays in VRAM afterwards, so eject it before rendering audio.'
              : 'Load the model in Unsloth Studio first. It stays in VRAM afterwards, so unload it before rendering audio.'
          }
        />
      </div>
    </Section>
  )
}

export function LlmPanel() {
  const settings = useSettings()
  const qc = useQueryClient()
  const [llm, setLlm] = useState<Llm | null>(null)
  const [secrets, setSecrets] = useState({ anthropic: false, unsloth: false })
  const presets = useQuery({ queryKey: ['ai', 'presets'], queryFn: () => api.get<{ claude_models: string[] }>('/ai/presets') })

  useEffect(() => {
    if (settings.data) setLlm(settings.data.llm)
  }, [settings.data])
  useEffect(() => {
    void window.podsmith.secrets.status().then(setSecrets)
  }, [])

  const save = useMutation({
    mutationFn: (v: Llm) => api.put('/settings', { llm: v }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['settings'] })
      toast.success('Saved')
    }
  })
  if (!llm) return null
  return (
    <div className="max-w-3xl flex flex-col gap-4">
      <h2 className="text-lg font-semibold">AI script writer</h2>
      <Section title="Default writer">
        <Select value={llm.provider} onChange={(v) => setLlm({ ...llm, provider: v as LlmProvider })} options={PROVIDERS.map((p) => ({ value: p.value, label: p.label }))} />
      </Section>
      <Section title="Claude">
        <div className="flex flex-col gap-3">
          <SecretField
            label="API key"
            hint="Stored encrypted with Windows DPAPI via Electron safeStorage; never written in plain text."
            placeholder="sk-ant-…"
            stored={secrets.anthropic}
            onStore={async (k) => {
              const r = await window.podsmith.secrets.setAnthropic(k)
              setSecrets(r)
              void qc.invalidateQueries({ queryKey: ['health'] })
              return r.anthropic
            }}
          />
          <div className="grid grid-cols-2 gap-3">
            <Field label="Model" hint="Opus 5.5 writes the best scripts; Sonnet 5.5 and Haiku 5.5 cost less.">
              <Select value={llm.claude_model} onChange={(v) => setLlm({ ...llm, claude_model: v })} options={(presets.data?.claude_models ?? ['claude-opus-5-5']).map((m) => ({ value: m, label: m }))} />
            </Field>
            <Field label="Effort" hint="Higher effort thinks longer (more tokens).">
              <Select value={llm.effort} onChange={(v) => setLlm({ ...llm, effort: v })} options={['low', 'medium', 'high', 'xhigh'].map((e) => ({ value: e, label: e }))} />
            </Field>
          </div>
        </div>
      </Section>
      <LocalOpenAiSection provider="lmstudio" llm={llm} setLlm={setLlm} />
      <LocalOpenAiSection provider="unsloth" llm={llm} setLlm={setLlm}>
        <SecretField
          label="API key"
          hint="Create one in Unsloth Studio → Settings → API. Stored encrypted like the Claude key."
          placeholder="sk-unsloth-…"
          stored={secrets.unsloth}
          onStore={async (k) => {
            const r = await window.podsmith.secrets.setUnsloth(k)
            setSecrets(r)
            void qc.invalidateQueries({ queryKey: ['ai', 'local-models', 'unsloth'] })
            return r.unsloth
          }}
        />
      </LocalOpenAiSection>
      <Section title="Ollama">
        <div className="flex flex-col gap-3">
          <Field label="Host">
            <Input value={llm.ollama_host} onChange={(e) => setLlm({ ...llm, ollama_host: e.target.value })} />
          </Field>
          <ModelPicker provider="ollama" llm={llm} setLlm={setLlm} url={llm.ollama_host} hint="A 14B–32B instruct model writes good scripts on a 16 GB GPU. TTS models are unloaded while it runs." />
        </div>
      </Section>
      <div className="flex justify-end">
        <Button variant="primary" loading={save.isPending} onClick={() => save.mutate(llm)}>
          Save
        </Button>
      </div>
    </div>
  )
}
