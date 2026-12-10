import {
  chatPayload,
  chatSource,
  chatSequence,
} from "../plugins/context-payload.ts";
import {
  installObservation,
  type SessionHandles,
} from "./driver-observation.ts";
import { memoryText, memorySource } from "../plugins/context-payload.ts";
/** 生产 JSONL 管理端。独立 scope 并发，单 scope 串行；不导入 Mock 或测试。 */
import { createInterface } from "node:readline";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { SessionId, SessionLogOffset } from "@deepseek-ai/dsh-session";
import { buildForkSeed } from "@deepseek-ai/dsh-session/fork";
import { createUserMessage, createMessage } from "@deepseek-ai/dsh-llm";
import { MediaLifecycle } from "../plugins/media-lifecycle.ts";
import {
  stageBudget,
  settled,
  limits,
  reserved,
  tokenLimit,
  failures,
  estimatedBytes,
} from "../plugins/limits.ts";
import { history } from "../plugins/history.ts";
import { profile } from "../profiles/product.ts";
import {
  guard,
  envelope,
  httpDomain,
  assertToolContract,
  schemas,
  type DomainCall,
  type Binding,
} from "../plugins/product.ts";
import { tailEvents, installTail } from "../plugins/rotation-tail.ts";
import { budgetGuard } from "../plugins/budget.ts";
import { summarize } from "../plugins/summary.ts";
import { retire, reconcile } from "../plugins/retirement.ts";
const config = JSON.parse(await readFile(process.env.PW_CONFIG_PATH!, "utf8"));
const transportDomain = httpDomain(
  process.env.PW_DOMAIN_URL!,
  process.env.PW_DOMAIN_TOKEN!,
);
const domain: DomainCall = async (session, method, args, operation, signal) => {
  if (schemas.some((s: any) => s.name === method)) {
    const entry = handles.get(session);
    if (entry) {
      await ctx.sessions.flush(entry.handle.agent.session);
      await syncObservation(session);
    }
  }
  const result = await transportDomain(session, method, args, operation, signal);
  if(method==='read_image'){
    const entry=handles.get(session);
    if(!entry||entry.binding.role!=='main')throw Error('main_session_only');
    return media.read(entry.handle.agent,args.image_id);
  }
  return result;
};
// 生命周期和取消/结算所有权保持在driver；观察模块仅借用句柄。
const handles: SessionHandles = new Map();
const ctx = await profile(
  process.env.PW_SESSION_ROOT!,
  { ...config, persona: "" },
  domain,
);
const media = new MediaLifecycle(ctx,config,process.env.PW_SESSION_ROOT!);
await media.initialize();
const hash = (value: any) =>
  createHash("sha256").update(JSON.stringify(value)).digest("hex");
