/** API keys stored with Electron safeStorage (Windows DPAPI). Never written in plain text. */
import { app, safeStorage } from 'electron'
import { existsSync, readFileSync, writeFileSync, renameSync } from 'node:fs'
import { join } from 'node:path'

const file = (): string => join(app.getPath('userData'), 'secrets.json')

type Store = Record<string, string> // name -> base64 ciphertext

function read(): Store {
  try {
    return existsSync(file()) ? (JSON.parse(readFileSync(file(), 'utf-8')) as Store) : {}
  } catch {
    return {}
  }
}

function write(store: Store): void {
  const tmp = `${file()}.tmp`
  writeFileSync(tmp, JSON.stringify(store), 'utf-8')
  renameSync(tmp, file())
}

export function setSecret(name: string, value: string | null): void {
  const store = read()
  if (!value) {
    delete store[name]
  } else {
    if (!safeStorage.isEncryptionAvailable()) throw new Error('Secure storage is not available on this system')
    store[name] = safeStorage.encryptString(value).toString('base64')
  }
  write(store)
}

export function getSecret(name: string): string | null {
  const enc = read()[name]
  if (!enc || !safeStorage.isEncryptionAvailable()) return null
  try {
    return safeStorage.decryptString(Buffer.from(enc, 'base64'))
  } catch {
    return null
  }
}

export function hasSecret(name: string): boolean {
  return Boolean(read()[name])
}
