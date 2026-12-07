// Offline, isolated standard CLI installation. Never boots stock templates.
import { execFileSync } from 'node:child_process'
import { readFile, writeFile, access } from 'node:fs/promises'
import { resolve, join } from 'node:path'
const root=resolve(import.meta.dirname,'..')
const upstream=resolve(process.env.DSH_SOURCE ?? join(root,'../../../../../.deps/deepseek-harness'))
const home=process.env.DSH_HOME
if(!home)throw Error('explicit isolated DSH_HOME required')
const target=join(resolve(home),'profiles','personaweaver-p0')
try {await access(target);throw Error('refusing to replace existing profile')}catch(e){if(e.code!=='ENOENT')throw e}
execFileSync(process.execPath,[join(root,'scripts/setup.mjs')],{stdio:'pipe'})
const cli=join(upstream,'apps/cli/lib/bin.js')
const run=args=>execFileSync(process.execPath,[cli,...args],{cwd:root,env:process.env,stdio:'pipe',timeout:30000})
// Launcher creates the profile; --dump-config cannot activate stock plugins.
run(['--profile','personaweaver-p0','--from-default-profile','sdk-minimal','--dump-config'])
run(['plugin','--profile','personaweaver-p0','add','--offline',`link:${root}`])
const path=join(target,'package.json'), manifest=JSON.parse(await readFile(path,'utf8'))
if(!manifest.dsh.profile.bundles.includes('@personaweaver/p0'))throw Error('CLI did not discover external bundle')
// Replace the template stack with our complete allowlist, before the first boot.
manifest.dsh.profile.bundles=['@personaweaver/p0']
await writeFile(path,JSON.stringify(manifest,null,2)+'\n')
console.log(JSON.stringify({profile:target,bundles:manifest.dsh.profile.bundles}))
