import { test, expect } from '@playwright/test'
import { apiCall, launch } from './helpers'

interface Job {
  status: string
}

// The Video tab lists the cast for portraits and explains when ComfyUI isn't reachable; the status bar's Eject
// stops the speech engines that a design job started.
test('video tab and ejecting idle speech engines', async () => {
  const { app, page } = await launch()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 90_000 })
  await apiCall(page, 'PUT', '/settings', { show_mock_engine: true, default_engine: 'mock', tools_engine: 'mock', video: { comfy_url: 'http://127.0.0.1:9' } })
  const { job_id } = await apiCall<{ job_id: string }>(page, 'POST', '/voices/design', { description: 'Calm narrator', engine: 'mock', n: 1 })
  await expect.poll(async () => (await apiCall<Job>(page, 'GET', `/jobs/${job_id}`)).status, { timeout: 60_000 }).toBe('done')
  await apiCall(page, 'POST', '/projects', { name: 'Video Test', type: 'podcast', speakers: [{ name: 'MIA' }, { name: 'JACK' }] })

  await page.reload()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 30_000 })
  // the design job left the mock worker running: eject it from the status bar
  const eject = page.getByRole('button', { name: 'Eject' })
  await expect(eject).toBeVisible({ timeout: 15_000 })
  await eject.click()
  await expect(page.getByText('Speech models ejected')).toBeVisible()
  await expect(eject).toBeHidden()

  await page.getByRole('button', { name: 'Projects' }).click()
  await page.getByText('Video Test').click()
  await page.getByRole('button', { name: 'Video', exact: true }).click()
  await expect(page.getByText('ComfyUI not reachable')).toBeVisible({ timeout: 30_000 })
  await expect(page.getByRole('button', { name: 'Add portrait for MIA' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Add portrait for JACK' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Render video' })).toBeDisabled()

  // background-video mode: prompt-made footage with independent overlay toggles
  await page.getByRole('button', { name: /Background video/ }).click()
  await expect(page.getByText('What should the footage show?')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Add portrait for MIA' })).toBeHidden()
  const names = page.getByLabel('Speaker names')
  await expect(names).toBeChecked()
  await names.uncheck()
  await expect(names).not.toBeChecked()
  const projects = await apiCall<{ id: string; name: string }[]>(page, 'GET', '/projects')
  const pid = projects.find((p) => p.name === 'Video Test')!.id
  await expect
    .poll(async () => (await apiCall<{ settings: { mode: string }; bg: { speakers: boolean; subtitles: boolean } }>(page, 'GET', `/projects/${pid}/video`)))
    .toMatchObject({ settings: { mode: 'background' }, bg: { speakers: false, subtitles: true } })
  await app.close()
})
