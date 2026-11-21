import { useQuery } from '@tanstack/react-query'
import { api } from './client'
import type { Line, Project, Scene, Speaker, Timeline, Voice, Asset } from './types'

export function useVoices() {
  return useQuery({ queryKey: ['voices'], queryFn: () => api.get<Voice[]>('/voices') })
}

export function useVoice(id: string | null) {
  return useQuery({ queryKey: ['voices', id], queryFn: () => api.get<Voice>(`/voices/${id}`), enabled: Boolean(id) })
}

export function useProjects() {
  return useQuery({ queryKey: ['projects'], queryFn: () => api.get<Project[]>('/projects') })
}

export function useProject(id: string) {
  return useQuery({
    queryKey: ['project', id],
    queryFn: () => api.get<Project & { speakers: Speaker[] }>(`/projects/${id}`)
  })
}

export function useSpeakers(id: string) {
  return useQuery({ queryKey: ['project', id, 'speakers'], queryFn: () => api.get<Speaker[]>(`/projects/${id}/speakers`) })
}

export function useLines(id: string) {
  return useQuery({ queryKey: ['project', id, 'lines'], queryFn: () => api.get<Line[]>(`/projects/${id}/lines`) })
}

export function useTimeline(id: string) {
  return useQuery({ queryKey: ['project', id, 'timeline'], queryFn: () => api.get<Timeline>(`/projects/${id}/timeline`) })
}

export function useScenes(id: string) {
  return useQuery({
    queryKey: ['project', id, 'scenes'],
    queryFn: () => api.get<{ scenes: Scene[]; engines: string[] }>(`/projects/${id}/scenes`)
  })
}

export function useAssets(projectId?: string) {
  return useQuery({
    queryKey: ['assets', projectId ?? 'global'],
    queryFn: () => api.get<Asset[]>(projectId ? `/assets?project_id=${projectId}` : '/assets')
  })
}
