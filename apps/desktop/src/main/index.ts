import { app, BrowserWindow, clipboard, ClipboardItem, ipcMain, dialog, shell, session } from 'electron'
import { basename, extname, join, resolve, sep } from 'node:path'
import { copyFileSync, mkdirSync, readFileSync } from 'node:fs'
import { spawn } from 'node:child_process'
import { BackendProcess, type BackendInfo } from './backend-process'
import { getSecret, hasSecret, setSecret } from './secrets'
import { loadConfig, saveConfig } from './app-config'

const backend = new BackendProcess()
let mainWindow: BrowserWindow | null = null
let backendPromise: Promise<BackendInfo> | null = null
let backendError: string | null = null
let statusMessage = 'Starting…'
let quitting = false

if (process.env.PODSMITH_USER_DATA) app.setPath('userData', process.env.PODSMITH_USER_DATA)

if (!app.requestSingleInstanceLock()) {
  app.quit()
}

app.on('second-instance', () => {
  if (mainWindow) {
    if (mainWindow.isMinimized()) mainWindow.restore()
    mainWindow.focus()
  }
})

function sendStatus(message: string): void {
  statusMessage = message
  mainWindow?.webContents.send('backend:status', message)
}

function startBackend(): Promise<BackendInfo> {
  const cfg = loadConfig()
  backendError = null
  backendPromise = backend
    .start({ dataDir: cfg.dataDir, anthropicKey: getSecret('anthropic'), unslothKey: getSecret('unsloth'), onStatus: sendStatus })
    .then((info) => {
      sendStatus('Backend connected')
      return info
    })
    .catch((err: Error) => {
      backendError = err.message
      sendStatus('Backend failed')
      throw err
    })
  return backendPromise
}

function createWindow(): void {
  // e2e runs open the window off-screen, unfocused and off the taskbar so tests don't take over the desktop.
  // It stays "shown" (not minimized), so the page keeps rendering and Playwright's checks behave as normal.
  const background = process.env.PODSMITH_E2E === '1' && process.env.PODSMITH_E2E_BACKGROUND === '1'
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1100,
    minHeight: 700,
    backgroundColor: '#0e1014',
    title: 'Podsmith',
    autoHideMenuBar: true,
    show: false,
    ...(background ? { x: -20000, y: -20000, skipTaskbar: true } : {}),
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      spellcheck: true,
      ...(background ? { backgroundThrottling: false } : {})
    }
  })
  mainWindow.once('ready-to-show', () => {
    if (!background) return mainWindow?.show()
    mainWindow?.setPosition(-20000, -20000)
    mainWindow?.showInactive()
  })
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  mainWindow.webContents.on('will-navigate', (e, url) => {
    if (!url.startsWith('http://localhost') && !url.startsWith('file://')) e.preventDefault()
  })
  if (!app.isPackaged && process.env.ELECTRON_RENDERER_URL) {
    void mainWindow.loadURL(process.env.ELECTRON_RENDERER_URL)
  } else {
    void mainWindow.loadFile(join(__dirname, '../renderer/index.html'))
  }
}

function insideDataDir(p: string): boolean {
  const base = resolve(loadConfig().dataDir) + sep
  return resolve(p).toLowerCase().startsWith(base.toLowerCase())
}

