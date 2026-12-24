import { viewingAs } from './viewAs'

const API_URL = import.meta.env.VITE_API_URL

if (!API_URL) {
  throw new Error('VITE_API_URL is not set — check .env at the repo root.')
}

/** An absolute API URL, for the rare link the browser follows itself (an SSO start). */
export function apiUrl(path: string) {
  return `${API_URL}${path}`
}

/**
 * DRF's validation error body: field name → messages, plus
 * `non_field_errors` for errors that belong to the record as a whole.
 */
export type ValidationErrors = Record<string, string[]>

export class ApiError extends Error {
  status: number
  /** Present on a 400: the per-field validation errors. */
  validation?: ValidationErrors

  constructor(status: number, message: string, validation?: ValidationErrors) {
    super(message)
    this.status = status
    this.validation = validation
  }
}

/**
 * The CSRF token for writes. It arrives in JSON from the auth endpoints
 * (both cookies are httpOnly, so it can't be read from document.cookie) and
 * lives only in memory: a reload re-fetches it with the session check.
 */
let csrfToken: string | null = null

export function setCsrfToken(token: string | null) {
  csrfToken = token
}

/**
 * Called whenever any request comes back 401 — the session has ended or
 * was never there. The auth layer listens and decides what that means
 * (a login redirect on first load, a re-sign-in prompt mid-session), so
 * no screen has to handle it itself.
 */
type UnauthorizedListener = () => void
const unauthorizedListeners = new Set<UnauthorizedListener>()

export function onUnauthorized(listener: UnauthorizedListener) {
  unauthorizedListeners.add(listener)
  return () => {
    unauthorizedListeners.delete(listener)
  }
}

const NO_CONNECTION = 'Can’t reach the server. Check your connection and try again.'
const SESSION_ENDED = 'Your session has ended. Sign in again, then try once more.'

interface RequestOptions extends RequestInit {
  /** Don't announce a 401: the caller is checking whether a session exists. */
  probe?: boolean
}

async function send(path: string, { probe, ...init }: RequestOptions = {}): Promise<Response> {
  const method = (init.method ?? 'GET').toUpperCase()
  const headers = new Headers(init.headers)
  if (method !== 'GET' && csrfToken) headers.set('X-CSRFToken', csrfToken)
  // Viewing as a role: ask to be answered as that role (reads only; the server refuses the rest).
  const role = viewingAs()
  if (role && !path.startsWith('/auth/') && !path.startsWith('/view-as/')) headers.set('X-View-As-Role', role)

  let response: Response
  try {
    response = await fetch(`${API_URL}${path}`, {
      ...init,
      headers,
      // The session cookie belongs to the API's origin; send it cross-origin.
      credentials: 'include',
    })
  } catch {
    // The browser gave no response at all: offline, or the server is down.
    throw new ApiError(0, NO_CONNECTION)
  }

  if (!response.ok) {
    const body = await response.json().catch(() => null)
    if (response.status === 401) {
      if (!probe) unauthorizedListeners.forEach((listener) => listener())
      throw new ApiError(401, SESSION_ENDED)
    }
    const validation =
      response.status === 400 && body && typeof body === 'object' && !('detail' in body)
        ? (body as ValidationErrors)
        : undefined
    throw new ApiError(response.status, body?.detail ?? response.statusText, validation)
  }

  return response
}

async function request<T>(path: string, options?: RequestOptions): Promise<T> {
  const response = await send(path, options)
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

/**
 * Save a file the API sends (a list's CSV) under the name the server gives it. Through the same request as
 * everything else, so a refusal is a sentence in the app, and viewing as a role exports what that role sees.
 */
export async function apiDownload(path: string, fallbackName: string): Promise<void> {
  const response = await send(path)
  const named = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') ?? '')
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = named?.[1] ?? fallbackName
  link.click()
  URL.revokeObjectURL(url)
}

export function apiGet<T>(path: string, options?: { probe?: boolean }): Promise<T> {
  return request<T>(path, options)
}

export function apiSend<T>(method: 'POST' | 'PATCH' | 'PUT' | 'DELETE', path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}
