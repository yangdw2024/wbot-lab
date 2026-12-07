#!/usr/bin/env node
import { existsSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

const ROOT = resolve(import.meta.dirname, '..')
const pkg = JSON.parse(readFileSync(join(ROOT, 'package.json'), 'utf8'))
const version = pkg.version
const errors = []

function check(cond, msg) {
  if (!cond) errors.push(msg)
}

check(/^\d+\.\d+\.\d+$/.test(version), `package.json version must be X.Y.Z, got ${version}`)

const tagIdx = process.argv.indexOf('--tag')
if (tagIdx !== -1 && process.argv[tagIdx + 1]) {
  const tag = process.argv[tagIdx + 1].replace(/^refs\/tags\//, '')
  check(tag === `v${version}`, `Tag ${tag} does not match package.json version v${version}`)
}

const corePy = readFileSync(join(ROOT, 'core.py'), 'utf8')
const coreMatch = corePy.match(/^APP_VERSION\s*=\s*['"]([^'"]+)['"]/m)
check(coreMatch && coreMatch[1] === version, `core.py APP_VERSION (${coreMatch?.[1]}) != ${version}`)

const launcherPy = readFileSync(join(ROOT, 'desktop_launcher.py'), 'utf8')
const launcherMatch = launcherPy.match(/^APP_VERSION\s*=\s*['"]([^'"]+)['"]/m)
check(launcherMatch && launcherMatch[1] === version, `desktop_launcher.py APP_VERSION (${launcherMatch?.[1]}) != ${version}`)

const changelog = readFileSync(join(ROOT, 'CHANGELOG.md'), 'utf8')
check(changelog.includes(`## ${version}`), `CHANGELOG.md missing heading "## ${version}"`)

check(Array.isArray(pkg.files) && pkg.files.includes('requirements-wechat.txt'), 'package.json files must include requirements-wechat.txt')
check(existsSync(join(ROOT, 'requirements-wechat.txt')), 'requirements-wechat.txt file missing')

const bannedPatterns = [
  { re: /vendor\/wechat_db_source/, label: 'deleted vendor/wechat_db_source reference' },
  { re: /list_wechat_chats\(/, label: 'removed list_wechat_chats() guidance' },
  { re: /sync_target_chat\(/, label: 'removed sync_target_chat() guidance' },
  { re: /-Mode\s+(?:discover|sync)\b/, label: 'removed -Mode discover/sync guidance' },
]

for (const rel of [
  'README.md',
  'README_en.md',
  'DISCLOSURE',
  'skill/wbot-chat-intel/SKILL.md',
  'skill/wbot-chat-intel/scripts/one_click_wbot.ps1',
]) {
  const text = readFileSync(join(ROOT, rel), 'utf8')
  for (const { re, label } of bannedPatterns) {
    check(!re.test(text), `${rel} contains ${label}`)
  }
}

if (errors.length) {
  console.error('Release sync verification FAILED:\n' + errors.map((e) => `  - ${e}`).join('\n'))
  process.exit(1)
}
console.log(`PASS release sync verified for ${pkg.name}@${version}`)