function registerIpc(): void {
  ipcMain.handle('backend:get', async () => {
    if (!backendPromise) startBackend()
    try {
      const info = await backendPromise!
      return { ok: true, info }
    } catch {
      return { ok: false, error: backendError ?? 'Unknown error', status: statusMessage }
    }
  })
  ipcMain.handle('backend:status', () => statusMessage)
  ipcMain.handle('backend:restart', async () => {
    await backend.stop()
    backendPromise = null
    startBackend()
    return true
  })
  ipcMain.handle('config:get', () => loadConfig())
  ipcMain.handle('config:setDataDir', async (_e, dataDir: string) => {
    const cfg = loadConfig()
    saveConfig({ ...cfg, dataDir })
    await backend.stop()
    backendPromise = null
    startBackend()
    return loadConfig()
  })
  ipcMain.handle('config:setFirstRunDone', (_e, done: boolean) => {
    saveConfig({ ...loadConfig(), firstRunDone: done })
    return true
  })
  ipcMain.handle('dialog:chooseFolder', async (_e, title: string) => {
    const res = await dialog.showOpenDialog(mainWindow!, { title, properties: ['openDirectory', 'createDirectory'] })
    return res.canceled ? null : res.filePaths[0]
  })
  ipcMain.handle('shell:reveal', (_e, p: string) => {
    if (!insideDataDir(p)) return false
    shell.showItemInFolder(p)
    return true
  })
  ipcMain.handle('shell:openPath', async (_e, p: string) => {
    if (!insideDataDir(p)) return false
    await shell.openPath(p)
    return true
  })
  // a folder in the data folder (e.g. ['sequences', id]) in Explorer, made first if nothing has been saved there yet
  ipcMain.handle('shell:openFolder', async (_e, parts: string[]) => {
    const base = resolve(loadConfig().dataDir)
    const p = resolve(base, ...parts.map(String))
    if (p !== base && !insideDataDir(p)) return false
    mkdirSync(p, { recursive: true })
    return (await shell.openPath(p)) === ''
  })
  // a copy of a file from the data folder (e.g. a picture from the Images page) wherever the user chooses
  ipcMain.handle('file:saveCopy', async (_e, p: string, defaultName: string) => {
    if (!insideDataDir(p)) return null
    const ext = extname(p).slice(1).toLowerCase()
    const res = await dialog.showSaveDialog(mainWindow!, {
      title: 'Save a copy',
      defaultPath: join(app.getPath('pictures'), String(defaultName || basename(p))),
      filters: ext ? [{ name: ext.toUpperCase(), extensions: [ext] }] : []
    })
    if (res.canceled || !res.filePath) return null
    copyFileSync(p, res.filePath)
    return res.filePath
  })
  // a PNG from the data folder (the Images page stores every picture as PNG) onto the clipboard
  ipcMain.handle('clipboard:copyImage', async (_e, p: string) => {
    if (!insideDataDir(p) || extname(p).toLowerCase() !== '.png') return false
    try {
      await clipboard.write([new ClipboardItem({ 'image/png': new Blob([readFileSync(p)], { type: 'image/png' }) })])
      return true
    } catch {
      return false
    }
  })
  ipcMain.handle('system:installFfmpeg', async () => {
    // User-initiated from the first-run wizard: winget per-user install of the shared FFmpeg build.
    return await new Promise<{ ok: boolean; output: string }>((resolveP) => {
      const child = spawn('winget', ['install', '--id', 'Gyan.FFmpeg.Shared', '-e', '--accept-source-agreements', '--accept-package-agreements', '--silent'], { windowsHide: true })
      let output = ''
      child.stdout.on('data', (d: Buffer) => (output += d.toString()))
      child.stderr.on('data', (d: Buffer) => (output += d.toString()))
      child.on('error', (err) => resolveP({ ok: false, output: err.message }))
      child.on('exit', (code) => resolveP({ ok: code === 0, output: output.slice(-2000) }))
    })
  })
  const secretStatus = (): { anthropic: boolean; unsloth: boolean } => ({ anthropic: hasSecret('anthropic'), unsloth: hasSecret('unsloth') })
  // Encrypt and store, then hand the plain key to the running backend (it keeps it in memory only).
  const storeSecret = async (name: 'anthropic' | 'unsloth', key: string | null): Promise<{ anthropic: boolean; unsloth: boolean }> => {
    setSecret(name, key)
    const info = backend.info
    if (info) {
      await fetch(`${info.url}/api/v1/secrets/${name}`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${info.token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ key })
      })
    }
    return secretStatus()
  }
  ipcMain.handle('secrets:status', secretStatus)
  ipcMain.handle('secrets:setAnthropic', (_e, key: string | null) => storeSecret('anthropic', key))
  ipcMain.handle('secrets:setUnsloth', (_e, key: string | null) => storeSecret('unsloth', key))
}

app.whenReady().then(() => {
  // Microphone only, for the in-app recorder.
  session.defaultSession.setPermissionRequestHandler((_wc, permission, callback) => {
    callback(permission === 'media')
  })
  session.defaultSession.setPermissionCheckHandler((_wc, permission) => permission === 'media')
  registerIpc()
  startBackend()
  createWindow()
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow()
  })
})

app.on('before-quit', (e) => {
  if (quitting) return
  quitting = true
  e.preventDefault()
  void backend.stop().finally(() => app.exit(0))
})

app.on('window-all-closed', () => {
  app.quit()
})
