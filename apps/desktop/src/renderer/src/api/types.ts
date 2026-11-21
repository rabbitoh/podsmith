/** Entity types mirrored from the backend API (MASTER_PROMPT §7, §8.1). */

export type Emotion =
  | 'neutral'
  | 'happy'
  | 'excited'
  | 'sad'
  | 'angry'
  | 'fearful'
  | 'surprised'
  | 'calm'
  | 'serious'
  | 'sarcastic'
  | 'whisper'
  | 'warm'
  | 'playful'

export const EMOTIONS: Emotion[] = [
  'neutral',
  'happy',
  'excited',
  'warm',
  'playful',
  'calm',
  'serious',
  'sad',
  'angry',
  'fearful',
  'surprised',
  'sarcastic',
  'whisper'
]

export const NONVERBAL_TAGS = ['laugh', 'chuckle', 'sigh', 'gasp', 'cough', 'clears throat', 'groan', 'sniff', 'crying', 'shush', 'breath', 'hmm'] as const
/** Common delivery cues offered in the editor's [ menu (any free text works too, e.g. [slower, deliberate]). */
export const DELIVERY_CUES = ['slower', 'faster', 'pause', 'long pause', 'beat', 'deliberate', 'excited', 'very excited', 'whispering', 'serious', 'warm', 'sad', 'calm', 'playful', 'sarcastic'] as const

export interface Delivery {
  emotion?: Emotion
  intensity?: number
  speed?: number
  direction?: string | null
}

export interface Health {
  status: string
  version: string
  data_dir: string
  gpu: { name: string; vram_total_mb: number; vram_used_mb: number; vram_free_mb: number } | null
  ffmpeg: boolean
  ffmpeg_version: string | null
  anthropic_key: boolean
  first_run_complete: boolean
}

export interface Capabilities {
  clone: boolean
  design: boolean
  instruct: boolean
  emotion_tags: boolean
  nonverbal_tags: Record<string, string>
  speed_native: boolean
  dialogue_native: boolean
  max_chars: number
  sample_rate: number
  languages: string[]
  seed_deterministic: boolean
  tools: string[]
}

export interface EngineModel {
  id: string
  hf_repo: string | null
  size_gb: number
  role: string
  vram_gb_est: number
}

export type EngineStatus = 'not_installed' | 'installing' | 'available' | 'running' | 'unavailable'

export interface Engine {
  id: string
  name: string
  kind: 'tts' | 'tools' | 'mock'
  status: EngineStatus
  licence: string | null
  watermark: string | null
  experimental: boolean
  description: string
  download_gb: number | null
  capabilities: Capabilities | null
  models: EngineModel[]
  default_model: string | null
  measured: Record<string, { vram_mb?: number; rtf?: number; load_ms?: number }>
  error: string | null
  loaded_models: string[]
}

export type JobStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled'

