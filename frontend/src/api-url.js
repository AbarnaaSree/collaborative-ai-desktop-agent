export function resolveApiBase(configuredOrigin) {
  const value = configuredOrigin?.trim()
  if (!value) return '/api/v1'

  let parsed
  try {
    if (value.includes('?') || value.includes('#')) {
      throw new Error('query or fragment delimiter')
    }
    parsed = new URL(value)
  } catch {
    throw new Error('VITE_API_ORIGIN must be an absolute HTTP(S) backend origin')
  }

  if (
    !['http:', 'https:'].includes(parsed.protocol)
    || parsed.hostname.includes('*')
    || parsed.username
    || parsed.password
    || parsed.search
    || parsed.hash
  ) {
    throw new Error('VITE_API_ORIGIN must be an absolute HTTP(S) backend origin')
  }

  const path = parsed.pathname.replace(/\/+$/, '')
  if (path && path !== '/api/v1') {
    throw new Error('VITE_API_ORIGIN must not include an API path')
  }

  return `${parsed.origin}/api/v1`
}
