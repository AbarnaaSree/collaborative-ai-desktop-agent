const API_BASE = '/api/v1'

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
    const error = await response.json().catch(() => null)
    throw new Error(error?.detail || 'API request failed')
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
    const error = await response.json().catch(() => null)
    const requestError = new Error(error?.detail || 'API request failed')
    Object.assign(requestError, { status: response.status })
    throw requestError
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
    const error = await response.json().catch(() => null)
    const requestError = new Error(error?.detail || 'API request failed')
    Object.assign(requestError, { status: response.status })
    throw requestError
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
    const error = await response.json().catch(() => null)
    const requestError = new Error(error?.detail || 'API request failed')
    Object.assign(requestError, { status: response.status })
    throw requestError
  }

  return response.json()
}
