import { create } from 'zustand'
import { dimensions, shapeOf, type ImageItem, type ScaleKey, type ShapeKey } from './types'

/** The Images page's "make a picture" form. Kept outside the page so a half-written prompt survives a visit to
 * another page. */
export interface ImageForm {
  prompt: string
  model: string
  shape: ShapeKey
  scale: ScaleKey
  /** used when shape is 'custom' */
  width: number
  height: number
  count: number
  /** '' = a new random seed each time */
  seed: string
  steps: number
  cfg: number
  negative: string
  /** library pictures passed as <image1>, <image2>, ... */
  refs: string[]
}

interface FormState extends ImageForm {
  set: (patch: Partial<ImageForm>) => void
  addRef: (id: string, max: number) => boolean
  removeRef: (id: string) => void
  /** fill the form from a picture that was made here */
  reuse: (img: ImageItem) => void
}

export const DEFAULT_FORM: ImageForm = {
  prompt: '',
  model: 'qwen',
  shape: '1:1',
  scale: 'standard',
  width: 1024,
  height: 1024,
  count: 1,
  seed: '',
  steps: 25,
  cfg: 1,
  negative: '',
  refs: []
}

export const useImageForm = create<FormState>((set, get) => ({
  ...DEFAULT_FORM,
  set: (patch) => set(patch),
  addRef: (id, max) => {
    const refs = get().refs
    if (refs.includes(id)) return true
    if (refs.length >= max) return false
    set({ refs: [...refs, id] })
    return true
  },
  removeRef: (id) => set({ refs: get().refs.filter((r) => r !== id) }),
  reuse: (img) => {
    const shape = shapeOf(img.width, img.height)
    // a preset shape at a preset scale gives back the same size; otherwise keep the exact size as a custom one
    const scale = (['standard', 'large', 'xl'] as const).find((s) => {
      const d = dimensions(shape, s)
      return d.width === img.width && d.height === img.height
    })
    set({
      prompt: img.prompt,
      model: img.model || 'qwen',
      shape: scale ? shape : 'custom',
      scale: scale ?? get().scale,
      width: img.width,
      height: img.height,
      seed: img.seed != null ? String(img.seed) : '',
      steps: img.steps ?? DEFAULT_FORM.steps,
      cfg: img.cfg ?? DEFAULT_FORM.cfg,
      negative: img.negative,
      refs: [...img.refs]
    })
  }
}))

/** The size the form asks for. */
export function formSize(f: Pick<ImageForm, 'shape' | 'scale' | 'width' | 'height'>): { width: number; height: number } {
  return f.shape === 'custom' ? { width: f.width, height: f.height } : dimensions(f.shape, f.scale)
}
