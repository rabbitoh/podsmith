/** React Query hooks for backend data. */
import { useQuery } from '@tanstack/react-query'
import { api } from './client'
import type { Engine, Health, Job, Settings } from './types'

export function useHealth() {
  return useQuery({ queryKey: ['health'], queryFn: () => api.get<Health>('/health'), refetchInterval: 15000 })
}

export function useEngines() {
  return useQuery({ queryKey: ['engines'], queryFn: () => api.get<Engine[]>('/engines'), refetchInterval: 10000 })
}

export function useSettings() {
  return useQuery({ queryKey: ['settings'], queryFn: () => api.get<Settings>('/settings') })
}

export function useActiveJobs() {
  return useQuery({
    queryKey: ['jobs', 'active'],
    queryFn: () => api.get<Job[]>('/jobs?status=queued,running&limit=500'),
    refetchInterval: 3000
  })
}

export function useRecentJobs() {
  return useQuery({ queryKey: ['jobs', 'recent'], queryFn: () => api.get<Job[]>('/jobs?limit=80'), refetchInterval: 5000 })
}

export function useJob(id: string | null) {
  return useQuery({
    queryKey: ['jobs', 'one', id],
    queryFn: () => api.get<Job>(`/jobs/${id}`),
    enabled: Boolean(id),
    refetchInterval: (q) => {
      const s = q.state.data?.status
      return s === 'done' || s === 'failed' || s === 'cancelled' ? false : 700
    }
  })
}

/** Poll a job until it finishes; resolves with the final job (rejects on failure). */
export async function waitForJob(id: string, onProgress?: (j: Job) => void): Promise<Job> {
  for (;;) {
    const job = await api.get<Job>(`/jobs/${id}`)
    onProgress?.(job)
    if (job.status === 'done') return job
    if (job.status === 'failed' || job.status === 'cancelled') {
      let msg: string = job.status
      try {
        msg = (JSON.parse(job.error ?? '{}') as { message?: string }).message ?? msg
      } catch {
        msg = job.error ?? msg
      }
      throw new Error(msg)
    }
    await new Promise((r) => setTimeout(r, 500))
  }
}

export function jobError(job: Job): string {
  try {
    return (JSON.parse(job.error ?? '{}') as { message?: string }).message ?? job.error ?? ''
  } catch {
    return job.error ?? ''
  }
}
