#!/usr/bin/env node
/**
 * Starts an isolated Solune server for the E2E suite.
 *
 * It serves the already-built frontends (frontend/web/dist + frontend/admin/dist) with a fresh,
 * disposable data directory so every run starts from a deterministic state. Tests seed the data
 * through the public HTTP API (see scripts/seed.mjs).
 */
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const repoRoot = path.resolve(here, '../..')
const port = process.env.E2E_PORT || '8123'
const dataDir = process.env.E2E_DATA_DIR || path.join(repoRoot, 'e2e', '.data')
const webDist = path.join(repoRoot, 'frontend', 'web', 'dist')
const adminDist = path.join(repoRoot, 'frontend', 'admin', 'dist')

if (!fs.existsSync(path.join(webDist, 'index.html')) || !fs.existsSync(path.join(adminDist, 'index.html'))) {
  console.error('[e2e] frontend dist folders are missing — run `pnpm --dir frontend build` first')
  process.exit(1)
}

const binary = process.env.SOLUNE_BIN || path.join(repoRoot, '.venv', 'bin', 'solune')
if (!fs.existsSync(binary)) {
  console.error(`[e2e] solune executable not found at ${binary} — run \`uv sync --all-packages\` first`)
  process.exit(1)
}

if (!process.env.E2E_KEEP_DATA) {
  fs.rmSync(dataDir, { recursive: true, force: true })
}
fs.mkdirSync(dataDir, { recursive: true })

const args = [
  'serve',
  '--host',
  '127.0.0.1',
  '--port',
  String(port),
  '--data-dir',
  dataDir,
  '--web-dist',
  webDist,
  '--admin-dist',
  adminDist,
]
console.log(`[e2e] starting solune on http://127.0.0.1:${port} (data: ${dataDir})`)
const cleanEnv = Object.fromEntries(Object.entries(process.env).filter(([key]) => !key.startsWith('SOLUNE_')))
// Callers pass explicit server overrides as E2E_SOLUNE_* so inherited SOLUNE_* vars can be ignored
// without dropping intentional per-server settings such as SOLUNE_BASE_PATH.
for (const [key, value] of Object.entries(process.env)) {
  if (key.startsWith('E2E_SOLUNE_') && value !== undefined) {
    cleanEnv[`SOLUNE_${key.slice('E2E_SOLUNE_'.length)}`] = value
  }
}
const child = spawn(binary, args, {
  cwd: repoRoot,
  stdio: 'inherit',
  env: { ...cleanEnv, SOLUNE_LOG_LEVEL: 'warning' },
})

let stopping = false
function shutdown(signal) {
  if (stopping) return
  stopping = true
  child.kill('SIGTERM')
  const timer = setTimeout(() => {
    child.kill('SIGKILL')
    process.exit(0)
  }, 8000)
  timer.unref()
}

process.on('SIGINT', () => shutdown('SIGINT'))
process.on('SIGTERM', () => shutdown('SIGTERM'))
child.on('exit', (code, signal) => {
  if (!stopping) {
    console.error(`[e2e] solune exited unexpectedly (code=${code}, signal=${signal})`)
    process.exit(code ?? 1)
  }
  process.exit(0)
})
