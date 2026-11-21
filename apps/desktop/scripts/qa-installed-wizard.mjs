/* global process, console, window, fetch */
// Phase 12 acceptance (MASTER_PROMPT §12): drive the *installed* app's first-run wizard through its real UI.
//
//   node scripts/qa-installed-wizard.mjs [--out <dir>] [--engines all|qwen3,tools] [--no-starters]
//
// Launches %LOCALAPPDATA%\Programs\Podsmith\Podsmith.exe with the default data dir, accepts it, passes the system
// check, installs the chosen engines (env + models + self-test), optionally creates starter voices, finishes, then
// prints every engine's status and last self-test from the backend. Screenshots go to --out.
import { _electron as electron } from '@playwright/test'
import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

const arg = (name, def) => {
  const i = process.argv.indexOf(name)
  return i > 0 ? process.argv[i + 1] : def
}
const out = arg('--out', join(process.cwd(), 'qa-installed'))
const wanted = arg('--engines', 'all')
const starters = !process.argv.includes('--no-starters')
mkdirSync(out, { recursive: true })
const exe = join(process.env.LOCALAPPDATA, 'Programs', 'Podsmith', 'Podsmith.exe')
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(5)}s]`, ...a)
const shot = async (page, name) => page.screenshot({ path: join(out, `${name}.png`), fullPage: true })

const env = {}
for (const [k, v] of Object.entries(process.env)) if (v !== undefined && !['ELECTRON_RUN_AS_NODE', 'PODSMITH_DATA_DIR'].includes(k)) env[k] = v

const app = await electron.launch({ executablePath: exe, env, timeout: 120_000 })
const page = await app.firstWindow()
const api = (method, path, body) =>
  page.evaluate(
    async ({ method, path, body }) => {
      const res = await window.podsmith.getBackend()
      if (!res.ok) throw new Error(res.error)
      const r = await fetch(`${res.info.url}/api/v1${path}`, {
        method,
        headers: { Authorization: `Bearer ${res.info.token}`, 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body)
      })
      if (!r.ok) throw new Error(`${r.status} ${await r.text()}`)
      return await r.json()
    },
    { method, path, body }
  )

try {
  // 1. boot: the first launch creates the backend's Python env (status text streams while it works)
  log('waiting for the wizard (first launch prepares the Python environment)…')
  const welcome = page.getByRole('heading', { name: 'Welcome to Podsmith' })
  let last = ''
  while (!(await welcome.isVisible().catch(() => false))) {
    const status = (await page.locator('[role=status]').first().textContent().catch(() => '')) ?? ''
    if (status && status !== last) log('boot:', status.slice(0, 140))
    last = status
    if (Date.now() - t0 > 30 * 60_000) throw new Error('wizard did not appear within 30 min')
    await page.waitForTimeout(2000)
  }
  const dataDir = await page.getByLabel('Data folder').inputValue()
  log('welcome — data folder:', dataDir)
  await shot(page, '1-welcome')
  await page.getByRole('button', { name: 'Continue' }).click()

  // 2. system check
  await page.getByRole('heading', { name: 'System check' }).waitFor()
  await page.getByText(/FFmpeg found|FFmpeg not found/).waitFor({ timeout: 60_000 })
  const checks = await page.locator('section').first().innerText()
  log('system check:\n' + checks.split('\n').filter((l) => l.trim()).map((l) => '    ' + l).join('\n'))
  await shot(page, '2-system')
  await page.getByRole('button', { name: 'Continue' }).click()

  // 3. engines
  await page.getByRole('heading', { name: 'Choose speech engines' }).waitFor()
  const boxes = page.locator('label:has(input[type=checkbox])')
  const n = await boxes.count()
  for (let i = 0; i < n; i++) {
    const label = boxes.nth(i)
    const name = (await label.locator('span.font-semibold').textContent()) ?? ''
    const box = label.locator('input[type=checkbox]')
    const want = wanted === 'all' || wanted.split(',').some((w) => name.toLowerCase().includes(w.toLowerCase()))
    if ((await box.isChecked()) !== want) await box.click()
    log(`engine ${want ? '[x]' : '[ ]'} ${name} ${(await label.locator('span.text-faint').textContent()) ?? ''}`)
  }
  log((await page.getByText(/GB to download/).textContent()) ?? '')
  await shot(page, '3-engines')
  await page.getByRole('button', { name: 'Install' }).click()

  // 4. install + self-test
  await page.getByRole('heading', { name: 'Installing' }).waitFor()
  const cont = page.getByRole('button', { name: 'Continue' })
  let lastSummary = ''
  while (!(await cont.isEnabled())) {
    const summary = (await page.locator('section').first().innerText()).split('\n').filter((l) => l.trim()).slice(2).join(' | ')
    if (summary !== lastSummary) log('install:', summary.slice(0, 400))
    lastSummary = summary
    if (Date.now() - t0 > 180 * 60_000) throw new Error('install did not finish within 3 h')
    await page.waitForTimeout(15_000)
  }
  log('install finished:', (await page.locator('section').first().innerText()).split('\n').filter((l) => l.trim()).slice(2).join(' | '))
  await shot(page, '4-installed')
  await cont.click()

  // 5. starter voices (optional)
  await page.getByText(/starter voices/i).first().waitFor()
  const create = page.getByRole('button', { name: 'Create starter voices' })
  if (starters && (await create.isEnabled())) {
    await create.click()
    await page.getByText('Starter voices added to your library.').waitFor({ timeout: 30 * 60_000 })
    log('starter voices created')
    await shot(page, '5-voices')
    await page.getByRole('button', { name: 'Continue' }).click()
  } else {
    log('starter voices skipped')
    await page.getByRole('button', { name: /Skip|Not now/ }).first().click()
  }

  // 6. done
  await page.getByRole('heading', { name: "You're ready" }).waitFor()
  await page.getByRole('button', { name: 'Open Podsmith' }).click()
  await page.waitForTimeout(2000)
  await shot(page, '6-app')

  const engines = await api('GET', '/engines')
  const report = { dataDir, minutes: +((Date.now() - t0) / 60_000).toFixed(1), engines: [] }
  for (const e of engines) {
    if (e.kind === 'mock') continue
    report.engines.push({ id: e.id, status: e.status, measured: e.measured, error: e.error })
  }
  const voices = await api('GET', '/voices')
  report.voices = voices.map((v) => `${v.name} (${v.design_engine ?? v.kind})`)
  const cfg = await page.evaluate(() => window.podsmith.getConfig())
  report.firstRunDone = cfg.firstRunDone
  writeFileSync(join(out, 'report.json'), JSON.stringify(report, null, 2))
  log('REPORT ' + JSON.stringify(report, null, 2))
} catch (err) {
  await shot(page, 'error').catch(() => {})
  log('FAILED:', err?.message ?? err)
  process.exitCode = 1
} finally {
  await app.close().catch(() => {})
}
