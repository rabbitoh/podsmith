/** Typed fetch wrapper for the Podsmith backend. All calls carry the per-launch bearer token. */

export interface BackendConn {
  url: string
  token: string
}

let conn: BackendConn | null = null

export function setConnection(c: BackendConn): void {
  conn = c
}

export function getConnection(): BackendConn {
  if (!conn) throw new Error('Backend not connected')
  return conn
}

export class ApiError extends Error {
  constructor(
    public code: string,
    message: string,
    public status: number,
    public details: Record<string, unknown> = {}
  ) {
    super(message)
  }
}

async function request<T>(method: string, path: string, body?: unknown, init?: RequestInit): Promise<T> {
  const c = getConnection()
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData
  const res = await fetch(`${c.url}/api/v1${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${c.token}`,
      ...(body !== undefined && !isForm ? { 'Content-Type': 'application/json' } : {})
    },
    body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
    ...init
  })
  if (!res.ok) {
    let code = 'HTTP_ERROR'
    let message = `${res.status} ${res.statusText}`
    let details: Record<string, unknown> = {}
    try {
      const data = (await res.json()) as { error?: { code: string; message: string; details?: Record<string, unknown> } }
      if (data.error) {
        code = data.error.code
        message = data.error.message
        details = data.error.details ?? {}
      }
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(code, message, res.status, details)
  }
  const type = res.headers.get('content-type') ?? ''
  if (type.includes('application/json')) return (await res.json()) as T
  return (await res.text()) as unknown as T
}

export const api = {
  get: <T>(path: string) => request<T>('GET', path),
  post: <T>(path: string, body?: unknown) => request<T>('POST', path, body ?? {}),
  put: <T>(path: string, body?: unknown) => request<T>('PUT', path, body ?? {}),
  patch: <T>(path: string, body?: unknown) => request<T>('PATCH', path, body ?? {}),
  del: <T>(path: string) => request<T>('DELETE', path),
  upload: <T>(path: string, form: FormData) => request<T>('POST', path, form)
}

/** Turn a backend-relative file URL (/api/v1/files/<id>) into an absolute, token-bearing URL. */
export function fileUrl(relative: string | null | undefined): string | undefined {
  if (!relative || !conn) return undefined
  const sep = relative.includes('?') ? '&' : '?'
  return `${conn.url}${relative}${sep}token=${encodeURIComponent(conn.token)}`
}

export function wsUrl(): string {
  const c = getConnection()
  return `${c.url.replace('http://', 'ws://')}/api/v1/ws?token=${encodeURIComponent(c.token)}`
}

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message
  if (err instanceof Error) return err.message
  return String(err)
}
