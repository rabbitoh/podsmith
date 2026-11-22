import { _electron as electron, type ElectronApplication, type Page } from '@playwright/test'
import { mkdtempSync, writeFileSync, mkdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

export interface Launched {
  app: ElectronApplication
  page: Page
  dataDir: string
}

/** Launch the built app against a throwaway data dir, with the first-run wizard already completed. */
export async function launch(opts: { firstRunDone?: boolean } = {}): Promise<Launched> {
  const root = mkdtempSync(join(tmpdir(), 'podsmith-e2e-'))
  const userData = join(root, 'userdata')
  const dataDir = join(root, 'data')
  mkdirSync(userData, { recursive: true })
  writeFileSync(join(userData, 'podsmith.json'), JSON.stringify({ dataDir, firstRunDone: opts.firstRunDone ?? true }))
  const env: Record<string, string> = {}
  for (const [k, v] of Object.entries(process.env)) if (v !== undefined && k !== 'ELECTRON_RUN_AS_NODE') env[k] = v
  const app = await electron.launch({
    args: [resolve(__dirname, '..', 'out', 'main', 'index.js')],
    cwd: resolve(__dirname, '..'),
    // off-screen and unfocused unless PODSMITH_E2E_SHOW=1 (to watch a run)
    env: { ...env, PODSMITH_USER_DATA: userData, PODSMITH_DATA_DIR: dataDir, PODSMITH_E2E: '1', PODSMITH_E2E_BACKGROUND: env.PODSMITH_E2E_SHOW === '1' ? '0' : '1' }
  })
  const page = await app.firstWindow()
  return { app, page, dataDir }
}

/** Call the backend API from inside the renderer (uses the app's own token). */
export async function apiCall<T>(page: Page, method: string, path: string, body?: unknown): Promise<T> {
  return await page.evaluate(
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
}
