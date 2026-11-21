/* global process, console, window, fetch */
// Install and self-test one engine in the *installed* app through its own API (as Settings -> Engines does).
//
//   node scripts/qa-installed-engine.mjs maya1
import { _electron as electron } from '@playwright/test'
import { join } from 'node:path'

const engine = process.argv[2]
if (!engine) throw new Error('usage: node scripts/qa-installed-engine.mjs <engine-id>')
const exe = join(process.env.LOCALAPPDATA, 'Programs', 'Podsmith', 'Podsmith.exe')
const env = {}
for (const [k, v] of Object.entries(process.env)) if (v !== undefined && !['ELECTRON_RUN_AS_NODE', 'PODSMITH_DATA_DIR'].includes(k)) env[k] = v
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(5)}s]`, ...a)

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
const wait = async (jobId, label) => {
  let last = ''
  for (;;) {
    const j = await api('GET', `/jobs/${jobId}`)
    if (j.message && j.message !== last) log(`${label}: ${j.message}`)
    last = j.message ?? last
    if (['done', 'failed', 'cancelled'].includes(j.status)) return j
    await page.waitForTimeout(3000)
  }
}

try {
  await page.getByText('Backend connected').waitFor({ timeout: 300_000 })
  let e = (await api('GET', '/engines')).find((x) => x.id === engine)
  log(`${engine} status: ${e?.status}`)
  if (e?.status === 'not_installed') {
    const inst = await wait((await api('POST', `/engines/${engine}/install`)).job_id, 'install')
    log(`install: ${inst.status} ${inst.error ?? ''}`)
    if (inst.status !== 'done') throw new Error(inst.error)
  }
  const st = await wait((await api('POST', `/engines/${engine}/selftest`)).job_id, 'selftest')
  log(`selftest: ${st.status} ${st.error ?? ''} ${JSON.stringify(st.result ?? {})}`)
  e = (await api('GET', '/engines')).find((x) => x.id === engine)
  log(`REPORT ${JSON.stringify({ engine, status: e.status, measured: e.measured, selftest: st.status })}`)
  if (st.status !== 'done') process.exitCode = 1
} catch (err) {
  log('FAILED:', err?.message ?? err)
  process.exitCode = 1
} finally {
  await app.close().catch(() => {})
}
