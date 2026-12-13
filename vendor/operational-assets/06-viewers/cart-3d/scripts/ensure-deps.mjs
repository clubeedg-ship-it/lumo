// Guarantees node_modules is present and in sync with package.json before dev/build.
// Reinstalls when node_modules is missing or package.json changed since the last install.
import { existsSync, statSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const root = dirname(dirname(fileURLToPath(import.meta.url)))
const modules = join(root, 'node_modules')
const manifest = join(root, 'package.json')
const stamp = join(modules, '.package-lock.json')

const missing = !existsSync(modules) || !existsSync(stamp)
const stale = !missing && statSync(manifest).mtimeMs > statSync(stamp).mtimeMs

if (missing || stale) {
  console.log(`[deps] ${missing ? 'installing' : 'package.json changed, syncing'}…`)
  execFileSync('npm', ['install', '--no-audit', '--no-fund'], { cwd: root, stdio: 'inherit' })
} else {
  console.log('[deps] up to date')
}
