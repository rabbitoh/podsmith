import { describe, expect, it } from 'vitest'
import type { Line } from '../../api/types'
import { bulkUpdateOps, chapterIndex } from './bulk'

const line = (id: string, kind: Line['kind'], text = '', delivery: Line['delivery'] = {}): Line => ({
  id,
  project_id: 'p',
  sort: 0,
  kind,
  speaker_id: 's1',
  text,
  delivery,
  gap_ms: null,
  parent_line_id: null,
  anchor_ratio: null,
  pinned_start_ms: null,
  engine_override: null,
  seed: null,
  selected_take_id: null,
  status: 'ready',
  cue: null
})

const lines = [
  line('c1', 'chapter', 'Cold open'),
  line('a', 'speech', 'Hi', { emotion: 'calm', intensity: 0.8 }),
  line('b', 'backchannel', 'yeah'),
  line('p', 'pause'),
  line('c2', 'chapter', '  '),
  line('d', 'speech', 'Bye')
]

describe('bulkUpdateOps', () => {
  it('merges emotion into each delivery and skips non-voiced lines', () => {
    const ops = bulkUpdateOps(lines, ['a', 'b', 'p', 'c1'], { emotion: 'excited' })
    expect(ops).toEqual([
      { op: 'update', id: 'a', delivery: { emotion: 'excited', intensity: 0.8 } },
      { op: 'update', id: 'b', delivery: { emotion: 'excited' } }
    ])
  })

  it('sets and clears the engine override', () => {
    expect(bulkUpdateOps(lines, ['d'], { engine_override: 'qwen3' })).toEqual([{ op: 'update', id: 'd', engine_override: 'qwen3' }])
    expect(bulkUpdateOps(lines, ['d'], { engine_override: '' })).toEqual([{ op: 'update', id: 'd', engine_override: null }])
  })

  it('sets the speaker', () => {
    expect(bulkUpdateOps(lines, ['a', 'd'], { speaker_id: 's2' }).map((o) => o.op === 'update' && o.speaker_id)).toEqual(['s2', 's2'])
  })
})

describe('chapterIndex', () => {
  it('lists chapters with voiced line counts and a fallback title', () => {
    expect(chapterIndex(lines)).toEqual([
      { id: 'c1', title: 'Cold open', lineCount: 2 },
      { id: 'c2', title: 'Untitled chapter', lineCount: 1 }
    ])
  })
})
