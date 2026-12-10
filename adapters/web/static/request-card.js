import {displayTime,displayJSON} from './time-display.js';
// 卡片拥有详情加载的revision；会话generation/query由panel提供实时getter。
// 保留展开节点与Unicode输出原文；发送回执仅展示，unknown不重发。
import { el, api } from "./api.js";
import { human, n, pct, renderBody } from "./request-render.js";
const states = {
  prepared: "已准备（尚未发送）",
  sending: "发送/生成中",
  complete: "已完成",
  uncertain: "结果未确定",
  failed: "失败",
};
export function requestCard(item, t, selection) {
  const c = el("article", { class: "card request-card" }),
    s = item.stats,
    b = item.metadata.budgets;
  c.append(
    el("h3", {
      text: `轮次 ${item.turn ?? "未记录"} · 调用步骤 ${item.step ?? "未记录"} / 尝试 ${item.attempt} · ${states[item.status] || item.status}`,
    }),
    el("p", {
      text: `${displayTime(item.created_at)} · ${item.metadata.model} · 实际请求 ${n(item.body_bytes)} bytes · 输入本地估计 ${n(s.total_tokens)} token`,
    }),
  );
  const input = el(
    "details",
    {},
    el("summary", {
      text: `输入：沿用 ${s.reused_messages} 条前缀；查看本次完整输入原文`,
    }),
  );
  let outputRevision = 0;
  const fullOutput = el("p", {
    class: "history-content",
    "data-full-output": "true",
    text: "读取完整输出…",
  });
  input.refreshOutput = async () => {
    if (!input.open) return;
    const revision = ++outputRevision;
    try {
      const data = await api(
        "/api/requests?" +
          new URLSearchParams({
            ...selection.query(),
            request: item.id,
            output_only: "1",
          }),
      );
      if (t !== selection.generation() || revision !== outputRevision) return;
      fullOutput.textContent = data.output.output || "无文字输出";
    } catch (e) {
      if (t === selection.generation() && revision === outputRevision)
        fullOutput.textContent = "读取输出失败：" + e.message;
    }
  };
  input.addEventListener("toggle", async () => {
    if (!input.open) return;
    void input.refreshOutput();
    if (input.dataset.loaded) return;
    input.dataset.loaded = "1";
    const loading = el("p", { text: "读取受保护请求制品…" });
    input.append(
      loading,
      el("h4", { text: "完整已捕获输出（随轮询更新）" }),
      fullOutput,
    );
    try {
      const data = await api(
        "/api/requests?" +
          new URLSearchParams({ ...selection.query(), request: item.id }),
      );
      if (t !== selection.generation()) return;
      loading.replaceWith(renderBody(data.raw, data.stats));
    } catch (e) {
      loading.textContent = "读取失败：" + e.message;
      delete input.dataset.loaded;
    }
  });
  c.append(
    ...(s.previews || []).map((p) =>
      el("p", {
        class: "history-content",
        text: `输入新增/变化 #${p.index + 1} · ${{ system: "系统提示/人格", memory: "记忆", group: "聊天", conversation_summary: "低信任总结", function_call_output: "工具结果" }[p.kind] || p.kind} · 约 ${n(p.tokens)} token：${p.text}`,
      }),
    ),
    el("p", {
      text: `新增/变化 ${s.changed_messages} 条（至多预览8条）；完整有序输入可展开。`,
    }),
    input,
    el("h4", { text: "输出预览 / 工具调用（内部输出不等于群发）" }),
    el("p", {
      class: "history-content",
      text:
        item.output.output || "没有已观测可见文字；工具/最终结果见关联事件。",
    }),
    el("p", {
      text: `服务端未缓存 input ${n(item.output.usage?.inputTokens)} / output ${n(item.output.usage?.outputTokens)}；本地可复用前缀比例 ${pct(s.prefix_ratio)}（不保证实际缓存命中）；结束原因 ${item.output.finish_reason?.kind || "尚未返回"}`,
    }),
  );
  const system = el(
    "details",
    {},
    el("summary", { text: "相关系统与工具事件 / 发送回执" }),
  );
  if (!item.events_owner)
    system.append(
      el("p", {
        text: "此步骤还有后续尝试；原生工具事件仅关联该步骤最后尝试，避免把结果重复归给失败请求。",
      }),
    );
  let eventItem = item,
    eventRevision = 0;
  const eventBody = el("div"),
    eventNodes = new Map();
  system.append(eventBody);
  system.refreshEvents = async (updated) => {
    if (updated) eventItem = updated;
    if (!system.open) return;
    const revision = ++eventRevision,
      selected = eventItem;
    if (!selected.events_owner) {
      eventBody.replaceChildren(
        el("p", { text: "此步骤已有后续尝试，工具结果归属最后尝试。" }),
      );
      return;
    }
    let offset = selected.event_start ?? selected.metadata.start_seq;
    const nodes = [];
    try {
      do {
        const data = await api(
          "/api/history?" +
            new URLSearchParams({
              ...selection.query(),
              offset: String(offset),
              limit: "100",
              ...(selected.event_end != null
                ? { boundary: String(selected.event_end) }
                : {}),
            }),
        );
        if (t !== selection.generation() || revision !== eventRevision) return;
        for (const e of data.events) {
          const value = JSON.stringify(e),
            old = eventNodes.get(e.seq);
          const node =
            old?.value === value
              ? old.node
              : el(
                  "article",
                  {},
                  el("h4", {
                    text: `#${e.seq} · ${{ "tool/call": "工具调用", "tool/result": "工具结果", "assistant/message": "内部输出", "turn/end": "轮次结束", "step/end": "步骤结束", "step/start": "步骤开始", "maintenance/start": "维护开始", "maintenance/end": "维护结束", "user/message": "消息注入", "system/message": "系统提示" }[e.type] || e.type}`,
                  }),
                  human(e.data),
                );
          eventNodes.set(e.seq, { value, node });
          nodes.push(node);
        }
        for (const link of data.tool_links || [])
          if (link.deliveries.length)
            nodes.push(
              el("p", {
                text: "平台发送账本（工具请求不等于平台确认；unknown禁止自动重发）",
              }),
              el("pre", { text: displayJSON(link.deliveries) }),
            );
        offset = data.next;
      } while (offset != null);
      eventBody.replaceChildren(...nodes);
    } catch (e) {
      if (t === selection.generation() && revision === eventRevision)
        eventBody.append(el("p", { text: "事件读取失败：" + e.message }));
    }
  };
  system.addEventListener("toggle", () => {
    if (system.open) void system.refreshEvents();
  });
  input.dataset.section = "input";
  system.dataset.section = "events";
  c.append(
    system,
    el(
      "details",
      {},
      el("summary", { text: "技术详情 / 历史预算" }),
      el("pre", {
        text: JSON.stringify(
          { id: item.id, hash: item.body_hash, budgets: b, stats: s },
          null,
          2,
        ),
      }),
    ),
  );
  return c;
}
