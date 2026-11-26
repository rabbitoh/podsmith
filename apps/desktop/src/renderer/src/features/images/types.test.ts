import { describe, expect, it } from 'vitest'
import { dimensions, fileName, shapeOf, snapSide } from './types'

describe('image sizes', () => {
  it('keeps the shape, about the pixel budget, and the 32-pixel grid', () => {
    expect(dimensions('1:1', 'standard')).toEqual({ width: 1024, height: 1024 })
    expect(dimensions('16:9', 'standard')).toEqual({ width: 1376, height: 768 })
    expect(dimensions('9:16', 'standard')).toEqual({ width: 768, height: 1376 })
    for (const shape of ['4:3', '3:2', '21:9', '2:3'] as const) {
      for (const scale of ['standard', 'large', 'xl'] as const) {
        const { width, height } = dimensions(shape, scale)
        expect(width % 32).toBe(0)
        expect(height % 32).toBe(0)
        expect(width * height).toBeLessThanOrEqual(2048 * 2048)
        expect(width).toBeLessThanOrEqual(2560)
      }
    }
  })

  it('finds the preset shape of a size', () => {
    expect(shapeOf(1376, 768)).toBe('16:9')
    expect(shapeOf(1024, 1024)).toBe('1:1')
    expect(shapeOf(1600, 416)).toBe('custom')
  })

  it('snaps typed sides to the grid and limits', () => {
    expect(snapSide(1000, 256, 2560)).toBe(992)
    expect(snapSide(100, 256, 2560)).toBe(256)
    expect(snapSide(9999, 256, 2560)).toBe(2560)
  })

  it('names saved copies after the prompt and seed', () => {
    expect(fileName({ source: 'generated', name: '', prompt: '@Mara at a café: <image1> "rainy" night, neon lights, reflections', seed: 42, id: 'abc' })).toBe(
      'Mara at a café rainy night, neon - 42.png'
    )
    expect(fileName({ source: 'imported', name: 'holiday', prompt: '', seed: null, id: 'abc' })).toBe('holiday.png')
    expect(fileName({ source: 'generated', name: '', prompt: '', seed: null, id: 'abcdef12' })).toBe('picture abcdef.png')
  })
})
