import { test, expect } from '@playwright/test'
import { apiCall, launch } from './helpers'

interface SeqView {
  id: string
  name: string
  image_url: string | null
  segments: { prompt: string; duration_s: number; state: string; start_url: string | null }[]
}

// 1×1 PNG: the start image only has to be a readable picture here
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64')

// Videos: create a sequence, add a start image, write two segment prompts (saved without leaving the field
// first), and see that generating waits for ComfyUI.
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
  await page.getByRole('button', { name: 'Add next segment' }).click() // saves segment 1's draft first
  await expect(page.getByRole('region', { name: 'Segment 2' })).toBeVisible()
  await expect(page.getByText('Starts from the last frame of segment 1')).toBeVisible()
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

  await page.getByRole('button', { name: 'Back to videos' }).click()
  await expect(page.getByText('E2E Lighthouse')).toBeVisible()
  await expect(page.getByText('0/2 segments')).toBeVisible()
  await apiCall(page, 'DELETE', `/sequences/${sid}`)
  await app.close()
})