const syncObservation = installObservation(
  ctx,
  config,
  handles,
  domain,
  process.env.PW_SESSION_ROOT!,
);
const chains = new Map<string, Promise<any>>();
const requests = new Set<Promise<any>>();
const inflight = new Map<string, any>();
function reply(id: any, result: any, error?: string) {
  process.stdout.write(
    JSON.stringify({
      version: 1,
      id,
      ok: !error,
      ...(error ? { error } : { result }),
    }) + "\n",
  );
}
async function execute(req: any) {
  failures.delete(req.session);
  // 观察走原生只读句柄，不open/resume agent，也不排入模型执行链。
  if (req.method === "session_history")
    return history(ctx, req, handles.get(req.session)?.handle.agent.session);
  if (req.method === "open") {
    if (handles.has(req.session)) return { session: req.session };
    const persona = await domain(req.session, "epoch_persona", {}, "persona");
    const binding: Binding = { role: "main", policy: "forbid" };
    const options = {
      agentOptions: {
        provider: "product",
        model: config.model.id,
        maxTokens: config.model.max_tokens,
      },
      setup: (_ctx: any, agent: any) => {
        _ctx.systemPrompt.section({
          name: "deployment:persona-prefix",
          order: _ctx.systemPrompt.getSectionOrder("DEPLOYMENT_PERSONA_PREFIX"),
          text: persona.rendered,
          interpolate: false,
        });
        guard(agent, binding);
        stageBudget(agent, config, binding);
        budgetGuard(ctx, agent, config);
        agent.ctx.on("agent/pre-step", async (_: any, next: any) => {
          const decision = await next(),
            pending = handles.get(req.session)?.pending;
          if (decision.kind !== "enter" || !pending) return decision;
          return {
            ...decision,
            messages: [
              ...pending.add.map((item: any) =>
                createUserMessage({
                  source: memorySource(pending.operation, item),
                  content: [{ type: "text", text: memoryText(item) }],
                }),
              ),
              ...decision.messages,
            ],
          };
        });
      },
    };
    const handle = req.resume
      ? await ctx.agents.resume({
          resumeSessionId: SessionId(req.session),
          ...options,
        })
      : await ctx.agents.create({
          sessionId: SessionId(req.session),
          ...options,
        });
    try {
      assertToolContract(handle.agent);
    } catch (error) {
      await handle.dispose();
      throw error;
    }
    handles.set(req.session, { handle, binding, persona });
    await ctx.sessions.flush(handle.agent.session);
    return { session: req.session };
  }
  const entry = handles.get(req.session);
  if (!entry) throw Error("session not open");
  const agent = entry.handle.agent;
  if (req.method !== "release_job") assertToolContract(agent);
  if(req.method==='media_status')return media.status(req.session);
  if(req.method==='media_recover'){await media.finish(agent,req.seq);return media.status(req.session)}
  if(req.method==='release_media'){
    await entry.handle.dispose();handles.delete(req.session);
    return media.release(req.session,[...handles.values()].map(e=>e.handle.agent));
  }
  if (req.method === "rotation_tail") {
    return agent.runMaintenance(async () => {
      const tail = tailEvents(agent, req.cursor);
      await ctx.sessions.flush(agent.session);
      return { ...tail, header: agent.session.requestHeader() };
    });
  }
  if (req.method === "install_seed") return installTail(ctx, agent, req.plan);
  if (req.method === "verify_seed") {
    const surfaceHash = hash(agent.session.deriveMessages());
    await ctx.sessions.flush(agent.session);
    await entry.handle.dispose();
    handles.delete(req.session);
    await execute({ method: "open", session: req.session, resume: true });
    const restored = handles.get(req.session)!.handle.agent;
    const summaries = restored.session.deriveMessages().filter(
      (m: any) =>
        m.role === "user" &&
        m.content.some((b: any) => {
          try {
            return JSON.parse(b.text).kind === "conversation_summary";
          } catch {
            return false;
          }
        }),
    );
    if (summaries.length !== 1) throw Error("candidate_summary_count");
    if (hash(restored.session.deriveMessages()) !== surfaceHash)
      throw Error("candidate_surface_changed_on_resume");
    return { verified: true, surfaceHash };
  }
  if (req.method === "fork_job") {
    const events = agent.session.snapshotEvents();
    const body = (event: any) =>
      event.type === "user/message"
        ? (event.data.content ?? []).flatMap((block: any) => {
            if (block.type !== "text") return [];
            try {
              return [JSON.parse(block.text)];
            } catch {
              return [];
            }
          })
        : [];
    const input = events.find((e: any) => chatSequence(e) === req.input_seq);
    if (!input) throw Error("job input not admitted");
    const nextInput = events.find(
      (e: any) => e.seq > input.seq && chatSequence(e) !== undefined,
    );
    const range = events.filter(
      (e: any) => e.seq >= input.seq && (!nextInput || e.seq < nextInput.seq),
    );
    const endAfter = (seq: number) =>
      range.find((e: any) => e.seq > seq && e.type === "turn/end") as any;
    const trigger = range.find(
      (e: any) =>
        e.type === "tool/call" &&
        e.data.name === "request_memory_update" &&
        req.operation === req.session + ":" + e.data.callId,
    );
    // 人工游标只能是本输入普通 turn 或受管补提醒的完整结束，不能接受任意 turn/end。
    const admitted = range.filter(
      (e: any) =>
        e === input ||
        body(e).some(
          (v: any) =>
            v.kind === "continuation" ||
            (v.kind === "control" &&
              Array.isArray(v.data?.unfulfilled_message_ids) &&
              v.data.unfulfilled_message_ids.length > 0),
        ),
    );
    const candidates = admitted
      .map((e: any) => endAfter(e.seq))
      .filter((e: any) => e?.data.reason.kind === "completed");
    const boundary = trigger
      ? endAfter(trigger.seq)
      : req.cursor != null
        ? candidates.find((e: any) => e.seq === req.cursor)
        : endAfter(input.seq);
    if (!boundary || boundary.data.reason.kind !== "completed")
      throw Error("job requires completed turn");
    if (req.cursor != null && req.cursor !== boundary.seq)
      throw Error("snapshot cursor mismatch");
    await ctx.sessions.flush(agent.session);
    if (!handles.has(req.child)) {
      const binding: Binding = {
        role: "extract",
        policy: "forbid",
        phase: "none",
      };
      const options = {
        agentOptions: {
          provider: "product",
          model: config.model.id,
          maxTokens: config.model.max_tokens,
        },
        setup: (_c: any, a: any) => {
          _c.systemPrompt.section({
            name: "deployment:persona-prefix",
            order: _c.systemPrompt.getSectionOrder("DEPLOYMENT_PERSONA_PREFIX"),
            text: entry.persona.rendered,
            interpolate: false,
          });
          guard(a, binding);
          stageBudget(a, config, binding);
          budgetGuard(ctx, a, config);
        },
      };
      const exists = await ctx.sessionPersistence.stat(SessionId(req.child));
      const prefix = events.filter((e: any) => e.seq <= boundary.seq);
      const handle = exists
        ? await ctx.agents.resume({
            resumeSessionId: SessionId(req.child),
            ...options,
          })
        : await ctx.agents.create({
            sessionId: SessionId(req.child),
            meta: {
              parentSession: agent.session.id,
              isSeeded: true,
              delegationDepth: 1,
            },
            inheritedEventCount: SessionLogOffset(prefix.length),
            seed: buildForkSeed(prefix, boundary.seq),
            ...options,
          });
      try {
        assertToolContract(handle.agent);
      } catch (error) {
        await handle.dispose();
        throw error;
      }
      await media.retireInherited(handle.agent,req.session);
      handles.set(req.child, { handle, binding, persona: entry.persona });
      await ctx.sessions.flush(handle.agent.session);
    }
    return {
      cursor: boundary.seq,
      input_seq: req.input_seq,
      parent: req.session,
      child: req.child,
    };
  }
  if (req.method === "release_job") {
    if (entry.binding.role !== "extract")
      throw Error("not an extraction child");
    await entry.handle.dispose();
    handles.delete(req.session);
    return { released: true };
  }
  if (req.method === "summarize") {
    if (entry.binding.role !== "extract")
      throw Error("not an extraction child");
    return summarize(
      ctx,
      agent,
      entry.binding,
      {
        ...req.data,
        role: "extract",
        role_notice: entry.persona.extraction_notice,
      },
      req.max_chars,
      config.execution?.summary_deadline_seconds ?? 1800,
    );
  }
  if (req.method === "evolve") {
    if (entry.binding.role !== "extract") throw Error("not an extraction child");
    entry.binding.phase = "evolution";
    failures.delete(String(agent.session.id));
    const before = agent.session.snapshotEvents().length;
    let entered = false;
    // Native pre-step rejection settles tool results but never starts a second
    // model request, including malformed tools / text-only / concurrent calls.
    const stop = agent.ctx.on('agent/pre-step', async (_:any,next:any) => {
      if (entered) return {kind:'reject'};
      entered = true; return next();
    });
    agent.followup(envelope('persona_evolution_task',req.data));
    try {
      await settled(agent,config.execution?.extract_deadline_seconds ?? 1800,'evolution deadline');
      await ctx.sessions.flush(agent.session);
      const events:any[] = agent.session.snapshotEvents().slice(before);
      const budget = events.some(e=>e.type==='user/message'&&e.data.source?.kind==='pw-budget-stop');
      const tools = events.filter(e=>e.type==='tool/result');
      const reason=events.findLast(e=>e.type==='turn/end')?.data.reason.kind;
      const failure=failures.get(String(agent.session.id));
      const infrastructureFailure=tools.some(e=>e.data.message?.isError&&/domain_failure|TimeoutError|AbortError/.test(JSON.stringify(e.data.message)));
      const proposal=events.find(e=>e.type==='tool/call'&&e.data.name==='apply_persona_evolution')?.data.arguments;
      return {proposal,status:budget||failure?.includes('bytes_exceeded')?'skipped_budget':failure||infrastructureFailure||['error','cancelled'].includes(reason)?'failed':tools.length?'rejected':'no_submission'};
    } finally {stop();entry.binding.phase='none';}
  }
  if (req.method === "extract_stage") {
    if (entry.binding.role !== "extract")
      throw Error("not an extraction child");
    entry.binding.phase = req.phase;
    const before = agent.session.snapshotEvents().length;
    agent.followup(
      envelope("extraction_task", {
        ...req.data,
        role: "extract",
        role_notice: entry.persona.extraction_notice,
      }),
    );
    try {
      await settled(
        agent,
        config.execution?.extract_deadline_seconds ?? 1800,
        "extraction deadline",
      );
    } finally {
      entry.binding.phase = "none";
    }
    await ctx.sessions.flush(agent.session);
    const end = agent.session
      .snapshotEvents()
      .slice(before)
      .findLast((e: any) => e.type === "turn/end") as any;
    if (end?.data.reason.kind !== "completed")
      throw Error("extraction interrupted");
    return { status: "complete" };
  }
  if (req.method === "job_notice") {
    await agent.runMaintenance(async () => {
      const exists = agent.session.snapshotEvents().some(
        (e: any) =>
          e.type === "user/message" &&
          e.data.content?.some((b: any) => {
            try {
              return (
                JSON.parse(b.text).kind === "job_result" &&
                JSON.parse(b.text).job === req.job
              );
            } catch {
              return false;
            }
          }),
      );
      if (!exists)
        agent.session.append(
          "user/message",
          createUserMessage({
            source: { kind: "user" },
            content: [
              {
                type: "text",
                text: JSON.stringify({
                  kind: "job_result",
                  job: req.job,
                  data: req.data,
                }),
              },
            ],
          }),
          { surfaceOp: "append" },
        );
      await ctx.sessions.flush(agent.session);
    });
    return { notified: true };
  }
  if (req.method === "prompt" || req.method === "continue") {
    entry.binding.policy = req.policy;
    const before = agent.session.snapshotEvents().length;
    if (req.method === "continue") {
      agent.followup(
        createUserMessage({
          source: { kind: "pw-continuation", input_seq: req.seq },
          content: [
            {
              type: "text",
              text: JSON.stringify({
                kind: "continuation",
                data: { instruction: req.instruction },
              }),
            },
          ],
        }),
      );
    } else {
      let content:any[];
      try{content=await media.prepare(agent,req.seq,chatPayload(req.data??{},req.policy))}
      catch(error:any){
        if(['context_image_budget_exceeded','original_image_byte_budget_exceeded','image_dimension_budget_exceeded','model_request_body_estimate_exceeded','hard_watermark','single_input_image_dimension_budget_exceeded'].includes(error.message))
          return {status:'budget_paused',reason:error.message,admitted:false,single_input:error.message==='single_input_image_dimension_budget_exceeded'};
        throw error;
      }
      agent.followup(
        createUserMessage({ source: chatSource(req.seq), content }),
      );
    }
    try {
      await settled(
        agent,
        config.execution?.chat_deadline_seconds ?? 600,
        "product deadline",
      );
    } finally {
      entry.binding.policy = "forbid";
    }
    await ctx.sessions.flush(agent.session);
    const events = agent.session.snapshotEvents().slice(before);
    const end = events.findLast((e: any) => e.type === "turn/end") as any;
    if (
      end?.data.reason.kind === "blocked" &&
      events.some((e: any) => e.data.source?.kind === "pw-budget-stop")
    )
      return {
        status: "budget_paused",
        reason:
          events.findLast((e: any) => e.data.source?.kind === "pw-budget-stop")
            ?.data.source.reason ?? "hard_watermark",
        admitted: events.some((e: any) => e.type === "step/start"),
        cursor: end.seq,
      };
    if (end?.data.reason.kind !== "completed"){
      await media.failed(req.session,req.seq,'model_turn_incomplete');
      throw Error("turn did not complete");
    }
    await media.finish(agent,req.seq);
    await domain(
      req.session,
      "job_boundary",
      { input_seq: req.seq, cursor: end.seq },
      "boundary",
    );
    return {
      status: "complete",
      events: events.map((e: any) => ({ type: e.type, seq: e.seq })),
      history: agent.session.deriveMessages(),
    };
  }
  if (req.method === "remind") {
    const before = agent.session.snapshotEvents().length;
    entry.binding.policy = req.policy;
    agent.followup(
      envelope("control", {
        reply_policy: req.policy,
        unfulfilled_message_ids: req.ids,
        instruction: req.instruction,
      }),
    );
    try {
      await settled(
        agent,
        config.execution?.chat_deadline_seconds ?? 600,
        "reminder deadline",
      );
    } finally {
      entry.binding.policy = "forbid";
    }
    await ctx.sessions.flush(agent.session);
    const events = agent.session.snapshotEvents().slice(before);
    const end = events.findLast((e: any) => e.type === "turn/end") as any;
    if (
      end?.data.reason.kind === "blocked" &&
      events.some((e: any) => e.data.source?.kind === "pw-budget-stop")
    )
      return {
        status: "budget_paused",
        reason:
          events.findLast((e: any) => e.data.source?.kind === "pw-budget-stop")
            ?.data.source.reason ?? "hard_watermark",
        admitted: events.some((e: any) => e.type === "step/start"),
        cursor: end.seq,
      };
    if (end?.data.reason.kind !== "completed")
      throw Error("reminder did not complete");
    const input = agent.session
      .snapshotEvents()
      .findLast((e: any) => chatSequence(e) !== undefined);
    if(input)await media.finish(agent,chatSequence(input)!);
    if (input)
      await domain(
        req.session,
        "job_boundary",
        { input_seq: chatSequence(input), cursor: end.seq },
        "boundary",
      );
    return { status: "complete" };
  }
  if (req.method === "recall") {
    // The first system head is admitted by the loop, before the pre-step batch.
    // Appending memory before that head produces an invalid cold-recovery log.
    if (
      !agent.session
        .snapshotEvents()
        .some((e: any) => e.type === "system/message") &&
      req.plan.add.length
    ) {
      entry.pending = req.plan;
      return { deferred: true };
    }
    const result = await reconcile(ctx, agent, req.plan);
    entry.pending = undefined;
    return result;
  }
  if (req.method === "context") {
    const current = agent.session.requestHeader();
    const assembly = current
      ? null
      : await agent.ctx.systemPrompt.assemble({
          agent,
          scope: agent,
          session: agent.session,
        });
    const header = current ?? {
      config: {
        provider: "product",
        model: config.model.id,
        maxTokens: config.model.max_tokens,
      },
      tools: assembly!.tools,
    };
    const measured = ctx.tokenMeter.measure(agent.session, header);
    const bootstrap = !current
      ? ctx.tokenMeter.estimateMessage(
          createMessage({
            role: "system",
            content: [{ type: "text", text: entry.persona.rendered }],
            source: { kind: "system-prompt", sections: [] },
          }),
        )
      : 0;
    const pending =
      entry.pending?.add.reduce(
        (sum: number, item: any) =>
          sum +
          ctx.tokenMeter.estimateMessage(envelope("memory", item.visible)),
        0,
      ) ?? 0;
    const measurement = {
      ...measured,
      totalTokens:
        Math.max(
          measured.totalTokens,
          measured.surfaceTokens +
            Math.ceil(JSON.stringify(header.tools).length / 4),
        ) +
        bootstrap +
        pending,
    };
    const messages = agent.session.deriveMessages();
    let count = 0,
      bytes = 0;
    const images = [];
    for (const message of messages)
      for (const block of message.content)
        if (block.type === "image") {
          const image = await ctx.attachments.readImage(block.attachment);
          count++;
          bytes += image.data.byteLength;
          images.push({
            attachment: block.attachment,
            bytes: image.data.byteLength,
          });
        }
    const requestBytes=await estimatedBytes(ctx,messages,header.tools);
    const soft=(measurement.totalTokens+reserved(config)>limits(config).target*config.rotation.soft_percent/100||count>config.rotation.media_count*.6||bytes>config.rotation.media_bytes*.6||requestBytes>config.media.request_body_bytes*.75);
    await media.pressureChecked(req.session,soft);
    const events = agent.session.snapshotEvents();
    const usage = events
      .filter((e: any) => e.type === "assistant/message")
      .map((e: any) => ({ seq: e.seq, usage: e.data.usage ?? null }));
    return {
      measurement,
      estimated_request_bytes: await estimatedBytes(
        ctx,
        messages,
        header.tools,
      ),
      media: { count, bytes, images },
      context_window: config.model.context_window,
      reserved_output: config.model.max_tokens,
      target_tokens: limits(config).target,
      hard_token_limit: tokenLimit(config),
      reserved_stage_and_prompt: reserved(config),
      waterline:
        (measurement.totalTokens + reserved(config)) / limits(config).target,
      usage,
      system: entry.persona?.rendered,
      persona_revision: entry.persona?.revision,
      header: agent.session.requestHeader(),
      ...(req.metadata_only
        ? {}
        : {
            messages,
            loads: events
              .filter(
                (e: any) =>
                  e.type === "user/message" &&
                  ["pw-load", "pw-retirement"].includes(e.data.source?.kind),
              )
              .map((e: any) => ({
                seq: e.seq,
                source: e.data.source,
                active: agent.session.surface.nodes.includes(e.seq),
              })),
          }),
    };
  }
  if (req.method === "retire")
    return retire(ctx, agent, req.operation_id, req.target, req.memory_id);
  if (req.method === "diagnostics") {
    const all = agent.session.snapshotEvents();
    if (req.cursor_only) return { cursor: all.at(-1)?.seq ?? 0, events: [] };
    const events = all
      .filter(
        (e: any) =>
          e.seq > (req.after ?? 0) &&
          [
            "step/start",
            "step/end",
            "turn/end",
            "assistant/message",
            "assistant/attempt",
            "tool/call",
            "tool/result",
          ].includes(e.type),
      )
      .map((e: any) => {
        const d = e.data;
        const result: any = {
          type: e.type,
          seq: e.seq,
          time: e.time,
          turn: d.turn,
          step: d.step,
        };
        if (e.type === "turn/end")
          result.reason = [
            "completed",
            "cancelled",
            "error",
            "rejected",
            "blocked",
            "max-tokens",
          ].includes(d.reason?.kind)
            ? d.reason.kind
            : "other";
        if (e.type === "tool/call") {
          result.name = [
            "send_group_message",
            "read_memory",
            "read_image",
            "draw_cards",
            "request_memory_update",
            "apply_event_memory",
            "apply_profile_memory",
            "apply_knowledge_memory",
            "complete_memory_stage",
            "apply_persona_evolution",
          ].includes(d.name)
            ? d.name
            : "unknown";
          result.call_id = d.callId;
        }
        if (e.type === "tool/result") {
          result.call_id = d.message.toolCallId;
          result.failed = !!d.message.isError;
        }
        if (e.type === "assistant/message") {
          result.model = config.model.id;
          result.interrupted = !!d.interrupted;
          result.usage = Object.fromEntries(
            Object.entries(d.usage ?? {}).filter(
              ([key, value]) =>
                [
                  "inputTokens",
                  "outputTokens",
                  "totalTokens",
                  "cacheReadTokens",
                  "cacheWriteTokens",
                ].includes(key) && typeof value === "number",
            ),
          );
        }
        return result;
      });
    return { cursor: all.at(-1)?.seq ?? 0, events };
  }
  if (req.method === "history")
    return { messages: agent.session.deriveMessages() };
  throw Error("unsupported method");
}
try {
  for await (const line of createInterface({
    input: process.stdin,
    crlfDelay: Infinity,
  })) {
    let req: any;
    try {
      if (
        Buffer.byteLength(line) >
        (config.transport?.ipc_max_bytes ?? 64 * 1024 * 1024)
      )
        throw Error("request size");
      req = JSON.parse(line);
      if (req.version !== 1) throw Error("protocol version");
      if (req.method === "shutdown") {
        await Promise.allSettled([...requests]);
        reply(req.id, { stopped: true });
        break;
      }
      if (req.method === "request_status") {
        reply(req.id, {
          status: inflight.get(req.request_id)?.state ?? "settled",
        });
        continue;
      }
      if (req.method === "cancel_request") {
        const active = inflight.get(req.request_id);
        if (active?.state === "queued") {
          active.cancelled = true;
          active.state = "cancelled";
          reply(active.id, null, "management_request_cancelled");
        }
        // 取消仅发信号；原任务finally结算完成前不释放scope执行链。
        else if (active?.state === "running")
          handles
            .get(active.session)
            ?.handle.agent.cancel({ kind: "hook", reason: "RPC cancellation" });
        reply(req.id, {
          status: active?.state === "running" ? "cancelling" : "settled",
        });
        continue;
      }
      if (req.method === "cancel") {
        handles
          .get(req.session)
          ?.handle.agent.cancel({ kind: "hook", reason: "admin cancellation" });
        reply(req.id, { cancelled: true });
        continue;
      }
      const previous =
        req.method === "session_history"
          ? Promise.resolve()
          : (chains.get(req.session) ?? Promise.resolve());
      req.state = "queued";
      inflight.set(req.id, req);
      const task = previous
        .catch(() => {})
        .then(() => {
          if (req.cancelled) throw Error("management_request_cancelled");
          req.state = "running";
          return execute(req).finally(async () => {
            if (req.method !== "session_history")
              await syncObservation(req.session);
          });
        })
        .then(
          (result) => reply(req.id, result),
          (error) =>
            reply(
              req.id,
              null,
              ([
                  "tool_contract_changed_manual_epoch_required",
                  "candidate_budget_exceeded",
                  "candidate_install_incomplete",
                  "candidate_summary_count",
                  "candidate_surface_changed_on_resume",
                  "invalid_snapshot_boundary",
                  "tail_not_at_complete_boundary",
                  "tail_tool_pair_mismatch",
                  "image_description_incomplete","media_recovery_required","image_cache_capacity_exceeded",
                  "image_dimension_budget_exceeded","model_request_body_estimate_exceeded","hard_watermark",
                ].includes(error?.message)
                  ? error.message
                  : failures.get(req.session) ?? "runtime_request_failed"),
            ),
        );
      if (req.method !== "session_history") chains.set(req.session, task);
      requests.add(task);
      void task.finally(() => {
        requests.delete(task);
        inflight.delete(req.id);
      });
    } catch {
      reply(req?.id, null, "invalid_management_request");
    }
  }
} finally {
  for (const entry of handles.values()) await entry.handle.dispose();
  await ctx.fiber.dispose();
}
