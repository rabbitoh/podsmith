import { test, expect } from '@playwright/test'
import { apiCall, launch } from './helpers'

interface Job {
  status: string
  result: { candidates: { index: number }[] } | null
}

async function designViaApi(page: import('@playwright/test').Page, name: string): Promise<string> {
  const { job_id } = await apiCall<{ job_id: string }>(page, 'POST', '/voices/design', { description: `Friendly Australian voice ${name}`, engine: 'mock', n: 1 })
  for (let i = 0; i < 200; i++) {
    const job = await apiCall<Job>(page, 'GET', `/jobs/${job_id}`)
    if (job.status === 'done') break
    await page.waitForTimeout(100)
  }
  const saved = await apiCall<{ voice: { id: string } }>(page, 'POST', `/voices/design/${job_id}/save`, { candidate_index: 0, name })
  return saved.voice.id
}

async function currentProjectId(page: import('@playwright/test').Page): Promise<string> {
  const projects = await apiCall<{ id: string; name: string }[]>(page, 'GET', '/projects')
  return projects.find((p) => p.name === 'E2E Episode')!.id
}

test('design a voice, build a dialogue, render and export (mock engine)', async () => {
  const { app, page } = await launch()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 90_000 })
  await apiCall(page, 'PUT', '/settings', { show_mock_engine: true, default_engine: 'mock', tools_engine: 'mock' })

  // Design a voice through the UI
  await page.getByRole('button', { name: 'Voices' }).click()
  await page.getByRole('button', { name: 'Design from description' }).first().click()
  await expect(page.getByRole('button', { name: /Generate voices/ })).toBeDisabled() // no prompt yet
  await page.getByLabel('Voice description').fill('A friendly young woman with a warm, bright voice and a quick pace.')
  await page.getByLabel('Sample line').fill("G'day, and welcome to the show.")
  await page.getByRole('combobox').first().selectOption('mock')
  await page.getByRole('button', { name: /Generate voices/ }).click()
  await expect(page.getByText('Candidate 1')).toBeVisible({ timeout: 60_000 })
  await page.getByRole('button', { name: 'Save this voice' }).first().click()
  await page.getByRole('dialog').getByLabel('Name').fill('Mia')
  await page.getByRole('dialog').getByRole('button', { name: 'Save' }).click()
  await expect(page.getByText('Voice Library')).toBeVisible()
  await expect(page.getByText('Mia', { exact: true })).toBeVisible()
  const jack = await designViaApi(page, 'Jack')
  expect(jack).toBeTruthy()

  // New project with two speakers
  await page.getByRole('button', { name: 'Projects' }).click()
  await page.getByRole('button', { name: 'New project' }).first().click()
  await page.getByPlaceholder('e.g. Episode 12 — The surf trip').fill('E2E Episode')
  const voiceSelects = page.getByRole('dialog').getByRole('combobox', { name: 'Voice' })
  await voiceSelects.nth(0).selectOption({ label: 'Mia' })
  await voiceSelects.nth(1).selectOption({ label: 'Jack' })
  await page.getByRole('dialog').getByRole('button', { name: 'Create' }).click()

  // Write two lines
  await page.getByRole('button', { name: 'Write the first line' }).click()
  await page.keyboard.type("G'day and welcome to the end to end test episode.")
  await page.keyboard.press('Enter')
  await page.keyboard.type('Thanks, it is great to be here today [laugh]')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('listitem')).toHaveCount(2)

  // Render all and wait until both lines are ready
  await page.getByRole('button', { name: /^Render/ }).first().click()
  await expect(page.getByLabel('Rendered', { exact: true })).toHaveCount(2, { timeout: 90_000 })
  const timeline = await apiCall<{ clips: { url: string | null }[] }>(page, 'GET', `/projects/${await currentProjectId(page)}/timeline`)
  expect(timeline.clips.filter((c) => c.url).length).toBe(2)

  // Render both lines as one scene (mock dialogue engine stands in for MOSS-TTSD)
  const rows = page.getByRole('listitem')
  await rows.nth(0).click({ position: { x: 4, y: 4 } })
  await rows.nth(1).click({ position: { x: 4, y: 4 }, modifiers: ['Control'] })
  await expect(page.getByText('2 lines selected')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Render as scene' })).toBeEnabled({ timeout: 15_000 })
  await page.getByRole('button', { name: 'Render as scene' }).click()
  await expect(page.getByLabel('Scenes').getByText(/In use/)).toBeVisible({ timeout: 90_000 })
  const withScene = await apiCall<{ scenes: unknown[]; clips: { url: string | null; scene_id?: string | null }[] }>(
    page, 'GET', `/projects/${await currentProjectId(page)}/timeline`)
  expect(withScene.scenes.length).toBe(1)
  expect(withScene.clips.every((c) => c.scene_id && !c.url)).toBe(true)
  await page.keyboard.press('Escape')

  // Export MP3
  await page.getByRole('navigation', { name: 'Project sections' }).getByRole('button', { name: 'Export' }).click()
  await page.getByRole('button', { name: 'Start export' }).click()
  await expect(page.getByRole('button', { name: 'E2E Episode.mp3 MP3' })).toBeVisible({ timeout: 120_000 })
  await expect(page.getByText(/-?1[56]\.\d+ LUFS|−?1[56]\.\d+ LUFS/).first()).toBeVisible()
  await app.close()
})
