/** Character effects for a voice: presets plus pitch, formant and reverb, auditioned before saving. */
import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage, fileUrl } from '../../api/client'
import type { EffectPreset, Voice, VoiceEffects } from '../../api/types'
import { Icon } from '../../components/icons'
import { Button, Chip, Select, Slider } from '../../components/ui'
import { Waveform } from '../../components/Waveform'
import { toast } from '../../stores/ui'

const NONE: VoiceEffects = { preset: 'none', pitch: 0, formant: 'auto', reverb: 0 }

export function VoiceEffectsPanel({ voice }: { voice: Voice }) {
  const qc = useQueryClient()
  const presets = useQuery({ queryKey: ['effect-presets'], queryFn: () => api.get<EffectPreset[]>('/voices/effects/presets') })
  const [fx, setFx] = useState<VoiceEffects>(voice.effects ?? NONE)
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  useEffect(() => setFx(voice.effects ?? NONE), [voice.id, voice.effects])
  const saved = JSON.stringify(voice.effects ?? NONE) === JSON.stringify(fx)

  const preview = useMutation({
    mutationFn: () => api.post<{ url: string }>(`/voices/${voice.id}/effects/preview`, { effects: fx }),
    onSuccess: (r) => setPreviewUrl(r.url),
    onError: (e) => toast.error('Preview failed', errorMessage(e))
  })
  const save = useMutation({
    mutationFn: () => api.patch<Voice>(`/voices/${voice.id}`, { effects: fx }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['voices'] })
      toast.success(fx.preset === 'none' && !fx.pitch && !fx.reverb ? 'Effects removed' : 'Effects saved', 'Lines using this voice update in the background; no re-rendering needed.')
    },
    onError: (e) => toast.error('Could not save effects', errorMessage(e))
  })

  const pick = (p: EffectPreset): void => {
    setFx({ preset: p.id, pitch: p.pitch, formant: 'auto', reverb: p.reverb })
    setPreviewUrl(null)
  }

  return (
    <div className="flex flex-col gap-3 border-t border-border pt-4" aria-label="Voice effects">
      <div className="text-sm font-medium">Character effects</div>
      <div className="text-xs text-muted">
        Push the voice past human range: giants, goblins, spirits, constructs. Applied to every line in this voice; your
        original takes are kept.
      </div>
      <div className="flex flex-wrap gap-1.5">
        {(presets.data ?? []).map((p) => (
          <Chip key={p.id} active={fx.preset === p.id} onClick={() => pick(p)}>
            {p.label}
          </Chip>
        ))}
      </div>
      <Slider label="Pitch" min={-12} max={12} step={0.5} value={fx.pitch} onChange={(v) => setFx({ ...fx, pitch: v })} format={(v) => `${v > 0 ? '+' : ''}${v} st`} />
      <Slider label="Reverb" min={0} max={1} step={0.05} value={fx.reverb} onChange={(v) => setFx({ ...fx, reverb: v })} format={(v) => `${Math.round(v * 100)}%`} />
      <div className="flex items-center gap-2">
        <span className="text-xs text-muted w-20">Body size</span>
        <Select
          className="flex-1"
          ariaLabel="Body size"
          value={fx.formant}
          onChange={(v) => setFx({ ...fx, formant: v as VoiceEffects['formant'] })}
          options={[
            { value: 'auto', label: 'Preset default' },
            { value: 'shifted', label: 'Changes with pitch (bigger / smaller creature)' },
            { value: 'preserved', label: 'Natural (only the pitch changes)' }
          ]}
        />
      </div>
      <div className="flex gap-2">
        <Button size="sm" icon={<Icon.Play size={12} />} loading={preview.isPending} onClick={() => preview.mutate()}>
          Preview
        </Button>
        <Button size="sm" variant="primary" disabled={saved} loading={save.isPending} onClick={() => save.mutate()}>
          Save effects
        </Button>
        {!saved && <span className="text-xs text-warning self-center">Not saved</span>}
      </div>
      {previewUrl && <Waveform url={fileUrl(previewUrl)} height={40} label="effects preview" />}
    </div>
  )
}
