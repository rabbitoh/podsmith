import { test, expect } from '@playwright/test'
import { apiCall, launch } from './helpers'

// Character effects: pick a preset in the voice drawer, audition it, save it on the voice.
test('voice effects preview and save', async () => {
  const { app, page } = await launch()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 90_000 })
  await apiCall(page, 'PUT', '/settings', { show_mock_engine: true, default_engine: 'mock', tools_engine: 'mock' })
  const design = await apiCall<{ job_id: string }>(page, 'POST', '/voices/design', { description: 'A deep, slow storyteller voice', engine: 'mock', n: 1 })
  for (let i = 0; i < 100; i++) {
    if ((await apiCall<{ status: string }>(page, 'GET', `/jobs/${design.job_id}`)).status === 'done') break
    await page.waitForTimeout(200)
  }
  const saved = await apiCall<{ voice: { id: string } }>(page, 'POST', `/voices/design/${design.job_id}/save`, { candidate_index: 0, name: 'Brannoch' })

  await page.reload()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: 'Voices' }).click()
  await page.getByText('Brannoch', { exact: true }).click()
  const panel = page.getByLabel('Voice effects')
  await expect(panel).toBeVisible()
  await panel.getByRole('button', { name: 'Giant' }).click()
  await expect(panel.getByText('Not saved')).toBeVisible()
  await panel.getByRole('button', { name: 'Preview' }).click()
  await expect(page.getByLabel('effects preview').first()).toBeVisible({ timeout: 30_000 })
  await panel.getByRole('button', { name: 'Save effects' }).click()
  await expect(panel.getByText('Not saved')).toBeHidden({ timeout: 15_000 })
  const v = await apiCall<{ effects: { preset: string; pitch: number } | null }>(page, 'GET', `/voices/${saved.voice.id}`)
  expect(v.effects?.preset).toBe('giant')
  expect(v.effects?.pitch).toBe(-4)
  await app.close()
})
