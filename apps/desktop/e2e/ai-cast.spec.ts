import { test, expect } from '@playwright/test'
import { apiCall, launch } from './helpers'

// The AI writer's cast is editable in place: add a speaker, name them and give a persona without leaving the tab.
test('AI writer can add and edit cast members', async () => {
  const { app, page } = await launch()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 90_000 })
  const project = await apiCall<{ id: string }>(page, 'POST', '/projects', { name: 'AI Cast Test', type: 'podcast', speakers: [] })

  await page.reload()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: 'Projects' }).click()
  await page.getByText('AI Cast Test').click()
  await page.getByRole('button', { name: 'AI writer' }).click()

  const add = page.getByRole('button', { name: 'Add speaker' })
  await add.click()
  await add.click()
  await expect(page.getByLabel('Speaker name')).toHaveCount(2)

  const first = page.getByLabel('Speaker name').first()
  await first.fill('MIA')
  await first.blur()
  const persona = page.getByLabel('Persona for MIA')
  await persona.fill('curious host')
  await persona.blur()

  await expect
    .poll(async () => (await apiCall<{ name: string; persona: string | null }[]>(page, 'GET', `/projects/${project.id}/speakers`)).map((s) => [s.name, s.persona]))
    .toEqual([['MIA', 'curious host'], ['Speaker 2', null]])
  await expect(page.getByRole('button', { name: /Generate outline/ })).toBeEnabled()
  await app.close()
})
