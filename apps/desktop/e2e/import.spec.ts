import { test, expect } from '@playwright/test'
import { apiCall, launch } from './helpers'

// MASTER_PROMPT §11.2: importing a script with an unknown speaker opens the cast-mapping dialog.
test('import with an unknown speaker maps them to the cast', async () => {
  const { app, page } = await launch()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 90_000 })
  const project = await apiCall<{ id: string }>(page, 'POST', '/projects', {
    name: 'Import Test',
    type: 'dialogue',
    speakers: [{ name: 'MIA' }, { name: 'JACK' }]
  })

  await page.reload() // the project list was cached before the API created the project
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: 'Projects' }).click()
  await page.getByText('Import Test').click()
  await page.getByRole('button', { name: 'Import a script' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.locator('textarea').fill(
    ['MIA: Welcome back, everyone.', 'PRIYA: Thanks for having me on the show.', 'JACK (speed=fast): Great to meet you.'].join('\n')
  )
  await dialog.getByRole('button', { name: 'Preview' }).click()

  await expect(dialog.getByText('New speakers found')).toBeVisible()
  await expect(dialog.getByText('Line 3: bad speed')).toBeVisible() // parse problems are warnings, not failures
  const row = dialog.locator('div.flex.items-center.gap-2', { hasText: 'PRIYA' })
  await row.getByRole('combobox').selectOption({ label: 'Map to existing: JACK' })
  await dialog.getByRole('button', { name: /Import 3 lines/ }).click()
  await expect(dialog).toBeHidden()

  const [lines, speakers] = await Promise.all([
    apiCall<{ text: string; speaker_id: string }[]>(page, 'GET', `/projects/${project.id}/lines`),
    apiCall<{ id: string; name: string }[]>(page, 'GET', `/projects/${project.id}/speakers`)
  ])
  const jack = speakers.find((s) => s.name === 'JACK')!
  expect(speakers.map((s) => s.name).sort()).toEqual(['JACK', 'MIA']) // no PRIYA speaker created
  expect(lines.find((l) => l.text.startsWith('Thanks'))?.speaker_id).toBe(jack.id)
  expect(lines).toHaveLength(3)
  await app.close()
})
