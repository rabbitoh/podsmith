import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { test, expect } from '@playwright/test'
import { apiCall, launch } from './helpers'

interface SeqView {
  id: string
  name: string
  image_url: string | null
  settings: { sound: string; seed_lock: boolean; fade_in_s: number }
  segments: { prompt: string; duration_s: number; state: string; start_url: string | null; start: string; transition: string; image_url: string | null; picture_prompt: string }[]
}

// 1×1 PNG: the start image only has to be a readable picture here
// 1 s, 320x180, 24 fps, with a 600 Hz tone: a video of your own for a segment
const CLIP = readFileSync(join(__dirname, 'fixtures', 'clip.mp4'))
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64')

// Videos: create a sequence, add a start image, write two segment prompts (saved without leaving the field
// first), add a new shot with its own image and a transition, add a character and name it in prompts, set the
// sound, seed and fade, see that generating and making pictures wait for ComfyUI, and add a video of your own.
test('video sequence editor', async () => {
  const { app, page } = await launch()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 90_000 })
  await apiCall(page, 'PUT', '/settings', { video: { comfy_url: 'http://127.0.0.1:9' } })

  await page.getByRole('button', { name: 'Videos' }).click()
  await page.getByRole('button', { name: 'New video' }).click()
  await page.getByPlaceholder('e.g. Lighthouse at dusk').fill('E2E Lighthouse')
  await page.getByRole('dialog').getByRole('button', { name: 'Create' }).click()

  await expect(page.getByRole('region', { name: 'Segment 1' })).toBeVisible({ timeout: 15_000 })
  await expect(page.getByText('ComfyUI not reachable')).toBeVisible({ timeout: 30_000 })
  await page.locator('input[type=file][accept^=".png"]').setInputFiles({ name: 'start.png', mimeType: 'image/png', buffer: PNG })
  await expect(page.getByRole('img', { name: 'Start' })).toBeVisible()

  await page.getByLabel('Prompt for segment 1').fill('Waves crash against the rocks as the camera pushes in.')
  await page.getByLabel('Length of segment 1').selectOption('3')
  await page.getByRole('button', { name: 'Continue the shot' }).click() // saves segment 1's draft first
  await expect(page.getByRole('region', { name: 'Segment 2' })).toBeVisible()
  await expect(page.getByText('Starts from the last frames of segment 1')).toBeVisible()
  await page.getByLabel('Prompt for segment 2').fill('The camera rises to the lamp.')
  await expect(page.getByRole('region', { name: 'Segment 1' }).getByRole('button', { name: 'Generate' })).toBeDisabled() // ComfyUI is down
  await expect(page.getByRole('button', { name: 'Stitch into one video' })).toBeDisabled()

  const list = await apiCall<{ id: string; name: string }[]>(page, 'GET', '/sequences')
  const sid = list.find((s) => s.name === 'E2E Lighthouse')!.id
  await page.getByLabel('Prompt for segment 2').blur()
  await expect
    .poll(async () => (await apiCall<SeqView>(page, 'GET', `/sequences/${sid}`)).segments.map((s) => [s.prompt, s.duration_s]))
    .toEqual([
      ['Waves crash against the rocks as the camera pushes in.', 3],
      ['The camera rises to the lamp.', 3]
    ])
  const v = await apiCall<SeqView>(page, 'GET', `/sequences/${sid}`)
  expect(v.image_url).toBeTruthy()
  expect(v.segments.map((s) => s.state)).toEqual(['empty', 'waiting'])

  // a segment longer than the longest single generation is made in parts
  await page.getByLabel('Longest single generation').selectOption('5')
  await page.getByLabel('Length of segment 2').selectOption('12')
  await expect(page.getByRole('region', { name: 'Segment 2' }).getByText('3 parts')).toBeVisible()
  await page.getByLabel('Length of segment 2').selectOption('3')
  await expect(page.getByRole('region', { name: 'Segment 2' }).getByText('3 parts')).toBeHidden()
  await page.getByLabel('Longest single generation').selectOption('10')

  // a new shot: its own image, a fade through black from segment 2; it doesn't wait for segment 2
  await page.getByRole('button', { name: 'Add a new shot' }).click()
  const shot = page.getByRole('region', { name: 'Segment 3' })
  await expect(shot).toBeVisible()
  await expect(shot.getByLabel('Transition into segment 3')).toHaveValue('fade')
  await shot.getByLabel('Transition into segment 3').selectOption('fadeblack')
  await shot.getByLabel('Transition length for segment 3').selectOption('0.5')
  await shot.locator('input[type=file]').setInputFiles({ name: 'harbour.png', mimeType: 'image/png', buffer: PNG })
  await expect(shot.getByRole('img', { name: 'Segment 3 image' })).toBeVisible()
  await expect(shot.getByText('Starts from its own image (a new shot)')).toBeVisible()

  // characters live on their own page, shared by every video and the Images page; the video shows a strip of them.
  // Named with @ in prompts; a shot's picture is made by Qwen Image in ComfyUI
  await expect(page.getByRole('group', { name: 'Characters' }).getByText('No characters yet')).toBeVisible()
  await page.getByRole('group', { name: 'Characters' }).getByRole('button', { name: 'Add characters' }).click()
  await expect(page.getByRole('heading', { name: 'Characters' })).toBeVisible()
  await page.getByLabel('New character name').fill('Mara')
  await page.getByRole('button', { name: 'Add a character' }).click()
  const mara = page.getByRole('group', { name: 'Character Mara' })
  await expect(mara).toBeVisible()
  await expect(mara.getByText('Not named anywhere yet.')).toBeVisible()
  await mara.getByLabel('Description of Mara').fill('short red hair')
  await mara.getByLabel('Description of Mara').blur()
  await mara.locator('input[type=file]').setInputFiles({ name: 'mara.png', mimeType: 'image/png', buffer: PNG })
  await expect(mara.getByRole('img', { name: 'Mara' })).toBeVisible()
  await page.getByRole('button', { name: 'Videos', exact: true }).click()
  await page.getByText('E2E Lighthouse').click()
  await expect(page.getByRole('group', { name: 'Characters' }).getByText('@Mara')).toBeVisible()
  await shot.getByLabel('Describe the picture for segment 3').fill('@Mara and @Bob on the quay')
  await expect(shot.getByText('Drawn from their pictures: Mara')).toBeVisible()
  await expect(shot.getByText(/@Bob isn't a character/)).toBeVisible()
  await expect(shot.getByRole('button', { name: 'Make a new picture' })).toBeDisabled() // ComfyUI is down
  await shot.getByLabel('Describe the picture for segment 3').blur()
  await page.getByLabel('Prompt for segment 1').fill('@mara waves from the rocks')
  await expect(page.getByRole('region', { name: 'Segment 1' }).getByText('Characters: Mara')).toBeVisible()
  await expect(page.getByRole('region', { name: 'Segment 2' }).getByLabel('Describe the picture for segment 2')).toHaveCount(0) // continues: no picture
  await expect
    .poll(async () => (await apiCall<SeqView>(page, 'GET', `/sequences/${sid}`)).segments[2]!.picture_prompt)
    .toBe('@Mara and @Bob on the quay')
  const cast = await apiCall<{ id: string; name: string; description: string; image_url: string | null }[]>(page, 'GET', '/characters')
  expect(cast.map((c) => [c.name, c.description, Boolean(c.image_url)])).toEqual([['Mara', 'short red hair', true]])
  // the Characters page says where she's named, and the video's name leads back to it
  await page.getByLabel('Prompt for segment 1').blur()
  await expect.poll(async () => (await apiCall<SeqView>(page, 'GET', `/sequences/${sid}`)).segments[0]!.prompt).toBe('@mara waves from the rocks')
  await page.getByRole('button', { name: 'Characters', exact: true }).click()
  await page.getByRole('group', { name: 'Character Mara' }).getByRole('button', { name: 'E2E Lighthouse' }).click()
  await expect(page.getByRole('region', { name: 'Segment 3' })).toBeVisible()

  await page.getByLabel('Sound', { exact: true }).selectOption('generate')
  await page.getByLabel('Same seed for every segment').click() // controlled: flips when the server answers
  await expect(page.getByLabel('Same seed for every segment')).toBeChecked()
  await expect(page.getByText(/\(locked\)/).first()).toBeVisible()
  await page.getByLabel('Fade in').selectOption('1')
  await expect
    .poll(async () => {
      const x = await apiCall<SeqView>(page, 'GET', `/sequences/${sid}`)
      const s3 = x.segments[2]!
      return [x.settings.sound, x.settings.seed_lock, x.settings.fade_in_s, s3.start, s3.transition, Boolean(s3.image_url), s3.state]
    })
    .toEqual(['generate', true, 1, 'new', 'fadeblack', true, 'empty'])

  // your own video: a segment stitched in as it is (fitted to the video's size), with its sound
  await page.getByRole('button', { name: 'Add my video' }).click()
  const mine = page.getByRole('region', { name: 'Segment 4' })
  await expect(mine.getByText('No video yet')).toBeVisible()
  await expect(mine.getByLabel('Source of segment 4')).toHaveValue('clip')
  await expect(mine.getByLabel('Prompt for segment 4')).toHaveCount(0)
  await mine.locator('input[type=file]').setInputFiles({ name: 'mine.mp4', mimeType: 'video/mp4', buffer: CLIP })
  await expect(mine.getByText('mine.mp4')).toBeVisible({ timeout: 30_000 })
  await expect(mine.getByText(/with sound/)).toBeVisible()
  await expect(mine.getByText('Ready', { exact: true })).toBeVisible()
  await expect(page.getByLabel('Soundtrack mix')).toHaveCount(0) // no soundtrack yet
  // switching to Generate keeps the video for later
  await mine.getByLabel('Source of segment 4').selectOption('generate')
  await expect(mine.getByLabel('Prompt for segment 4')).toBeVisible()
  await mine.getByLabel('Source of segment 4').selectOption('clip')
  await expect(mine.getByText('mine.mp4')).toBeVisible()

  await page.getByRole('button', { name: 'Back to videos' }).click()
  await expect(page.getByText('E2E Lighthouse')).toBeVisible()
  await expect(page.getByText('1/4 segments')).toBeVisible()
  await apiCall(page, 'DELETE', `/sequences/${sid}`)
  for (const c of cast) await apiCall(page, 'DELETE', `/characters/${c.id}`)
  await app.close()
})
