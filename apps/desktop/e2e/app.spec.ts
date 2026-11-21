import { test, expect } from '@playwright/test'
import { launch } from './helpers'

test('app launches and connects to the backend', async () => {
  const { app, page } = await launch()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 90_000 })
  await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible()
  await app.close()
})
