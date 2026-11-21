import { test, expect } from '@playwright/test'
import { apiCall, launch } from './helpers'

// Regression: typing in a dialog re-rendered it, the dialog moved focus to its Close button on every keystroke,
// and a space then "clicked" Close. Type key by key (fill() sets the value in one event and hid the bug).
test('typing a voice name with spaces keeps the save dialog open', async () => {
  const { app, page } = await launch()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 90_000 })
  await apiCall(page, 'PUT', '/settings', { show_mock_engine: true, default_engine: 'mock', tools_engine: 'mock' })
  await page.reload()
  await expect(page.getByText('Backend connected')).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: 'Voices' }).click()
  await page.getByRole('button', { name: 'Design from description' }).first().click()
  await page.getByLabel('Voice description').fill('An enormous ancient man with a very deep, slow, booming voice.')
  await page.getByRole('combobox').first().selectOption('mock')
  await page.getByRole('button', { name: /Generate voices/ }).click()
  await page.getByRole('button', { name: 'Save this voice' }).first().click({ timeout: 60_000 })

  const dialog = page.getByRole('dialog', { name: 'Save designed voice' })
  const name = dialog.getByLabel('Name')
  await expect(name).toBeFocused() // initial focus on the first field, not the Close button
  const typed = 'Ancient giant Brannoch the Old'
  await page.keyboard.type(typed, { delay: 25 })
  await expect(dialog).toBeVisible()
  await expect(name).toHaveValue(typed)
  await expect(name).toBeFocused()
  await dialog.getByLabel('Tags').click()
  await page.keyboard.type('fantasy, giant', { delay: 25 })
  await expect(dialog.getByLabel('Tags')).toHaveValue('fantasy, giant')
  await page.keyboard.press('Escape') // Escape still closes
  await expect(dialog).toBeHidden()
  await app.close()
})
