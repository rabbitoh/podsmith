/**
 * Starts and stops the Python backend (MASTER_PROMPT §6.2).
 * Dev: `uv run --project <repo>/backend podsmith-backend`. Prod: bundled uv.exe + resources.
 */
import { spawn, spawnSync, type ChildProcess } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { existsSync, mkdirSync, createWriteStream, renameSync, rmSync, statSync } from 'node:fs'
import { delimiter, dirname, join } from 'node:path'
import { app } from 'electron'

export interface BackendInfo {
  url: string
  token: string
  port: number
  dataDir: string
}

export interface StartOptions {
  dataDir: string
  anthropicKey?: string | null
  unslothKey?: string | null
  onStatus?: (message: string) => void
}

const READY = 'PODSMITH_BACKEND_READY port='
const STDOUT_LOG_MAX_BYTES = 10_000_000

/** The stdout copy was appended to forever (backend.log itself rotates); keep one previous file, like it does. */
function rotateLog(path: string): void {
  try {
    if (!existsSync(path) || statSync(path).size < STDOUT_LOG_MAX_BYTES) return
    rmSync(`${path}.1`, { force: true })
    renameSync(path, `${path}.1`)
  } catch {
    // a log we can't rotate (open in an editor, say) just keeps growing; never block startup on it
  }
}

export function resourcesRoot(): string {
  if (app.isPackaged) return process.resourcesPath
  // Dev / tests: walk up from the app path until we find backend/pyproject.toml.
  let dir = app.getAppPath()
  for (let i = 0; i < 8; i++) {
    if (existsSync(join(dir, 'backend', 'pyproject.toml'))) return dir
    const parent = dirname(dir)
    if (parent === dir) break
    dir = parent
  }
  return join(app.getAppPath(), '..', '..')
}

/** Merge any Path/PATH variants into a single PATH key (Windows env keys are case-insensitive). */
export function normalizeEnv(env: NodeJS.ProcessEnv): NodeJS.ProcessEnv {
  const out: NodeJS.ProcessEnv = {}
  const paths: string[] = []
  for (const [k, v] of Object.entries(env)) {
    if (k.toUpperCase() === 'PATH') {
      if (v) paths.push(v)
    } else out[k] = v
  }
  out.PATH = [...new Set(paths.join(delimiter).split(delimiter).filter(Boolean))].join(delimiter)
  return out
}

let cachedUv: string | null = null

export function uvExe(): string {
  if (cachedUv) return cachedUv
  const exe = process.platform === 'win32' ? 'uv.exe' : 'uv'
  const candidates: string[] = []
  if (app.isPackaged) candidates.push(join(process.resourcesPath, 'uv', exe))
  if (process.env.PODSMITH_UV) candidates.push(process.env.PODSMITH_UV)
  const pathVar = normalizeEnv(process.env).PATH ?? ''
  for (const dir of pathVar.split(delimiter)) if (dir) candidates.push(join(dir, exe))
  const home = process.env.USERPROFILE ?? process.env.HOME ?? ''
  candidates.push(join(home, '.local', 'bin', exe), join(home, '.cargo', 'bin', exe))
  if (process.env.LOCALAPPDATA) candidates.push(join(process.env.LOCALAPPDATA, 'Microsoft', 'WinGet', 'Links', exe))
  cachedUv = candidates.find((c) => existsSync(c)) ?? 'uv'
  return cachedUv
}

/** Run `uv sync` without blocking the main process; uv's progress lines go to `onLine`. */
export function runSync(uv: string, args: string[], env: NodeJS.ProcessEnv, onLine: (line: string) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const child = spawn(uv, args, { env, windowsHide: true })
    const tail: string[] = []
    const feed = (chunk: Buffer): void => {
      for (const raw of chunk.toString('utf-8').split(/\r?\n|\r/)) {
        const line = raw.trim()
        if (!line) continue
        tail.push(line)
        if (tail.length > 30) tail.shift()
        onLine(line.slice(0, 120))
      }
    }
    child.stdout?.on('data', feed)
    child.stderr?.on('data', feed) // uv reports progress on stderr
    child.on('error', (err) => reject(new Error(`Could not run uv: ${err.message}`)))
    child.on('exit', (code) =>
      code === 0 ? resolve() : reject(new Error(`Python environment setup failed (uv exit ${code}):\n${tail.join('\n')}`))
    )
  })
}

export class BackendProcess {
  private child: ChildProcess | null = null
  info: BackendInfo | null = null
  lastLog: string[] = []

