// 外部锁定 checkout 只读使用；链接只建立在产品的忽略目录中。
import { readdir, readFile, mkdir, symlink, realpath } from 'node:fs/promises'
import { resolve, dirname, join } from 'node:path'
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
const root = resolve(import.meta.dirname, '..')
if (!process.env.DSH_SOURCE) throw Error('DSH_SOURCE must name the pinned, built dsh checkout')
const upstream = resolve(process.env.DSH_SOURCE)
const commit = execFileSync('git', ['-C', upstream, 'rev-parse', 'HEAD'], {encoding:'utf8'}).trim()
if (commit !== '841f76d3c51966375ebed9b25512ebce4ac02079') throw Error('dsh commit mismatch')
const lock=JSON.parse(await readFile(join(root,'runtime-lock.json'),'utf8'))
if(process.versions.node!==lock.node)throw Error('Node version mismatch')
for(const [file,expected] of Object.entries(lock.sha256)) {
 const actual=createHash('sha256').update(await readFile(join(upstream,file))).digest('hex')
 if(actual!==expected)throw Error(`dsh artifact mismatch: ${file}`)
}
const product=JSON.parse(await readFile(join(root,'product-lock.json'),'utf8'))
for(const [file,expected] of Object.entries(product.sha256)) {
 const actual=createHash('sha256').update(await readFile(join(root,file))).digest('hex')
 if(actual!==expected)throw Error(`product artifact mismatch: ${file}`)
}
async function link(name, path) {
  const target = join(root, 'node_modules', name)
  await mkdir(dirname(target), {recursive:true})
  try { await symlink(path, target) } catch(e) { if(e.code !== 'EEXIST') throw e; if(await realpath(target)!==await realpath(path))throw Error(`stale dependency link: ${name}`) }
}
async function walk(path) {
  for (const d of await readdir(path, {withFileTypes:true})) {
    if (!d.isDirectory() || ['node_modules','.git','lib','dist'].includes(d.name)) continue
    const p=join(path,d.name)
    try { const pkg=JSON.parse(await readFile(join(p,'package.json'),'utf8')); if(pkg.name) await link(pkg.name,p) } catch(e) { if(e.code !== 'ENOENT') throw e }
    await walk(p)
  }
}
await walk(join(upstream,'packages'))
await walk(join(upstream,'external')) .catch(e => {if(e.code !== 'ENOENT') throw e})
// vendored Cordis 实际位置由已安装依赖解析，不安装浮动 registry 版本。
for (const name of ['@deepseek-ai/cordis','@deepseek-ai/schemastery']) {
 const p=join(upstream,'vendor',name.split('/')[1])
 await link(name,p)
}
await link('@types/node',join(upstream,'node_modules/@types/node'))
await link('tsx',join(upstream,'node_modules/tsx'))
console.log('Pinned runtime links ready')
