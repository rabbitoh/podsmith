/** Scene mode in the Script tab (MASTER_PROMPT §8.8): render a block of lines as one MOSS-TTSD pass. */
import { useEffect } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage } from '../../api/client'
import { useScenes } from '../../api/hooks'
import type { Scene } from '../../api/types'
import { Icon } from '../../components/icons'
import { Badge, Button, IconButton, fmtMs } from '../../components/ui'
import { toast } from '../../stores/ui'
import { flushScript } from '../project/useScript'

function useRenderScene(pid: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (lineIds: string[]) => {
      await flushScript(pid, qc)
      return api.post<{ scene: Scene; job_id: string }>(`/projects/${pid}/scenes`, { line_ids: lineIds })
    },
    onSuccess: () => {
      toast.success('Rendering scene', 'One pass for the whole block; it replaces these lines on the timeline when ready.')
      void qc.invalidateQueries({ queryKey: ['project', pid, 'scenes'] })
    },
    onError: (e) => toast.error('Cannot render scene', errorMessage(e))
  })
}

/** "Render as scene" for the current multi-selection; disabled with the reason when the block is not eligible. */
export function SceneButton({ pid, lineIds }: { pid: string; lineIds: string[] }) {
  const key = [...lineIds].sort().join(',')
  const check = useQuery({
    queryKey: ['project', pid, 'scene-check', key],
    queryFn: () => api.post<{ ok: boolean; errors: string[] }>(`/projects/${pid}/scenes/check`, { line_ids: lineIds }),
    enabled: lineIds.length >= 2
  })
  const render = useRenderScene(pid)
  const reason = check.data && !check.data.ok ? check.data.errors[0] : undefined
  return (
    <Button
      size="sm"
      icon={<Icon.Layers size={13} />}
      disabled={!check.data?.ok || render.isPending}
      title={reason ?? 'Render these lines together with MOSS-TTSD for natural turn-taking (experimental)'}
      onClick={() => render.mutate(lineIds)}
    >
      Render as scene
    </Button>
  )
}

function sceneStatus(sc: Scene): { label: string; tone: 'neutral' | 'accent' | 'success' | 'warning' | 'danger' } {
  if (sc.status === 'queued' || sc.status === 'rendering') return { label: sc.status === 'queued' ? 'Queued' : 'Rendering…', tone: 'accent' }
  if (sc.status === 'error') return { label: 'Failed', tone: 'danger' }
  if (sc.stale) return { label: 'Out of date', tone: 'warning' }
  if (sc.qa && !sc.qa.passed) return { label: 'Check audio', tone: 'warning' }
  return { label: 'In use', tone: 'success' }
}

/** Scenes in this project: status, QA, re-render when out of date, remove to go back to per-line takes. */
export function SceneStrip({ pid, linesUpdatedAt }: { pid: string; linesUpdatedAt: number }) {
  const qc = useQueryClient()
  const scenes = useScenes(pid)
  const render = useRenderScene(pid)
  // script edits can make a scene stale: refresh whenever the lines change
  useEffect(() => {
    void qc.invalidateQueries({ queryKey: ['project', pid, 'scenes'] })
  }, [linesUpdatedAt, pid, qc])
  const remove = useMutation({
    mutationFn: (id: string) => api.del(`/scenes/${id}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['project', pid, 'scenes'] })
      void qc.invalidateQueries({ queryKey: ['project', pid, 'timeline'] })
    },
    onError: (e) => toast.error('Cannot remove scene', errorMessage(e))
  })
  const list = scenes.data?.scenes ?? []
  if (!list.length) return null
  return (
    <div className="shrink-0 border-b border-border px-3 py-1.5 flex flex-wrap items-center gap-2 text-xs" aria-label="Scenes">
      <span className="text-muted">Scenes</span>
      {list.map((sc) => {
        const st = sceneStatus(sc)
        return (
          <div key={sc.id} className="flex items-center gap-1.5 rounded-md border border-border bg-surface-2 pl-2 pr-1 py-0.5">
            <Icon.Layers size={12} className="text-accent" />
            <span>
              {sc.line_ids.length} lines{sc.duration_ms ? ` · ${fmtMs(sc.duration_ms)}` : ''}
            </span>
            <Badge tone={st.tone} title={sc.error ?? sc.qa?.transcript ?? undefined}>
              {st.label}
              {sc.qa?.wer != null ? ` · WER ${Math.round(sc.qa.wer * 100)}%` : ''}
            </Badge>
            {(sc.stale || sc.status === 'error' || (sc.qa && !sc.qa.passed)) && (
              <IconButton label="Render this scene again" onClick={() => render.mutate(sc.line_ids)}>
                <Icon.Refresh size={12} />
              </IconButton>
            )}
            <IconButton label="Remove scene (use per-line takes)" onClick={() => remove.mutate(sc.id)}>
              <Icon.X size={12} />
            </IconButton>
          </div>
        )
      })}
    </div>
  )
}