  private env(opts: StartOptions, token: string): NodeJS.ProcessEnv {
    const root = resourcesRoot()
    const env: NodeJS.ProcessEnv = {
      ...normalizeEnv(process.env),
      PODSMITH_DATA_DIR: opts.dataDir,
      PODSMITH_TOKEN: token,
      PODSMITH_PORT: '0',
      PODSMITH_RESOURCES: root,
      PODSMITH_UV: uvExe(),
      PYTHONUNBUFFERED: '1',
      PYTHONIOENCODING: 'utf-8'
    }
    delete env.VIRTUAL_ENV
    if (opts.anthropicKey) env.ANTHROPIC_API_KEY = opts.anthropicKey
    if (opts.unslothKey) env.UNSLOTH_API_KEY = opts.unslothKey
    if (app.isPackaged) {
      env.PODSMITH_ENVS_IN_DATA_DIR = '1'
      env.UV_PROJECT_ENVIRONMENT = join(opts.dataDir, 'envs', 'backend')
      env.UV_CACHE_DIR = join(opts.dataDir, 'cache', 'uv')
      env.UV_PYTHON_INSTALL_DIR = join(opts.dataDir, 'python')
    }
    return env
  }

  async start(opts: StartOptions): Promise<BackendInfo> {
    mkdirSync(join(opts.dataDir, 'logs'), { recursive: true })
    const token = randomBytes(32).toString('hex')
    const root = resourcesRoot()
    const backendDir = join(root, 'backend')
    const env = this.env(opts, token)
    const uv = uvExe()

    if (app.isPackaged) {
      // async: a first-launch sync downloads Python and wheels for minutes and must not freeze the window
      opts.onStatus?.('Preparing Python environment (first launch can take a few minutes)…')
      await runSync(uv, ['sync', '--project', backendDir, '--python', '3.12', '--frozen', '--no-dev'], env, (line) =>
        opts.onStatus?.(`Preparing Python environment… ${line}`)
      )
    }

    opts.onStatus?.('Starting Podsmith engine…')
    const logPath = join(opts.dataDir, 'logs', 'backend-stdout.log')
    rotateLog(logPath)
    const log = createWriteStream(logPath, { flags: 'a' })
    const args = ['run', '--project', backendDir, ...(app.isPackaged ? ['--no-sync'] : []), 'podsmith-backend']
    const child = spawn(uv, args, { env, cwd: backendDir, windowsHide: true })
    this.child = child

    return await new Promise<BackendInfo>((resolve, reject) => {
      let buffer = ''
      const timer = setTimeout(() => reject(new Error(`Backend did not start within 90s.\n${this.lastLog.join('\n')}`)), 90_000)
      const onLine = (line: string): void => {
        this.lastLog.push(line)
        if (this.lastLog.length > 40) this.lastLog.shift()
        if (line.startsWith(READY)) {
          const port = Number(line.slice(READY.length).trim())
          clearTimeout(timer)
          this.info = { url: `http://127.0.0.1:${port}`, token, port, dataDir: opts.dataDir }
          resolve(this.info)
        }
      }
      child.stdout?.on('data', (chunk: Buffer) => {
        log.write(chunk)
        buffer += chunk.toString('utf-8')
        let idx: number
        while ((idx = buffer.indexOf('\n')) >= 0) {
          onLine(buffer.slice(0, idx).trim())
          buffer = buffer.slice(idx + 1)
        }
      })
      child.stderr?.on('data', (chunk: Buffer) => {
        log.write(chunk)
        for (const l of chunk.toString('utf-8').split('\n')) if (l.trim()) onLine(l.trim())
      })
      child.on('exit', (code) => {
        clearTimeout(timer)
        if (!this.info) reject(new Error(`Backend exited (code ${code}).\n${this.lastLog.join('\n')}`))
        this.child = null
      })
      child.on('error', (err) => {
        clearTimeout(timer)
        reject(new Error(`Could not launch uv: ${err.message}. Is uv installed and on PATH?`))
      })
    })
  }

  async stop(): Promise<void> {
    const child = this.child
    const info = this.info
    if (!child || child.exitCode !== null) return
    try {
      if (info) {
        await fetch(`${info.url}/api/v1/shutdown`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${info.token}` },
          signal: AbortSignal.timeout(2000)
        })
      }
    } catch {
      /* fall through to kill */
    }
    await new Promise<void>((resolve) => {
      const t = setTimeout(() => {
        killTree(child.pid)
        resolve()
      }, 5000)
      child.once('exit', () => {
        clearTimeout(t)
        resolve()
      })
    })
    killTree(child.pid) // uv run spawns a python child; make sure the tree is gone
    this.child = null
    this.info = null
  }
}

export function killTree(pid: number | undefined): void {
  if (!pid) return
  if (process.platform === 'win32') {
    spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true })
  } else {
    try {
      process.kill(pid, 'SIGKILL')
    } catch {
      /* already gone */
    }
  }
}
