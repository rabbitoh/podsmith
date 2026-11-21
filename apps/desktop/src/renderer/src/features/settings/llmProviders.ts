import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import type { LlmProvider, Settings } from '../../api/types'

export type LocalOpenAi = 'lmstudio' | 'unsloth'

export interface LocalModel {
  name: string
  label: string
}

export const PROVIDERS: { value: LlmProvider; short: string; label: string }[] = [
  { value: 'claude', short: 'Claude (API)', label: 'Claude (Anthropic API) — best quality, small cost per script' },
  { value: 'lmstudio', short: 'LM Studio', label: 'LM Studio (local) — free and offline, shares your GPU' },
  { value: 'unsloth', short: 'Unsloth Studio', label: 'Unsloth Studio (local) — free and offline, shares your GPU' },
  { value: 'ollama', short: 'Ollama (local)', label: 'Ollama (local) — free and offline, shares your GPU' }
]

export const isLocal = (p: LlmProvider): boolean => p !== 'claude'

/** The model saved in Settings for a provider. */
export function defaultModel(llm: Settings['llm'] | undefined, p: LlmProvider): string {
  if (!llm) return p === 'claude' ? 'claude-opus-5-5' : ''
  if (p === 'claude') return llm.claude_model
  return llm[`${p}_model`] ?? ''
}

/** Models offered by a local server. ``hostKey`` is an address to try (LM Studio / Unsloth) and refetches on edit. */
export function useLocalModels(p: LlmProvider, hostKey?: string, enabled = true) {
  return useQuery({
    queryKey: ['ai', 'local-models', p, hostKey],
    queryFn: async (): Promise<LocalModel[]> => {
      if (p === 'ollama') {
        const ms = await api.get<{ name: string; size_gb: number; parameter_size?: string }[]>('/ai/ollama/models')
        return ms.map((m) => ({ name: m.name, label: `${m.name}${m.parameter_size ? ` · ${m.parameter_size}` : ''} · ${m.size_gb} GB` }))
      }
      const q = hostKey ? `?url=${encodeURIComponent(hostKey)}` : ''
      const ms = await api.get<{ name: string; loaded?: boolean | null }[]>(`/ai/local/${p}/models${q}`)
      return ms.map((m) => ({ name: m.name, label: m.loaded ? `${m.name} · loaded` : m.name }))
    },
    enabled: enabled && isLocal(p),
    retry: false
  })
}
