import { test, expect } from '@playwright/test'
import { apiCall, launch } from './helpers'

// MASTER_PROMPT §2: input latency < 100 ms while rendering, smooth scrolling of a 1,800-line script.
test('1,800-line script stays responsive while rendering', async () => {
  test.setTimeout(240_000)
  const { app, page } = await launch()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 90_000 })
  await apiCall(page, 'PUT', '/settings', { show_mock_engine: true, default_engine: 'mock', tools_engine: 'mock' })
  const design = await apiCall<{ job_id: string }>(page, 'POST', '/voices/design', { description: 'A friendly test voice', engine: 'mock', n: 1 })
  for (let i = 0; i < 100; i++) {
    const j = await apiCall<{ status: string }>(page, 'GET', `/jobs/${design.job_id}`)
    if (j.status === 'done') break
    await page.waitForTimeout(200)
  }
  const voice = await apiCall<{ voice: { id: string } }>(page, 'POST', `/voices/design/${design.job_id}/save`, { candidate_index: 0, name: 'Perf' })
  const project = await apiCall<{ id: string }>(page, 'POST', '/projects', {
    name: 'Perf 1800',
    type: 'podcast',
    speakers: [{ name: 'MIA', voice_id: voice.voice.id }, { name: 'JACK', voice_id: voice.voice.id }]
  })
  const lines = Array.from({ length: 1800 }, (_, i) => `${i % 2 ? 'JACK' : 'MIA'}: Line ${i + 1} of the long episode, talking about coffee and the coast.`)
  await apiCall(page, 'POST', `/projects/${project.id}/import-script/json`, { content: lines.join('\n'), commit: true })
  await apiCall(page, 'POST', `/projects/${project.id}/render`, {}) // keeps the queue busy for the whole test

  await page.reload()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: 'Projects' }).click()
  await page.getByText('Perf 1800').click()
  const list = page.getByRole('list', { name: 'Script lines' })
  await expect(list.getByRole('listitem').first()).toBeVisible({ timeout: 30_000 })
  const rendered = await list.getByRole('listitem').count()
  expect(rendered).toBeLessThan(200) // virtualised: only the visible window is in the DOM

  // scroll the whole script, one step per animation frame, recording frame-to-frame times
  const frames = await page.evaluate(async () => {
    const el = document.querySelector('[aria-label="Script lines"]') as HTMLElement
    const times: number[] = []
    let last = performance.now()
    for (let i = 0; i < 150; i++) {
      el.scrollTop += el.scrollHeight / 150
      await new Promise(requestAnimationFrame)
      const now = performance.now()
      times.push(now - last)
      last = now
    }
    return times.sort((a, b) => a - b)
  })
  const p95Frame = frames[Math.floor(frames.length * 0.95)] ?? Infinity

  // keystroke -> next painted frame, while render status events keep arriving
  await page.evaluate(() => {
    const el = document.querySelector('[aria-label="Script lines"]') as HTMLElement
    el.scrollTop = 0
  })
  const editor = list.getByRole('listitem').first().locator('textarea, input, [contenteditable="true"]').first()
  await editor.click()
  await page.evaluate(() => {
    const w = window as unknown as { __lat: number[] }
    w.__lat = []
    document.addEventListener('keydown', (e) => {
      const t0 = e.timeStamp
      requestAnimationFrame(() => requestAnimationFrame(() => w.__lat.push(performance.now() - t0)))
    }, true)
  })
  await page.keyboard.press('End')
  for (const ch of ' quick typing test while rendering') await page.keyboard.type(ch, { delay: 30 })
  await page.waitForTimeout(300)
  const lat = (await page.evaluate(() => (window as unknown as { __lat: number[] }).__lat)).sort((a, b) => a - b)
  const p95Input = lat[Math.floor(lat.length * 0.95)] ?? Infinity
  const pending = await apiCall<unknown[]>(page, 'GET', `/jobs?status=queued,running&project_id=${project.id}`)
  console.log(`PERF rendered_rows=${rendered} scroll_p95_frame_ms=${p95Frame.toFixed(1)} input_p95_ms=${p95Input.toFixed(1)} input_max_ms=${(lat[lat.length - 1] ?? Infinity).toFixed(1)} keys=${lat.length} jobs_still_pending=${pending.length}`)
  expect(pending.length).toBeGreaterThan(0) // the measurements were taken while rendering
  expect(p95Input).toBeLessThan(100)
  expect(p95Frame).toBeLessThan(50)
  await app.close()
})
