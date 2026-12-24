import test from 'node:test'
import assert from 'node:assert/strict'
import { resolveApiBase } from '../src/api-url.js'

test('defaults to the local same-origin API path when unset', () => {
  assert.equal(resolveApiBase(undefined), '/api/v1')
  assert.equal(resolveApiBase('  '), '/api/v1')
})

test('uses a configured production backend origin', () => {
  assert.equal(
    resolveApiBase('https://collab-ai-api.onrender.com'),
    'https://collab-ai-api.onrender.com/api/v1',
  )
})

test('normalizes trailing slashes and an existing API path without duplication', () => {
  assert.equal(resolveApiBase('https://api.example.com/'), 'https://api.example.com/api/v1')
  assert.equal(resolveApiBase('https://api.example.com/api/v1/'), 'https://api.example.com/api/v1')
})

test('rejects invalid or path-bearing origins', () => {
  assert.throws(() => resolveApiBase('not a URL'), /absolute HTTP\(S\)/)
  assert.throws(() => resolveApiBase('https://api.example.com/custom'), /must not include an API path/)
  assert.throws(() => resolveApiBase('https://*.example.com'), /absolute HTTP\(S\)/)
  assert.throws(() => resolveApiBase('https://api.example.com?'), /absolute HTTP\(S\)/)
  assert.throws(() => resolveApiBase('https://api.example.com#'), /absolute HTTP\(S\)/)
  assert.throws(() => resolveApiBase('https://user:pass@api.example.com'), /absolute HTTP\(S\)/)
  assert.throws(() => resolveApiBase('https://api.example.com?mode=1'), /absolute HTTP\(S\)/)
  assert.throws(() => resolveApiBase('https://api.example.com#section'), /absolute HTTP\(S\)/)
})
