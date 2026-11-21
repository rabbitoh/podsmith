import { test, expect } from '@playwright/test'
import { apiCall, launch } from './helpers'

// MASTER_PROMPT §11.2: the first-run wizard end to end, with the mock engine standing in for real ones.
test('first-run wizard completes with the mock engine', async () => {
  const { app, page } = await launch({ firstRunDone: false })
  await expect(page.getByRole('heading', { name: 'Welcome to Podsmith' })).toBeVisible({ timeout: 90_000 })
  await apiCall(page, 'PUT', '/settings', { show_mock_engine: true, tools_engine: 'mock' })
  await page.reload() // pick up the setting; the wizard restarts at its first step
  await expect(page.getByRole('heading', { name: 'Welcome to Podsmith' })).toBeVisible({ timeout: 30_000 })
  await expect(page.getByLabel('Data folder')).not.toHaveValue('')
  await page.getByRole('button', { name: 'Continue' }).click()

  await expect(page.getByRole('heading', { name: 'System check' })).toBeVisible()
  await expect(page.getByText(/FFmpeg found/)).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: 'Continue' }).click()

  await expect(page.getByRole('heading', { name: 'Choose speech engines' })).toBeVisible()
  const rows = page.locator('label:has(input[type=checkbox])')
  await expect(rows.first()).toBeVisible()
  for (let i = 0; i < (await rows.count()); i++) {
    const row = rows.nth(i)
    const isMock = /mock/i.test((await row.locator('span.font-semibold').textContent()) ?? '')
    const box = row.locator('input[type=checkbox]')
    if ((await box.isChecked()) !== isMock) await box.click()
  }
  await page.getByRole('button', { name: 'Install' }).click()

  await expect(page.getByRole('heading', { name: 'Installing' })).toBeVisible()
  await expect(page.getByText('Ready', { exact: true })).toBeVisible({ timeout: 90_000 })
  await expect(page.getByRole('button', { name: 'Hear self-test' })).toBeVisible()
  await page.getByRole('button', { name: 'Continue' }).click()

  await page.getByRole('button', { name: 'Skip' }).click() // starter voices need Qwen3
  await expect(page.getByRole('heading', { name: "You're ready" })).toBeVisible()
  await page.getByRole('button', { name: 'Open Podsmith' }).click()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 30_000 })
  expect((await page.evaluate(() => window.podsmith.getConfig())).firstRunDone).toBe(true)
  const mock = (await apiCall<{ id: string; measured: Record<string, unknown> }[]>(page, 'GET', '/engines')).find((e) => e.id === 'mock')
  expect(mock).toBeTruthy()
  await app.close()
})
