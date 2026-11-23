export interface SequenceSummary {
  id: string
  name: string
  updated_at: string
  created_at: string
  segments: number
  generated: number
  size: string
  image_url: string | null
}

export type SegmentStatus = 'ready' | 'stale' | 'empty' | 'waiting'
export type SegmentState = SegmentStatus | 'queued' | 'rendering'

export interface SegmentTake {
  id: string
  seed: number
  created_at: string
  prompt: string
  current: boolean
}

export type Transition = 'cut' | 'fade' | 'fadeblack' | 'fadewhite' | 'wipeleft' | 'slideleft' | 'circleopen'

export interface Segment {
  id: string
  index: number
  prompt: string
  duration_s: number
  seconds: number
  /** generations this segment is made in (longer than the video's longest single generation: several) */
  parts: number
  seed: number
  start: 'continue' | 'new'
  image_url: string | null
  transition: Transition
  transition_s: number
  status: SegmentStatus
  state: SegmentState
  error: string | null
  start_url: string | null
  clip_url: string | null
  last_url: string | null
  take_id: string | null
  takes: SegmentTake[]
  /** what the shot's starting picture shows, for making it with Qwen Image (shot starts only) */
  picture_prompt: string
  /** the job making that picture, while one is queued or running */
  picture_job: { id: string; status: string } | null
}

/** shared by every video; named as @Name in prompts */
export interface Character {
  id: string
  name: string
  description: string
  image_url: string | null
}

export interface SequenceJob {
  id: string
  status: string
  progress: number
  message: string | null
  segment_ids: string[]
}

export interface SequenceExport {
  filename: string
  path: string
  url: string
  size_mb: number
  created_at: string
}

export type SoundtrackMix = 'quiet' | 'half' | 'full' | 'replace'

export interface SequenceSettings {
  size: string
  style: string
  sound: 'silent' | 'generate'
  seed_lock: boolean
  seed: number
  fade_in_s: number
  fade_out_s: number
  soundtrack_mix: SoundtrackMix
  /** longest single generation; longer segments are made in parts */
  part_s: number
}

export interface SequenceView {
  id: string
  name: string
  settings: SequenceSettings
  updated_at: string
  sizes: { value: string; label: string }[]
  image_url: string | null
  soundtrack: { name: string; url: string } | null
  segments: Segment[]
  total_s: number
  estimated_s: number
  jobs: SequenceJob[]
  exports: SequenceExport[]
  comfy_url: string
  characters: Character[]
}

export interface StitchResult {
  path: string
  url: string
  filename: string
  frames: number
  duration_s: number
  stale: number[]
}

// mirrors podsmith.video.render.SIZES (the editor uses the server's list; this is for the New video dialog)
export const SIZE_OPTIONS = [
  { value: '1280x704', label: 'Landscape HD (1280×704)' },
  { value: '960x512', label: 'Landscape, faster (960×512)' },
  { value: '704x1280', label: 'Vertical HD (704×1280)' },
  { value: '512x960', label: 'Vertical, faster (512×960)' },
  { value: '768x768', label: 'Square (768×768)' }
]

// mirrors podsmith.video.joins.TRANSITIONS
export const TRANSITION_OPTIONS: { value: Transition; label: string }[] = [
  { value: 'cut', label: 'Cut' },
  { value: 'fade', label: 'Crossfade' },
  { value: 'fadeblack', label: 'Fade through black' },
  { value: 'fadewhite', label: 'Fade through white' },
  { value: 'wipeleft', label: 'Wipe' },
  { value: 'slideleft', label: 'Slide' },
  { value: 'circleopen', label: 'Circle open' }
]

/** mirrors podsmith.video.characters: the characters ``text`` names as @Name (longest name first, any case), and
 * the @words that aren't a character */
export function mentions(text: string, cast: Character[]): { named: Character[]; unknown: string[] } {
  const named: Character[] = []
  const unknown: string[] = []
  const names = [...cast].sort((a, b) => b.name.length - a.name.length)
  const re = /@([\p{L}\p{N}_]+)/gu
  let m: RegExpExecArray | null
  while ((m = re.exec(text))) {
    const rest = text.slice(m.index + 1)
    const c = names.find((n) => rest.toLowerCase().startsWith(n.name.toLowerCase()) && !/^[\p{L}\p{N}_']/u.test(rest.slice(n.name.length)))
    if (c) {
      if (!named.includes(c)) named.push(c)
      re.lastIndex = m.index + 1 + c.name.length
    } else if (!unknown.includes(m[1])) unknown.push(m[1])
  }
  return { named, unknown }
}
