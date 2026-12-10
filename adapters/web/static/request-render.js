import {displayField} from './time-display.js';
// 纯展示：只处理传入的历史body，不读取当前配置补造历史。
import { el } from "./api.js";
const CHAT_KINDS = {
  chat_text: "聊天正文片段",
  chat_mention: "提及对象",
  chat_reply: "引用位置",
  chat_segment: "其他聊天片段",
  group: "聊天输入",
};
export function human(v, depth = 0) {
  if (depth > 8)
    return el(
      "details",
      {},
      el("summary", { text: "深层结构详情" }),
      el("pre", { text: JSON.stringify(v, null, 2) }),
    );
  if (v == null) return el("span", { text: "无" });
  if (typeof v === "string") {
    if (CHAT_KINDS[v]) return el("span", { text: CHAT_KINDS[v] });
    try {
      return human(JSON.parse(v), depth + 1);
    } catch {
      return el("p", { class: "history-content", text: v });
    }
  }
  if (typeof v !== "object") return el("span", { text: String(v) });
  const box = el("div");
  for (const [k, x] of Object.entries(v))
    box.append(
      el(
        "section",
        {},
        el("strong", {
          text:
            {
              kind: "类型",
              data: "信息",
              sender_id: "发送者 ID",
              sender_name: "发送者",
              message_id: "消息 ID",
              timestamp: "消息时间",
              mentions: "提及对象",
              reply_to: "引用消息",
              reply_snapshot: "引用快照",
              plain_text: "引用正文",
              text_placement: "兜底正文位置（原位置不可得）",
              name: "工具名称",
              arguments: "参数",
              content: "内容",
              message: "消息",
              text: "正文",
              status: "状态",
              reason: "原因",
              callId: "工具关联",
              isError: "执行错误",
              role: "角色",
            }[k] || k,
        }),
        human(displayField(k,x), depth + 1),
      ),
    );
  return box;
}
export const n = (x) =>
  typeof x === "number" ? Math.round(x).toLocaleString() : "不可得";
export const pct = (x) =>
  typeof x === "number" ? (x * 100).toFixed(1) + "%" : "不可得";
export function renderBody(raw, stats) {
  const value = JSON.parse(raw),
    box = el("div"),
    messages = value.input ?? value.messages ?? [];
  box.append(
    el("p", {
      text: `所选历史请求 · ${stats.method} · 工具定义/封装开销约 ${n(stats.overhead_tokens)} token；逐条不是独立账单。`,
    }),
    el(
      "details",
      {},
      el("summary", { text: "无改写请求原文" }),
      el("pre", { text: raw }),
    ),
    el(
      "details",
      {},
      el("summary", { text: "系统/工具及请求设置" }),
      el("pre", {
        text: JSON.stringify(
          Object.fromEntries(
            Object.entries(value).filter(
              ([k]) => !["input", "messages"].includes(k),
            ),
          ),
          null,
          2,
        ),
      }),
    ),
  );
  (Array.isArray(messages) ? messages : [messages]).forEach((m, i) => {
    const s = stats.items[i] || {},
      card = el(
        "article",
        { class: "card" },
        el("h4", {
          text: `${i + 1} · ${m.role || m.type || "输入"} · 约 ${n(s.tokens)} token（文字 ${n(s.text_tokens)} / 图片 ${n(s.image_tokens)}）`,
        }),
      );
    for (const b of Array.isArray(m.content)
      ? m.content
      : [
          {
            type: "text",
            text: m.content ?? m.arguments ?? m.output ?? JSON.stringify(m),
          },
        ]) {
      if (b.type === "input_image") {
        const image = el(
          "details",
          {},
          el("summary", { text: "按需查看原图（视觉token为保守估算）" }),
        );
        image.addEventListener("toggle", () => {
          if (image.open && !image.querySelector("img"))
            image.append(
              el("img", {
                class: "history-image",
                src: b.image_url,
                alt: "请求实际原图",
              }),
            );
        });
        card.append(image);
      } else card.append(human(b.text ?? b));
    }
    for (const img of s.images || [])
      card.append(
        el("p", {
          text: `原图 ${n(img.width)} × ${n(img.height)} · ${n(img.bytes)} bytes · ${img.method}`,
        }),
      );
    box.append(card);
  });
  return box;
}
