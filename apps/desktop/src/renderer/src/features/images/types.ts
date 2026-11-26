/** The Images page: pictures made with Qwen Image 2.1 or NoctQ V4 in ComfyUI (see podsmith.video.images). */

export interface ImageItem {
  id: string
  url: string
  /** on disk, inside the data folder (for Save a copy, Copy and Show in folder) */
  path: string
  source: 'generated' | 'imported'
  /** imported pictures: the file's name */
  name: string
  prompt: string
  negative: string
  model: string
  model_label: string
  width: number
  height: number
  seed: number | null
  steps: number | null
  cfg: number | null
  /** library pictures that were references, as <image1>, <image2>, ... */
  refs: string[]
  created_at: string
}

export interface ImageJob {
  id: string
  status: string
  progress: number
  message: string | null
  prompt: string
  model: string
  count: number
  width: number
  height: number
}

export interface ImageModel {
  key: string
  label: string
  file: string
  /** null when ComfyUI couldn't be asked */
  available?: boolean | null
}

export interface ImageLimits {
  count: number
  refs: number
  min_side: number
  max_side: number
  max_pixels: number
  steps: number
  cfg: number
  default_steps: number
}

export interface ImageLibrary {
  images: ImageItem[]
  jobs: ImageJob[]
  models: ImageModel[]
  limits: ImageLimits
}

export interface ModelStatus {
  comfy_url: string
  reachable: boolean
  models: ImageModel[]
}

export const MODEL_NOTES: Record<string, string> = {
  qwen: 'The base model',
  noctq: 'Fine-tuned from Qwen Image 2.1'
}

export const SHAPES = [
  { key: '1:1', label: 'Square', w: 1, h: 1 },
  { key: '16:9', label: '16:9', w: 16, h: 9 },
  { key: '9:16', label: '9:16', w: 9, h: 16 },
  { key: '4:3', label: '4:3', w: 4, h: 3 },
  { key: '3:4', label: '3:4', w: 3, h: 4 },
  { key: '3:2', label: '3:2', w: 3, h: 2 },
  { key: '2:3', label: '2:3', w: 2, h: 3 },
  { key: '21:9', label: '21:9', w: 21, h: 9 }
] as const

export const SCALES = [
  { value: 'standard', label: 'Standard (about 1 MP)', side: 1024 },
  { value: 'large', label: 'Large (about 1.6 MP)', side: 1280 },
  { value: 'xl', label: 'Extra large (about 2.4 MP, slower)', side: 1536 }
] as const

export type ShapeKey = (typeof SHAPES)[number]['key'] | 'custom'
export type ScaleKey = (typeof SCALES)[number]['value']

/** Width and height (multiples of 32) with the shape's ratio and about side² pixels, as Qwen Image expects. */
export function dimensions(shape: ShapeKey, scale: ScaleKey): { width: number; height: number } {
  const s = SHAPES.find((x) => x.key === shape) ?? SHAPES[0]
  const side = (SCALES.find((x) => x.value === scale) ?? SCALES[0]).side
  const k = Math.sqrt((side * side) / (s.w * s.h))
  const r32 = (v: number): number => Math.max(32, Math.round(v / 32) * 32)
  return { width: r32(s.w * k), height: r32(s.h * k) }
}

/** The closest preset shape to a size (for "use these settings again"), or 'custom' when none is within 3 %. */
export function shapeOf(width: number, height: number): ShapeKey {
  const r = width / height
  const best = SHAPES.reduce((a, b) => (Math.abs(b.w / b.h - r) < Math.abs(a.w / a.h - r) ? b : a))
  return Math.abs(best.w / best.h - r) / r < 0.03 ? best.key : 'custom'
}

/** Snap a typed side length to the model's grid and limits. */
export function snapSide(v: number, min: number, max: number): number {
  if (!Number.isFinite(v)) return 1024
  return Math.min(max, Math.max(min, Math.round(v / 32) * 32))
}

/** A file name for "Save a copy": the first words of the prompt and the seed, or an imported picture's name. */
export function fileName(img: Pick<ImageItem, 'source' | 'name' | 'prompt' | 'seed' | 'id'>): string {
  const base =
    img.source === 'imported' && img.name
      ? img.name
      : img.prompt
          .replace(/<image\d+>/g, ' ')
          .replace(/[@<>:"/\\|?*\n\r\t]+/g, ' ')
          .split(/\s+/)
          .filter(Boolean)
          .slice(0, 7)
          .join(' ')
  const tidy = base.replace(/[.,;: ]+$/, '').slice(0, 80) || `picture ${img.id.slice(0, 6)}`
  return `${tidy}${img.seed != null && img.source === 'generated' ? ` - ${img.seed}` : ''}.png`
}
