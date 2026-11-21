import { test, expect } from '@playwright/test'
import { apiCall, launch } from './helpers'

interface Job {
  status: string
}

// The Render menu picks one engine for every line; the button then shows it and the project remembers it.
test('render every line with a chosen engine', async () => {
  const { app, page } = await launch()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 90_000 })
  await apiCall(page, 'PUT', '/settings', { show_mock_engine: true, default_engine: 'mock', tools_engine: 'mock' })
  const { job_id } = await apiCall<{ job_id: string }>(page, 'POST', '/voices/design', { description: 'Warm host', engine: 'mock', n: 1 })
  await expect.poll(async () => (await apiCall<Job>(page, 'GET', `/jobs/${job_id}`)).status, { timeout: 60_000 }).toBe('done')
  const saved = await apiCall<{ voice: { id: string } }>(page, 'POST', `/voices/design/${job_id}/save`, { candidate_index: 0, name: 'Host' })
  const project = await apiCall<{ id: string }>(page, 'POST', '/projects', { name: 'Engine Pick', type: 'podcast', speakers: [{ name: 'MIA', voice_id: saved.voice.id }] })
  await apiCall(page, 'POST', `/projects/${project.id}/import-script/json`, { content: 'MIA: [excited] Hello there.\nMIA: Second line.', commit: true })

  await page.reload()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: 'Projects' }).click()
  await page.getByText('Engine Pick').click()
  await page.getByRole('button', { name: 'Choose the engine for every line' }).click()
  const menu = page.getByRole('menu')
  await expect(menu.getByRole('menuitemradio', { name: /Each voice's own engine/ })).toHaveAttribute('aria-checked', 'true')
  const mock = menu.getByRole('menuitemradio').nth(1)
  const mockName = (await mock.locator('span.text-sm').textContent()) ?? ''
  await mock.click()
  await expect(menu).toBeHidden()
  await expect(page.getByRole('button', { name: new RegExp(`^Render.*· ${mockName}`) })).toBeVisible({ timeout: 15_000 })
  await expect
    .poll(async () => (await apiCall<{ settings: { render_engine: string | null } }>(page, 'GET', `/projects/${project.id}`)).settings.render_engine)
    .toBe('mock')
  await app.close()
})
