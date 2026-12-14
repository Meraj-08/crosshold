import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'

for (const file of readdirSync('dist', { recursive: true, withFileTypes: true })) {
  if (!file.isFile()) continue
  const path = join(file.parentPath, file.name)
  const content = readFileSync(path, 'utf8').replaceAll('\\"', '"')
  if (/\bplaceholder\b["']?\s*:\s*(?:true\b|!0\b)/.test(content)) {
    throw new Error(`Placeholder data in ${path}`)
  }
}
