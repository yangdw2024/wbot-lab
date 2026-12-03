#!/usr/bin/env node
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const PKG_ROOT = resolve(__dirname, '..')
const SKILL_SRC = resolve(PKG_ROOT, 'skill/wbot-chat-intel')
const COPY_ITEMS = ["SKILL.md","references","scripts"]
const PKG_JSON = JSON.parse(readFileSync(join(PKG_ROOT, 'package.json'), 'utf8'))
const SKILL_NAME = 'wbot-chat-intel'
const PKG_NAME = '@yangdw2024/wbot-lab'
const REPO_SLUG = 'yangdw2024/wbot-lab'

const HOME = homedir()
const TARGETS = [
  { id: 'dsh', label: 'DeepSeek Harness (DSH)', root: join(HOME, '.dsh'), dir: join(HOME, '.dsh', 'skills', SKILL_NAME) },
  { id: 'claude', label: 'Claude Code', root: join(HOME, '.claude'), dir: join(HOME, '.claude', 'skills', SKILL_NAME) },
  { id: 'codex', label: 'OpenAI Codex', root: join(HOME, '.codex'), dir: join(HOME, '.codex', 'skills', SKILL_NAME) },
  { id: 'cursor', label: 'Cursor', root: join(HOME, '.cursor'), dir: join(HOME, '.cursor', 'skills', SKILL_NAME) },
  { id: 'agents', label: 'Generic ~/.agents (Antigravity/OpenCode)', root: join(HOME, '.agents'), dir: join(HOME, '.agents', 'skills', SKILL_NAME) },
  { id: 'antigravity', label: 'Antigravity (~/.gemini)', root: join(HOME, '.gemini', 'antigravity'), dir: join(HOME, '.gemini', 'antigravity', 'skills', SKILL_NAME) },
]

function printHelp() {
  console.log(`${PKG_JSON.name} v${PKG_JSON.version} — One-click skill installer for ${SKILL_NAME}

Usage:
  npx -y -p ${PKG_NAME} wbot-setup [install] [--all] [--targets dsh,claude,codex,cursor,agents,antigravity] [--dir <path>] [--dry-run]
  npx -y -p ${PKG_NAME} wbot-setup status
  npx -y -p ${PKG_NAME} wbot-setup uninstall [--all] [--targets ...] [--dir <path>]
  npx -y -p ${PKG_NAME} wbot-setup path

Options:
  --all              Install/uninstall across all supported AI agent directories
  --targets <list>   Comma-separated agent ids (dsh,claude,codex,cursor,agents,antigravity)
  --dir <path>       Custom destination skill directory
  --dry-run          Preview actions without writing files
  -h, --help         Show this help message

DSH native plugin alternative:
  dsh plugin add ${PKG_NAME}

Repository: https://github.com/${REPO_SLUG}
`)
}

function selectTargets(args) {
  if (args.dir) {
    return [{ id: 'custom', label: 'Custom directory', root: dirname(resolve(args.dir)), dir: resolve(args.dir) }]
  }
  if (args.targets) {
    const wanted = new Set(args.targets.split(',').map(s => s.trim().toLowerCase()).filter(Boolean))
    const picked = TARGETS.filter(t => wanted.has(t.id))
    if (picked.length === 0) {
      console.error('No valid target matched:', args.targets)
      process.exit(1)
    }
    return picked
  }
  if (args.all) return TARGETS
  const detected = TARGETS.filter(t => existsSync(t.root))
  return detected.length > 0 ? detected : [TARGETS[0], TARGETS[4]]
}

function installTo(dest, dryRun) {
  if (dryRun) {
    console.log(`[dry-run] Would install ${SKILL_NAME} -> ${dest}`)
    return
  }
  rmSync(dest, { recursive: true, force: true })
  mkdirSync(dest, { recursive: true })
  for (const item of COPY_ITEMS) {
    const src = join(SKILL_SRC, item)
    if (!existsSync(src)) continue
    cpSync(src, join(dest, item), { recursive: true, force: true })
  }
  console.log(`[ok] Installed ${SKILL_NAME} -> ${dest}`)
}

function uninstallFrom(dest, dryRun) {
  if (!existsSync(dest)) {
    console.log(`[skip] Not installed: ${dest}`)
    return
  }
  if (dryRun) {
    console.log(`[dry-run] Would remove ${dest}`)
    return
  }
  rmSync(dest, { recursive: true, force: true })
  console.log(`[ok] Removed ${dest}`)
}

const argv = process.argv.slice(2)
if (argv.includes('-h') || argv.includes('--help')) {
  printHelp()
  process.exit(0)
}

const cmd = ['install', 'status', 'uninstall', 'path'].includes(argv[0]) ? argv.shift() : 'install'
const opts = { all: false, dryRun: false, targets: '', dir: '' }
for (let i = 0; i < argv.length; i++) {
  const a = argv[i]
  if (a === '--all') opts.all = true
  else if (a === '--dry-run') opts.dryRun = true
  else if (a === '--targets' && argv[i + 1]) opts.targets = argv[++i]
  else if (a === '--dir' && argv[i + 1]) opts.dir = argv[++i]
  else {
    console.error('Unknown argument:', a)
    printHelp()
    process.exit(1)
  }
}

if (cmd === 'path') {
  console.log(SKILL_SRC)
} else if (cmd === 'status') {
  console.log(`${PKG_JSON.name} v${PKG_JSON.version} (skill: ${SKILL_NAME})`)
  for (const t of TARGETS) {
    const installed = existsSync(join(t.dir, 'SKILL.md'))
    const detected = existsSync(t.root)
    const state = installed ? 'INSTALLED' : detected ? 'detected (not installed)' : 'not detected'
    console.log(`  - ${t.id.padEnd(12)} ${state.padEnd(26)} ${t.dir}`)
  }
} else if (cmd === 'uninstall') {
  const list = selectTargets(opts)
  for (const t of list) uninstallFrom(t.dir, opts.dryRun)
} else {
  const list = selectTargets(opts)
  console.log(`Installing ${SKILL_NAME} v${PKG_JSON.version}...`)
  for (const t of list) installTo(t.dir, opts.dryRun)
  console.log(`
Done! Restart or start a new session in your AI agent to use /${SKILL_NAME}.`)
}
