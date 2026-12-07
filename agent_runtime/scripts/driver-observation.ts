/** 模型wire证据与只读观察索引接线；不创建、恢复、取消或释放agent。
 * handles由driver独占生命周期，本模块仅持有成功同步后的观察游标。
 */
import { createHash, randomUUID } from "node:crypto";
import { dirname } from "node:path";
import { evidence } from "../plugins/request-evidence.ts";
import {
  wireStream,
  limits,
  reserved,
  tokenLimit,
  estimatedBytes,
} from "../plugins/limits.ts";
import { loadPositions } from "../plugins/retirement.ts";
import type { profile } from "../profiles/product.ts";
import type { Binding, DomainCall } from "../plugins/product.ts";
export type SessionHandles = Map<
  string,
  {
    handle: any;
    binding: Binding;
    pending?: any;
    persona?: any;
  }
>;
export function installObservation(
  ctx: Awaited<ReturnType<typeof profile>>,
  config: any,
  handles: SessionHandles,
  domain: DomainCall,
  sessionRoot: string,
) {
  const hash = (value: any) =>
    createHash("sha256").update(JSON.stringify(value)).digest("hex");
  // 只有全部批次与surface落库成功才推进游标；失败重试由服务端唯一键去重。
  const observed = new Map<string, number>();
  async function syncObservation(session: string) {
    const entry = handles.get(session);
    if (!entry) return;
    const agent = entry.handle.agent,
      events = agent.session.snapshotEvents();
    let turn: number | null = null,
      step: number | null = null;
    const indexed = events.flatMap((e: any) => {
      if (e.type === "turn/start") turn = e.seq;
      if (e.type === "step/start") step = e.seq;
      const result =
        e.seq > (observed.get(session) ?? -1)
          ? [
              {
                seq: e.seq,
                type: e.type,
                turn,
                step,
                call_id: e.data.callId ?? e.data.message?.toolCallId ?? null,
                time: e.time,
              },
            ]
          : [];
      if (e.type === "step/end") step = null;
      if (e.type === "turn/end") {
        turn = null;
        step = null;
      }
      return result;
    });
    for (let start = 0; start < indexed.length; start += 100)
      await domain(
        session,
        "observation_sync",
        { events: indexed.slice(start, start + 100) },
        "observation",
      );
    const measured = ctx.tokenMeter.measure(agent.session),
      messages = agent.session.deriveMessages();
    let count = 0,
      bytes = 0;
    for (const m of messages)
      for (const b of m.content ?? [])
        if (b.type === "image") {
          const image = await ctx.attachments.readImage(b.attachment);
          count++;
          bytes += image.data.byteLength;
        }
    await domain(
      session,
      "observation_sync",
      {
        surface: {
          measurement: measured,
          media: { count, bytes },
          boundary: events.length,
          estimated_request_bytes: await estimatedBytes(
            ctx,
            messages,
            agent.session.requestHeader()?.tools ?? [],
          ),
          budgets: observationBudgets(config),
        },
      },
      "observation",
    );
    observed.set(session, events.at(-1)?.seq ?? -1);
  }
  ctx.on("llm/stream", (options, next) =>
    (async function* () {
      const session = String(options.sessionId ?? "");
      const admission = handles.get(session);
      if (admission?.pending) {
        const plan = admission.pending,
          nodes: Record<string, number> = {};
        for (const item of plan.add) {
          const node = admission.handle.agent.session
            .snapshotEvents()
            .find(
              (e: any) =>
                e.type === "user/message" &&
                e.data.source?.instance === item.instance,
            );
          if (!node) throw Error("recall admission missing");
          nodes[item.instance] = node.seq;
        }
        await ctx.sessions.flush(admission.handle.agent.session);
        await domain(
          session,
          "recall_commit",
          {
            operation: plan.operation,
            nodes,
            positions: loadPositions(ctx, admission.handle.agent, nodes),
          },
          plan.operation,
        );
        admission.pending = undefined;
      }
      await domain(session, "recall_check", {}, "step");
      const operation = randomUUID(),
        started = performance.now();
      let first: number | null = null,
        completed = false,
        usage: any = null;
      const blocks = options.messages.flatMap((m: any) => m.content ?? []);
      let bytes = 0,
        count = 0;
      for (const b of blocks)
        if (b.type === "image" && b.attachment) {
          const image = await ctx.attachments.readImage(b.attachment);
          bytes += image.data.byteLength;
          count++;
        }
      const entry = handles.get(session);
      await domain(
        session,
        "recall_observe",
        {
          phase: "start",
          system_hash: hash(
            options.messages.filter((m: any) =>
              ["system", "developer"].includes(m.role),
            ),
          ),
          tools_hash: hash(options.tools),
          message_hashes: options.messages.map(hash),
          estimated_tokens: entry
            ? ctx.tokenMeter.measure(entry.handle.agent.session).totalTokens
            : null,
          media_count: count,
          media_bytes: bytes,
        },
        operation,
      );
      if (entry) {
        await ctx.sessions.flush(entry.handle.agent.session);
        await syncObservation(session);
      }
      const events = entry?.handle.agent.session.snapshotEvents() ?? [];
      const capture = evidence(
        dirname(sessionRoot),
        session,
        operation,
        domain,
        {
          turn:
            events.findLast((e: any) => e.type === "turn/start")?.seq ?? null,
          step:
            events.findLast((e: any) => e.type === "step/start")?.seq ?? null,
          start_seq: events.length,
          current_tokens: entry
            ? ctx.tokenMeter.measure(entry.handle.agent.session).totalTokens
            : null,
          media_count: count,
          media_bytes: bytes,
          model: config.model.id,
          route: hash([config.model.protocol, config.model.base_url]),
          budgets: observationBudgets(config),
        },
      );
      let output = "",
        lastUpdate = 0,
        finishReason: any = null;
      try {
        for await (const chunk of wireStream(
          ctx,
          options,
          next,
          config,
          async (body) => {
            output = "";
            usage = null;
            completed = false;
            finishReason = null;
            await capture.before(body);
          },
        )) {
          const c = chunk as any;
          if (first === null && c.type === "text-delta")
            first = performance.now() - started;
          if (c.type === "text-delta") {
            output += c.text ?? c.delta ?? "";
            if (performance.now() - lastUpdate > 1000) {
              await capture.end({ streaming: true, output });
              lastUpdate = performance.now();
            }
          }
          if (c.type === "usage") usage = c.usage;
          if (c.type === "finish") {
            completed = ["stop", "tool-calls", "max-tokens"].includes(
              c.reason?.kind,
            );
            finishReason = c.reason;
          }
          yield chunk;
        }
      } finally {
        await capture.end({
          completed,
          output,
          usage,
          finish_reason: finishReason,
          end_seq: entry?.handle.agent.session.snapshotEvents().length ?? null,
        });
        await domain(
          session,
          "recall_observe",
          {
            phase: "end",
            elapsed_ms: Math.round(performance.now() - started),
            ttft_ms: first === null ? null : Math.round(first),
            completed,
            usage: usage
              ? Object.fromEntries(
                  Object.entries(usage).filter(
                    ([k, v]) =>
                      [
                        "inputTokens",
                        "outputTokens",
                        "cacheReadTokens",
                        "cacheWriteTokens",
                      ].includes(k) && typeof v === "number",
                  ),
                )
              : null,
          },
          operation,
        );
      }
    })(),
  );
  return syncObservation;
}

/** 已冻结配置的观测投影；不从后台实时配置伪造旧请求预算。 */
function observationBudgets(config: any) {
  return {
    window: config.model.context_window,
    target: limits(config).target,
    hard: tokenLimit(config),
    soft: Math.floor(
      (limits(config).target * config.rotation.soft_percent) / 100,
    ),
    reserve: reserved(config),
    media_count: config.rotation.media_count,
    media_bytes: config.rotation.media_bytes,
    request_bytes: config.media.request_body_bytes,
  };
}
