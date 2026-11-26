import { test, expect } from '@playwright/test'
import { apiCall, launch } from './helpers'

// 1×1 PNG: an imported picture only has to be readable here
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64')

interface Lib {
  images: { id: string; name: string; source: string }[]
  jobs: unknown[]
}

// Images: the page is in the nav next to Videos; both models are offered; with ComfyUI down it says so and a
// picture request fails with a message. An imported picture opens in the viewer and can start a new video, become a
// new character's picture, and be added as a reference (<image1>).
test('images page', async () => {
  const { app, page } = await launch()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 90_000 })
  await apiCall(page, 'PUT', '/settings', { video: { comfy_url: 'http://127.0.0.1:9' } })

  await page.getByRole('button', { name: 'Images', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Images' })).toBeVisible()
  await expect(page.getByRole('radio', { name: /^Qwen Image 2\.1/ })).toHaveAttribute('aria-checked', 'true')
  await page.getByRole('radio', { name: /^NoctQ V4/ }).click()
  await expect(page.getByRole('radio', { name: /^NoctQ V4/ })).toHaveAttribute('aria-checked', 'true')
  await expect(page.getByText(/ComfyUI isn.t answering/)).toBeVisible({ timeout: 30_000 })
  await expect(page.getByText('No pictures yet')).toBeVisible()

  // a picture request with ComfyUI down: the job fails and says why
  await page.getByRole('button', { name: '16:9' }).click()
  await expect(page.getByText('1376 × 768 pixels')).toBeVisible()
  await page.getByLabel('Prompt').fill('A lighthouse on a rocky point at dusk')
  await page.getByRole('button', { name: 'Make the picture' }).click()
  await expect(page.getByText('The pictures were not made')).toBeVisible({ timeout: 60_000 })
  await expect.poll(async () => (await apiCall<Lib>(page, 'GET', '/images')).jobs.length).toBe(0)

  // import a picture of your own
  await page.locator('input[type=file][multiple]').first().setInputFiles({ name: 'harbour.png', mimeType: 'image/png', buffer: PNG })
  await expect(page.getByText('Picture added')).toBeVisible()
  const tile = page.getByRole('button', { name: /Open picture: harbour/ })
  await expect(tile).toBeVisible()

  // start a new video from it
  await tile.click()
  const viewer = page.getByRole('dialog', { name: 'harbour' })
  await expect(viewer).toBeVisible()
  await viewer.getByRole('button', { name: 'In a video…' }).click()
  const useIn = page.getByRole('dialog', { name: 'Use in a video' })
  await useIn.getByPlaceholder('e.g. Lighthouse at dusk').fill('From a picture')
  await useIn.getByRole('button', { name: 'Create the video' }).click()
  await expect(page.getByRole('region', { name: 'Segment 1' })).toBeVisible({ timeout: 15_000 })
  await expect(page.getByRole('img', { name: 'Start' })).toBeVisible()

  // back on Images: the form kept its prompt; make it a new character's picture
  await page.getByRole('button', { name: 'Images', exact: true }).click()
  await expect(page.getByLabel('Prompt')).toHaveValue('A lighthouse on a rocky point at dusk')
  await page.getByRole('button', { name: /Open picture: harbour/ }).click()
  await page.getByRole('dialog', { name: 'harbour' }).getByRole('button', { name: /character.s picture/ }).click()
  const onChar = page.getByRole('dialog', { name: "Use as a character's picture" })
  await onChar.getByPlaceholder('e.g. Mara').fill('Harbour Master')
  await onChar.getByRole('button', { name: 'Add the character' }).click()
  await expect(page.getByText('Added @Harbour Master with this picture')).toBeVisible()
  const cast = await apiCall<{ name: string; image_url: string | null }[]>(page, 'GET', '/characters')
  expect(cast.find((c) => c.name === 'Harbour Master')?.image_url).toBeTruthy()

  // Escape closes only the inner dialog; then use the picture as a reference
  const viewer2 = page.getByRole('dialog', { name: 'harbour' })
  await viewer2.getByRole('button', { name: 'In a video…' }).click()
  await expect(page.getByRole('dialog', { name: 'Use in a video' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: 'Use in a video' })).toBeHidden()
  await expect(viewer2).toBeVisible()
  await viewer2.getByRole('button', { name: 'Use as a reference' }).click()
  await expect(viewer2).toBeHidden()
  await expect(page.getByText('<image1>', { exact: true })).toBeVisible()
  await expect(page.getByText(/Name them in the prompt as <image1>/)).toBeVisible()

  await page.screenshot({ path: 'test-results/images-page.png' })

  // the Characters page: the new character has the picture; "Make one" fills a portrait prompt on Images, and
  // "From Images" gives a character a library picture
  await page.getByRole('button', { name: 'Characters', exact: true }).click()
  const master = page.getByRole('group', { name: 'Character Harbour Master' })
  await expect(master.getByRole('img', { name: 'Harbour Master' })).toBeVisible()
  await page.getByLabel('New character name').fill('Ada')
  await page.getByRole('button', { name: 'Add a character' }).click()
  const ada = page.getByRole('group', { name: 'Character Ada' })
  await expect(ada.getByText(/No picture yet/)).toBeVisible()
  await ada.getByRole('button', { name: 'Make one' }).click()
  await expect(page.getByLabel('Prompt')).toHaveValue(/^A clear portrait of @Ada, from the waist up/)
  await expect(page.getByText('Ada has no description yet', { exact: false })).toBeVisible()
  await page.getByRole('button', { name: 'Characters', exact: true }).click()
  await ada.getByRole('button', { name: 'From Images' }).click()
  await page.getByRole('dialog', { name: 'A picture of @Ada from Images' }).getByRole('button', { name: 'Use harbour' }).click()
  await expect(ada.getByRole('img', { name: 'Ada' })).toBeVisible()
  const cast2 = await apiCall<{ name: string; image_url: string | null }[]>(page, 'GET', '/characters')
  expect(cast2.map((c) => [c.name, Boolean(c.image_url)])).toEqual([
    ['Ada', true],
    ['Harbour Master', true]
  ])
  await page.screenshot({ path: 'test-results/characters-page.png' })
  await app.close()
})
