/** Tiny per-user config (data directory location) kept in Electron's userData folder. */
import { app } from 'electron'
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

export interface AppConfig {
  dataDir: string
  firstRunDone: boolean
}

const file = (): string => join(app.getPath('userData'), 'podsmith.json')

export function defaultDataDir(): string {
  if (process.env.PODSMITH_DATA_DIR) return process.env.PODSMITH_DATA_DIR
  if (process.platform === 'win32' && existsSync('D:\\')) return 'D:\\Podsmith'
  return join(app.getPath('appData'), '..', 'Local', 'Podsmith')
}

export function loadConfig(): AppConfig {
  const fallback: AppConfig = { dataDir: defaultDataDir(), firstRunDone: false }
  let cfg = fallback
  try {
    if (existsSync(file())) cfg = { ...fallback, ...(JSON.parse(readFileSync(file(), 'utf-8')) as Partial<AppConfig>) }
  } catch {
    /* use defaults */
  }
  // Test/dev override always wins.
  if (process.env.PODSMITH_DATA_DIR) cfg = { ...cfg, dataDir: process.env.PODSMITH_DATA_DIR }
  return cfg
}

export function saveConfig(cfg: AppConfig): void {
  writeFileSync(file(), JSON.stringify(cfg, null, 2), 'utf-8')
}
