import { useEffect, useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, errorMessage } from '../../api/client'
import { Badge, Button, ErrorBox, Field, Input, Section } from '../../components/ui'
import { toast } from '../../stores/ui'

export interface ComfyStatus {
  ok: boolean
  url: string
  error?: string
  version?: string
  gpu?: string
  vram_free_mb?: number
  missing_models?: string[]
  missing_nodes?: string[]
}

/** Is ComfyUI reachable with the LTX-2.3 models? Polls every 10 s until it is. */
export function useComfyStatus(url: string | undefined) {
  return useQuery({
    queryKey: ['video', 'status', url],
    queryFn: () => api.get<ComfyStatus>('/video/status'),
    enabled: url !== undefined,
    refetchInterval: (q) => (q.state.data?.ok ? false : 10000)
  })
}

/** ComfyUI address, connection check and what's missing. Shared by the Video tab and video sequences. */
export function ComfyPanel({ url, intro, onSaved }: { url: string; intro: ReactNode; onSaved?: () => void }) {
  const [value, setValue] = useState(url)
  const [saving, setSaving] = useState(false)
  const status = useComfyStatus(url)
  useEffect(() => setValue(url), [url])
  const st = status.data
  return (
    <Section title="ComfyUI">
      <div className="flex flex-col gap-3">
        <p className="text-sm text-muted">{intro}</p>
        <div className="flex gap-2 items-end">
          <Field label="Address" className="flex-1">
            <Input value={value} onChange={(e) => setValue(e.target.value)} placeholder="http://127.0.0.1:8188" />
          </Field>
          <Button
            onClick={async () => {
              setSaving(true)
              try {
                if (value !== url) await api.put('/video/comfy-url', { url: value })
                onSaved?.()
                await status.refetch()
              } catch (e) {
                toast.error('Could not save', errorMessage(e))
              } finally {
                setSaving(false)
              }
            }}
            loading={saving || status.isFetching}
          >
            Check
          </Button>
        </div>
        {st && !st.ok && st.error && (
          <ErrorBox title="ComfyUI not reachable" message={`${st.error} Comfy Desktop listens on 8000 or 8188 — check Settings → Server in ComfyUI.`} onRetry={() => void status.refetch()} />
        )}
        {st?.ok === false && !st.error && (
          <div className="text-sm text-warning flex flex-col gap-1">
            <div>ComfyUI is running but is missing what this needs. Open the “LTX-2.3: Image Audio to Video” template in ComfyUI to download the models.</div>
            {[...(st.missing_models ?? []), ...(st.missing_nodes ?? [])].map((m) => (
              <div key={m} className="mono text-xs">
                • {m}
              </div>
            ))}
          </div>
        )}
        {st?.ok && (
          <div className="flex gap-2 flex-wrap">
            <Badge tone="success">Connected</Badge>
            {st.version && <Badge>ComfyUI {st.version}</Badge>}
            {st.gpu && <Badge>{st.gpu.replace(/^cuda:\d+\s*/, '').split(' : ')[0]}</Badge>}
            <Badge>LTX-2.3 models ready</Badge>
          </div>
        )}
      </div>
    </Section>
  )
}
