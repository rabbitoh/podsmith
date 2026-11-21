import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage } from '../../api/client'
import { useSettings } from '../../api/queries'
import type { Settings } from '../../api/types'
import { Badge, Button, ErrorBox, Field, Input, Section, Select } from '../../components/ui'
import { toast } from '../../stores/ui'

export function LlmPanel() {
  const settings = useSettings()
  const qc = useQueryClient()
  const [llm, setLlm] = useState<Settings['llm'] | null>(null)
  const [key, setKey] = useState('')
  const [hasKey, setHasKey] = useState(false)
  const presets = useQuery({ queryKey: ['ai', 'presets'], queryFn: () => api.get<{ claude_models: string[] }>('/ai/presets') })
  const ollama = useQuery({
    queryKey: ['ollama', llm?.ollama_host],
    queryFn: () => api.get<{ name: string; size_gb: number; parameter_size?: string }[]>('/ai/ollama/models'),
    enabled: Boolean(llm),
    retry: false
  })

  useEffect(() => {
    if (settings.data) setLlm(settings.data.llm)
  }, [settings.data])
  useEffect(() => {
    void window.podsmith.secrets.status().then((s) => setHasKey(s.anthropic))
  }, [])

  const save = useMutation({
    mutationFn: (v: Settings['llm']) => api.put('/settings', { llm: v }),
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
        <Select
          value={llm.provider}
          onChange={(v) => setLlm({ ...llm, provider: v as 'claude' | 'ollama' })}
          options={[
            { value: 'claude', label: 'Claude (Anthropic API) — best quality, small cost per script' },
            { value: 'ollama', label: 'Ollama (local) — free and offline, shares your GPU' }
          ]}
        />
      </Section>
      <Section title="Claude">
        <div className="flex flex-col gap-3">
          <Field label="API key" hint="Stored encrypted with Windows DPAPI via Electron safeStorage; never written in plain text.">
            <div className="flex gap-2 items-center">
              <Input type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder={hasKey ? '•••••••• (saved)' : 'sk-ant-…'} className="flex-1" />
              <Button
                onClick={async () => {
                  try {
                    const r = await window.podsmith.secrets.setAnthropic(key.trim() || null)
                    setHasKey(r.anthropic)
                    setKey('')
                    toast.success(r.anthropic ? 'API key saved' : 'API key removed')
                    void qc.invalidateQueries({ queryKey: ['health'] })
                  } catch (e) {
                    toast.error('Could not store key', errorMessage(e))
                  }
                }}
              >
                {key.trim() ? 'Save key' : hasKey ? 'Remove key' : 'Save'}
              </Button>
              {hasKey && <Badge tone="success">Key stored</Badge>}
            </div>
          </Field>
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
      <Section title="Ollama">
        <div className="flex flex-col gap-3">
          <Field label="Host">
            <Input value={llm.ollama_host} onChange={(e) => setLlm({ ...llm, ollama_host: e.target.value })} />
          </Field>
          {ollama.isError ? (
            <ErrorBox title="Ollama not reachable" message={errorMessage(ollama.error)} onRetry={() => void ollama.refetch()} />
          ) : (
            <Field label="Model" hint="A 14B–32B instruct model writes good scripts on a 16 GB GPU. TTS models are unloaded while it runs.">
              <Select
                value={llm.ollama_model}
                onChange={(v) => setLlm({ ...llm, ollama_model: v })}
                options={[{ value: '', label: '— choose —' }, ...(ollama.data ?? []).map((m) => ({ value: m.name, label: `${m.name}${m.parameter_size ? ` · ${m.parameter_size}` : ''} · ${m.size_gb} GB` }))]}
              />
            </Field>
          )}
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
