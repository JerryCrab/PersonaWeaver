/** 提示词所有权回归：检查装配及已捕获 wire，不以配置开关代替内容验收。 */
import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, rm, readFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { renderPrompt, renderContextSnapshot } from '@deepseek-ai/dsh-system-prompt'
import { profile, persona } from './support/p0/profiles/p0.ts'

test('product profile assembles only product persona and no runtime context', async t => {
  const root = await mkdtemp(join(tmpdir(), 'pw-prompt-'))
  const ctx = await profile(root, async () => ({ memories: [] }))
  t.after(async () => { await ctx.fiber.dispose(); await rm(root, { recursive: true, force: true }) })
  const assembly = await ctx.systemPrompt.assemble()
  assert.equal(renderPrompt(assembly), persona)
  assert.equal(renderContextSnapshot(assembly), '')
  assert.equal(assembly.sections.filter(s => s.text.trim()).length, 1)
})

test('captured Responses requests contain only the product system content', async () => {
  let count = 0
  for (const file of ['provider-dsh.json', 'provider-semantic.json']) {
    const evidence = JSON.parse(await readFile(new URL(`./fixtures/p0/${file}`, import.meta.url), 'utf8'))
    for (const request of evidence.requests) {
      assert.ok(request.instructions === undefined || request.instructions === '')
      assert.deepEqual(request.input.filter((m: any) => ['system', 'developer'].includes(m.role)),
        [{ role: 'developer', content: persona }])
      assert.doesNotMatch(JSON.stringify(request.input), /You are an AI agent powered by DeepSeek Harness\.|Current runtime context\. This snapshot supersedes/)
      count++
    }
  }
  assert.equal(count, 14)
})
