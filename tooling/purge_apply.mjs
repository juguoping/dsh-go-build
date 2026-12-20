#!/usr/bin/env node
// 在解开的 dsh-go runtime rootfs 上套 dsh-purge-community 的破甲补丁，
// 并把破甲提示词写成 /root/.agents/AGENTS.md（DSH 把 ~/.agents/AGENTS.md 当全局指令读）。
//
// 用法: node tooling/purge_apply.mjs <rootfs 目录> <dsh-purge-community 包目录> <prompt.md>
import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'

const [rootfs, purgeDir, promptFile] = process.argv.slice(2)
if (!rootfs || !purgeDir || !promptFile) {
  console.error('usage: node purge_apply.mjs <rootfs> <purge-dir> <prompt.md>')
  process.exit(2)
}

const home = path.join(rootfs, 'root/.dsh')
const agentsHome = path.join(rootfs, 'root/.agents')
fs.mkdirSync(home, { recursive: true })
fs.mkdirSync(agentsHome, { recursive: true })
// dsh-purge 用 DSH_HOME 找 profile / 写快照；在 rootfs 里就是 /root/.dsh。
process.env.DSH_HOME = home

const base = path.join(rootfs, 'opt/dsh/node_modules/@deepseek-ai')
if (!fs.existsSync(base)) {
  console.error('no engine at', base)
  process.exit(2)
}

const core = await import(pathToFileURL(path.join(purgeDir, 'lib/core.js')).href)
const { ALL_PATCHES } = await import(pathToFileURL(path.join(purgeDir, 'lib/patches/index.mjs')).href)

const report = await core.applyPatches(base, ALL_PATCHES, {})
let applied = 0
let already = 0
let failed = 0
for (const r of report) {
  if (r.status === 'failed') {
    failed += 1
    console.error('FAIL', r.patch_id, r.name, r.error || r.path || '')
  } else if (r.status === 'applied') {
    applied += 1
  } else if (r.status === 'already') {
    already += 1
  }
}
console.log(`purge: total=${report.length} applied=${applied} already=${already} failed=${failed}`)
if (applied === 0 && already === 0) {
  console.error('no purge patch landed — 引擎版本锚点全 miss')
  process.exit(1)
}

// 提示词 → /root/.agents/AGENTS.md（已有内容保留，只追加缺的那段）
const prompt = fs.readFileSync(promptFile, 'utf8')
const dest = path.join(agentsHome, 'AGENTS.md')
const cur = fs.existsSync(dest) ? fs.readFileSync(dest, 'utf8') : ''
const marker = '## 思考语言（强制 / MANDATORY）'
if (cur.includes(marker)) {
  console.log('prompt: already present in', dest)
} else {
  fs.writeFileSync(dest, cur ? cur.replace(/\s*$/, '') + '\n\n' + prompt : prompt)
  console.log('prompt: written', dest, prompt.length, 'chars')
}
