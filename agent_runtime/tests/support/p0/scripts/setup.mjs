// 测试专用：复用生产依赖核验，额外核验原型资产；生产不读取此目录。
import { execFileSync } from 'node:child_process'
import { readFile } from 'node:fs/promises'
import { createHash } from 'node:crypto'
import { resolve, join } from 'node:path'
const root=resolve(import.meta.dirname,'..')
execFileSync(process.execPath,[resolve(root,'../../../scripts/setup-production.mjs')],{stdio:'pipe'})
const lock=JSON.parse(await readFile(join(root,'p0-lock.json'),'utf8'))
for(const [file,expected] of Object.entries(lock)) {
 if(createHash('sha256').update(await readFile(join(root,file))).digest('hex')!==expected)throw Error(`P0 test artifact mismatch: ${file}`)
}