export interface Job {
  id: string
  type: string
  project_id: string | null
  ref_id: string | null
  payload: Record<string, unknown>
  result: Record<string, unknown> | null
  priority: number
  status: JobStatus
  progress: number
  message: string | null
  attempts: number
  error: string | null
  engine: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export type ConsentSource = 'self' | 'consented' | 'licensed' | 'designed'

export interface VoiceClip {
  id: string
  role: 'original' | 'cleaned' | 'segment'
  url: string | null
  duration_ms: number | null
  transcript: string | null
  clean_steps: Record<string, unknown> | null
}

export interface Voice {
  id: string
  name: string
  kind: 'cloned' | 'designed'
  description: string | null
  language: string
  accent: string | null
  gender: string | null
  age_range: string | null
  tags: string[]
  anchor_url: string | null
  anchor_sha: string
  anchor_transcript: string
  anchor_duration_ms: number | null
  preview_url: string | null
  default_engine: string
  default_delivery: Delivery
  consent_source: ConsentSource
  consent_subject: string | null
  consent_note: string | null
  consent_at: string
  design_engine: string | null
  created_at: string
  updated_at: string
  clips?: VoiceClip[]
  effects?: VoiceEffects | null
}

/** Per-voice character effects, applied to derived copies of every take (MASTER_PROMPT addendum). */
export interface VoiceEffects {
  preset: string
  pitch: number // semitones, -12..+12
  formant: 'auto' | 'shifted' | 'preserved'
  reverb: number // 0..1
}

export interface EffectPreset {
  id: string
  label: string
  pitch: number
  formant: 'shifted' | 'preserved'
  reverb: number
}

export interface CleanStepResult {
  step: string
  enabled: boolean
  url?: string | null
  note?: string
}

export interface CloneDraft {
  draft_id: string
  original_url: string | null
  cleaned_url: string | null
  anchor_url: string | null
  anchor_start_s: number
  anchor_end_s: number
  duration_s: number
  transcript: string
  anchor_transcript: string
  steps: CleanStepResult[]
  music_detected: boolean
  warnings: string[]
}

export interface DesignCandidate {
  index: number
  url: string
  seed: number
}

export type ProjectType = 'podcast' | 'dialogue' | 'narration' | 'social'

export interface ProjectSettings {
  pace: number
  render_engine?: string | null
  mastering: string
  room_tone: boolean
  smart_routing: boolean
  bus: { highpass: boolean; deesser: boolean; compressor: boolean }
  stereo_hosts: boolean
  show_name?: string
  episode_number?: number | null
  author?: string
  [key: string]: unknown
}

export interface Project {
  id: string
  name: string
  type: ProjectType
  settings: ProjectSettings
  cover_url: string | null
  created_at: string
  updated_at: string
  line_count?: number
  speaker_count?: number
  duration_ms?: number
}

export interface Speaker {
  id: string
  project_id: string
  name: string
  color: string
  voice_id: string | null
  engine: string | null
  engine_params: Record<string, unknown>
  pan: number
  gain_db: number
  sort: number
  persona: string | null
}

export type LineKind = 'speech' | 'backchannel' | 'chapter' | 'music_cue' | 'sfx_cue' | 'pause'
export type LineStatus = 'draft' | 'stale' | 'queued' | 'rendering' | 'ready' | 'qa_failed' | 'error'

export interface QaReport {
  passed: boolean
  reasons: string[]
  wer?: number | null
  cps?: number | null
  clipping?: number
  silence_ms?: number
  duration_ratio?: number
  transcript?: string
  skipped?: string[]
}

export interface TakeSummary {
  id: string
  url: string | null
  duration_ms: number
  engine: string
  seed: number | null
  qa: QaReport | null
  created_at: string
  trim_start_ms: number
  trim_end_ms: number
  gain_db: number
  warnings?: string[]
}

export interface Line {
  id: string
  project_id: string
  sort: number
  kind: LineKind
  speaker_id: string | null
  text: string
  delivery: Delivery
  gap_ms: number | null
  parent_line_id: string | null
  anchor_ratio: number | null
  pinned_start_ms: number | null
  engine_override: string | null
  seed: number | null
  selected_take_id: string | null
  status: LineStatus
  cue: { asset?: string; gain_db?: number; fade_ms?: number; duck?: boolean; loop?: boolean; ms?: number } | null
  take?: TakeSummary | null
  take_count?: number
  error?: string | null
  warnings?: string[]
}

export interface LayoutClip {
  line_id: string
  track: string
  start_ms: number
  end_ms: number
  take_id: string | null
  url: string | null
  overlap: boolean
  kind: LineKind
  speaker_id: string | null
  /** Set when the line is voiced inside a rendered scene (the scene clip carries the audio). */
  scene_id?: string | null
}

/** A rendered scene placed on the timeline (MASTER_PROMPT §8.8). */
export interface SceneClip {
  scene_id: string
  track: 'scene'
  start_ms: number
  end_ms: number
  line_ids: string[]
  engine: string
  url: string | null
  qa: SceneQa | null
  segments_source: 'engine' | 'transcript' | 'estimate' | null
}

export interface SceneQa {
  wer: number | null
  passed: boolean
  transcript: string | null
  rtf: number
  warnings: string[]
}

export interface Scene {
  id: string
  project_id: string
  line_ids: string[]
  engine: string
  status: 'queued' | 'rendering' | 'ready' | 'error'
  valid: boolean
  stale: boolean
  duration_ms: number | null
  url: string | null
  qa: SceneQa | null
  error: string | null
}

export interface Timeline {
  clips: LayoutClip[]
  items: TimelineItem[]
  scenes?: SceneClip[]
  chapters: { title: string; start_ms: number; line_id: string }[]
  duration_ms: number
  tracks: { id: string; label: string; color: string; kind: string }[]
}

export interface Asset {
  id: string
  project_id: string | null
  kind: 'music' | 'sfx' | 'image'
  name: string
  url: string | null
  duration_ms: number | null
  loudness_lufs: number | null
  created_at: string
}

export interface TimelineItem {
  id: string
  project_id: string
  asset_id: string
  asset_name?: string
  url?: string | null
  track: 'music' | 'sfx'
  start_ms: number
  end_ms: number | null
  offset_ms: number
  gain_db: number
  fade_in_ms: number
  fade_out_ms: number
  duck: boolean
  loop: boolean
  line_id: string | null
}

export type LlmProvider = 'claude' | 'ollama' | 'lmstudio' | 'unsloth'

export interface Settings {
  mastering_presets: Record<string, { label: string; lufs: number; true_peak: number; channels: number }>
  export_presets: Record<string, ExportPreset>
  project_type_defaults: Record<ProjectType, ProjectSettings>
  audition_text: string
  qa: { max_retries: number; wer_max: number; enabled: boolean; [k: string]: unknown }
  llm: {
    provider: LlmProvider
    claude_model: string
    effort: string
    ollama_model: string
    ollama_host: string
    lmstudio_model: string
    lmstudio_url: string
    unsloth_model: string
    unsloth_url: string
  }
  gpu?: { auto_eject_min: number }
  video?: { comfy_url: string; sec_per_s?: number }
  default_engine: string
  first_run_complete: boolean
  [key: string]: unknown
}

export interface ExportPreset {
  label: string
  formats: string[]
  mp3_kbps?: number
  chapters: boolean
  subtitles: string[]
  transcript: string[]
  stems: boolean
  mastering?: string
  mono?: boolean
  audiogram?: { aspect: string } | null
}

export interface ImportPreview {
  speakers_detected: string[]
  lines: { kind: LineKind; speaker: string | null; text: string }[]
  warnings: { line: number; message: string }[]
  mapping_needed: string[]
}

export interface Source {
  id: string
  kind: 'topic' | 'url' | 'file'
  title: string
  uri: string | null
  text: string
  token_estimate: number
  status: 'ok' | 'error' | 'pending'
  error: string | null
}

export interface OutlineSegment {
  id: string
  title: string
  goal: string
  key_points: string[]
  target_minutes: number
  speakers: string[]
}

export interface Outline {
  title: string
  summary: string
  segments: OutlineSegment[]
}

export interface AiRun {
  id: string
  provider: string
  model: string
  preset: string
  params: Record<string, unknown>
  outline: Outline | null
  status: string
  usage: Record<string, unknown> | null
  error: string | null
}
