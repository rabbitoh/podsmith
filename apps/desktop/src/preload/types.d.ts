export interface BackendInfo {
  url: string
  token: string
  port: number
  dataDir: string
}

export type BackendResult = { ok: true; info: BackendInfo } | { ok: false; error: string; status: string }

export interface AppConfig {
  dataDir: string
  firstRunDone: boolean
}

export interface SecretStatus {
  anthropic: boolean
  unsloth: boolean
}

export interface PodsmithBridge {
  getBackend: () => Promise<BackendResult>
  restartBackend: () => Promise<boolean>
  onBackendStatus: (cb: (message: string) => void) => () => void
  getConfig: () => Promise<AppConfig>
  setDataDir: (dir: string) => Promise<AppConfig>
  setFirstRunDone: (done: boolean) => Promise<boolean>
  chooseFolder: (title: string) => Promise<string | null>
  reveal: (path: string) => Promise<boolean>
  openPath: (path: string) => Promise<boolean>
  /** open a folder inside the data folder in Explorer: [] is the data folder, ['projects', id] a project's */
  openFolder: (parts: string[]) => Promise<boolean>
  /** save a copy of a file in the data folder where the user chooses; the new path, or null if cancelled */
  saveCopy: (path: string, defaultName: string) => Promise<string | null>
  /** put a picture from the data folder on the clipboard */
  copyImage: (path: string) => Promise<boolean>
  installFfmpeg: () => Promise<{ ok: boolean; output: string }>
  secrets: {
    status: () => Promise<SecretStatus>
    setAnthropic: (key: string | null) => Promise<SecretStatus>
    setUnsloth: (key: string | null) => Promise<SecretStatus>
  }
}

declare global {
  interface Window {
    podsmith: PodsmithBridge
  }
}
