import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { spawnSync } from 'node:child_process'
const root=resolve(import.meta.dirname,'..')
const upstream=resolve(process.env.DSH_SOURCE ?? join(root,'../../.deps/deepseek-harness'))

test('standard launcher installs external allowlisted bundle, runs mock turn and disposes',async t=>{
 const home=await mkdtemp(join(tmpdir(),'pw-launcher-'));t.after(()=>rm(home,{recursive:true,force:true}))
 const env={...process.env,DSH_HOME:home,DSH_SOURCE:upstream,PATH:`${resolve(process.execPath,'..')}:${process.env.PATH}`}
 const run=(args:string[])=>{
  const p=spawnSync(process.execPath,args,{cwd:root,env,encoding:'utf8',timeout:45000})
  assert.ifError(p.error);assert.equal(p.signal,null);assert.equal(p.status,0,p.stderr+'\n'+p.stdout);return p
 }
 run(['tests/support/p0/scripts/install-launcher.mjs'])
 const manifest=JSON.parse(await readFile(join(home,'profiles/personaweaver-p0/package.json'),'utf8'))
 assert.deepEqual(manifest.dsh.profile.bundles,['@personaweaver/p0'])
 const cli=join(upstream,'apps/cli/lib/bin.js')
 const dump=run([cli,'--profile','personaweaver-p0','--dump-config']).stdout
 assert.match(dump,/personaweaver-p0-launcher/)
 assert.doesNotMatch(dump,/dsh-base|sdk-app-startup|terminal-bash|compaction-basic|session-log-deepseek|image-offload/)
 const result=run(['--import',join(root,'node_modules/tsx/dist/loader.mjs'),cli,'--profile','personaweaver-p0'])
 assert.ok(result.stdout.trim(),result.stderr)
 const proof=JSON.parse(result.stdout.trim())
 assert.equal(proof.launcher,true);assert.equal(proof.turn,'completed');assert.equal(proof.requests,2)
 assert.deepEqual(proof.tools,['apply_memory','read_memory','request_memory_update','send_group_message'])
 assert.deepEqual(proof.deliveries,[{text:'launcher mock delivery'}])
 assert.equal(proof.internal_forwarded,false)
 assert.equal(result.stderr.trim(),'personaweaver-p0: disposed')
 t.diagnostic(JSON.stringify({bundles:manifest.dsh.profile.bundles,...proof,exit_status:result.status,disposed:true}))
 // Installer never silently replaces an existing profile.
 const retry=spawnSync(process.execPath,['tests/support/p0/scripts/install-launcher.mjs'],{cwd:root,env,encoding:'utf8',timeout:45000})
 assert.notEqual(retry.status,0);assert.match(retry.stderr,/refusing to replace existing profile/)
})
