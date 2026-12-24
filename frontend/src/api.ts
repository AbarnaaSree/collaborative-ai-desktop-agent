import { resolveApiBase } from './api-url.js'

const API_BASE = resolveApiBase(import.meta.env.VITE_API_ORIGIN)
export const API_SESSION_EXPIRED_EVENT = 'collaborative-agent:session-expired'

async function apiError(response: Response, token: string): Promise<Error & { status: number }> {
  const body = await response.json().catch(() => null)
  const error = new Error(body?.detail || 'API request failed') as Error & { status: number }
  error.status = response.status

  if (response.status === 401 && token.trim().length > 0 && typeof window !== 'undefined') {
    window.dispatchEvent(new Event(API_SESSION_EXPIRED_EVENT))
  }

  return error
}

export interface LoginResponse {
  access_token: string
  token_type: string
}

export async function login(
  email: string,
  password: string,
): Promise<LoginResponse> {
  const response = await fetch(`${API_BASE}/auth/login`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ email, password }),
  })

  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(error?.detail || 'Login failed')
  }

  return response.json()
}

export async function apiRequest<T>(
  path: string,
  token: string,
): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: {
      Authorization: `Bearer ${token}`,
    },
  })

  if (!response.ok) {
    throw await apiError(response, token)
  }

  return response.json()
}
export async function apiPostRequest<T>(
  path: string,
  token: string,
  body: unknown,
): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(body),
  })

  if (!response.ok) {
    throw await apiError(response, token)
  }

  return response.json()
}

export async function apiPatchRequest<T>(
  path: string,
  token: string,
  body?: unknown,
): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    method: 'PATCH',
    headers: {
      Authorization: `Bearer ${token}`,
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })

  if (!response.ok) {
    throw await apiError(response, token)
  }

  return response.json()
}

export async function apiDeleteRequest<T>(
  path: string,
  token: string,
): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    method: 'DELETE',
    headers: { Authorization: `Bearer ${token}` },
  })

  if (!response.ok) {
    throw await apiError(response, token)
  }

  return response.json()
}
