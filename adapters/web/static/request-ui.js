import {displayTime,displayJSON,rememberTimes} from './time-display.js';
// panel独占轮询、取消和generation；旧响应不得更新新选中的session。
import { el } from "./api.js";
import { n, pct } from "./request-render.js";
import { requestCard } from "./request-card.js";
export function requestPanel() {
  const root = el("section", { "aria-label": "逐次请求观察" }),
    status = el("p", { role: "status" }),
    capacity = el("section", { class: "request-capacity" }),
    usage = el("p"),
    activities = el("section"),
    list = el("section"),
    follow = el("input", { type: "checkbox", checked: true }),
    next = el("button", { text: "更早调用" }),
    back = el("button", { text: "最新调用" });
  let generation = 0,
    query = null,
    before = null,
    cursor = null,
    timer = null,
    busy = false,
    signature = "",
    controller,
    version = "";
  const cards = new Map(),
    turns = new Map();
  root.addEventListener(
    "wheel",
    (e) => {
      if (e.deltaY < 0) {
        follow.checked = false;
        status.textContent = "已暂停跟随，保留当前阅读位置。";
      }
    },
    { passive: true },
  );
  function capacityView(surface, isCurrent) {
    capacity.replaceChildren(
      el("h2", {
        text: isCurrent
          ? "当前有效上下文占用"
          : "所选历史session最近观测的有效上下文",
      }),
    );
    if (!surface) {
      capacity.append(
        el("p", { text: "尚无已观测有效上下文；不以历史请求或现今配置伪造。" }),
      );
      return;
    }
    const v = surface.value,
      b = v.budgets,
      t = v.measurement.totalTokens,
      total = t + b.reserve;
    capacity.append(
      el("p", {
        text: `本地 tokenMeter 估算 · ${displayTime(surface.updated_at)} · 输入约 ${n(t)} + 输出/控制预留 ${n(b.reserve)} / 日常目标 ${n(b.target)} · 模型窗口 ${n(b.window)}`,
      }),
    );
    for (const [label, value, max] of [
      ["提取软水位", total, b.soft],
      ["硬水位", total, b.hard],
      ["图片张数", v.media.count, b.media_count],
      ["原图字节", v.media.bytes, b.media_bytes],
      [
        v.request_bytes_actual ? "本次请求实际字节" : "请求体预估字节",
        v.estimated_request_bytes,
        b.request_bytes,
      ],
    ])
      capacity.append(
        el(
          "label",
          {},
          `${label}：${n(value)} / ${n(max)}；剩余 ${n(max - value)}（${pct(value / max)}）`,
          el("progress", { max, value: Math.min(value, max) }),
        ),
      );
    const limits = [
      ["token硬水位", total / b.hard],
      ["图片张数", v.media.count / b.media_count],
      ["原图字节", v.media.bytes / b.media_bytes],
      ["请求体", v.estimated_request_bytes / b.request_bytes],
    ].sort((a, b) => b[1] - a[1]);
    capacity.append(
      el("p", {
        text:
          "最接近限制：" +
          limits[0][0] +
          "；这是容量占用，不是提取任务完成进度。",
      }),
    );
  }
  async function load() {
    if (!query || busy) return;
    busy = true;
    const t = generation;
    controller?.abort();
    controller = new AbortController();
    try {
      const response = await fetch(
        "/api/requests?" +
          new URLSearchParams({
            ...query,
            ...(before ? { before } : {}),
            events_after: "-1",
            ...(version ? { since: version } : {}),
          }),
        { signal: controller.signal, headers: {"X-PW-Display-Time":"1"} },
      );
      if (!response.ok) throw Error("HTTP " + response.status);
      const data = await response.json();
      if (t !== generation) return;
      rememberTimes(data._pw_time_display);
      delete data._pw_time_display;
      if (data.unchanged) return;
      const readingY = window.scrollY;
      version = data.version;
      capacityView(data.surface, data.is_current);
      const u = data.usage;
      usage.textContent = `本session累计实际调用 ${u.calls} · 服务端完整input ${n(u.input)} / 已返回output ${n(u.output)}（输出覆盖 ${u.output_covered}/${u.calls}） · 输入缺口中的已知分量 ${n(u.input_known_partial)}（不并入完整input/cache分母） · 无效统计 ${u.invalid} · usage覆盖 ${u.covered}/${u.calls}（缺失 ${u.missing}，未确定 ${u.unknown}） · 实测cache ${pct(u.cache_ratio)}，缓存字段覆盖 ${u.cache_covered}/${u.calls}，分母为这些请求含缓存的input ${n(u.cache_input_denominator)}。reasoning子项 ${n(u.reasoning)}（仅已返回部分），含在output不重复加总；提取分支不混加。`;
      const sig = JSON.stringify(data.items);
      if (sig !== signature) {
        signature = sig;
        for (const item of data.items) {
          const prev = cards.get(item.id);
          if (prev && prev.value === JSON.stringify(item)) continue;
          const node = requestCard(item, t, {
            query: () => query,
            generation: () => generation,
          });
          if (prev) {
            for (const section of ["input", "events"]) {
              const expanded = prev.node.querySelector(
                `details[data-section="${section}"]`,
              );
              if (expanded) {
                node
                  .querySelector(`details[data-section="${section}"]`)
                  .replaceWith(expanded);
                if (section === "input") void expanded.refreshOutput();
              }
            }
            prev.node.replaceWith(node);
          }
          cards.set(item.id, { node, value: JSON.stringify(item) });
        }
        const groups = new Map();
        for (const item of data.items) {
          const key = item.turn ?? item.id;
          if (!groups.has(key)) groups.set(key, []);
          groups.get(key).push(item);
        }
        const nodes = [];
        let first = true;
        for (const [key, items] of groups) {
          let group = turns.get(key);
          if (!group) {
            group = el("details", { open: first }, el("summary"), el("div"));
            turns.set(key, group);
          }
          group.querySelector("summary").textContent =
            `轮次 ${key} · 模型调用 ${items.length} 次（本页） · 工具 ${items.reduce((sum, i) => sum + i.tool_count, 0)} 次 · ${displayTime(items[0].created_at)}`;
          group
            .querySelector("div")
            .replaceChildren(...items.map((i) => cards.get(i.id).node));
          nodes.push(group);
          first = false;
        }
        list.replaceChildren(...nodes);
        if (!data.items.length)
          list.append(
            el("p", { text: "尚无逐次请求证据；浏览不会调用模型。" }),
          );
      }
      for (const item of data.items) {
        const events = cards
          .get(item.id)
          ?.node.querySelector("details[data-section=events]");
        if (events) void events.refreshEvents(item);
      }
      activities.replaceChildren(
        el("h3", { text: "会话系统活动（最近20条；全部见原生事件分页）" }),
        ...(data.activities || []).map((e) =>
          el("p", {
            text: `#${e.seq} · ${{ "user/message": "输入或维护注入", "maintenance/start": "维护开始", "maintenance/end": "维护结束", "turn/start": "轮次开始" }[e.type] || e.type} · ${displayTime(e.time)}`,
          }),
        ),
      );
      cursor = data.next;
      next.disabled = cursor == null;
      status.textContent =
        "只读观察已更新 · " +
        displayTime(data.updated_at) +
        " · 容量状态：" +
        ({ normal: "正常", soft: "已达软水位", blocked: "达到硬限制" }[
          data.pressure?.status
        ] || "未触发") +
        " " +
        (data.pressure?.reason || "") +
        " · 提取状态：" +
        (data.jobs
          .map(
            (j) =>
              `${{ event: "事件提取", profile: "人物提取", knowledge: "知识提取", summary: "会话总结" }[j.phase] || "等待阶段"} / ${{ queued: "排队中", running: "执行中", complete: "完成", failed: "失败", interrupted: "已中断", cancelled: "已取消" }[j.status] || j.status}`,
          )
          .join("；") || "无排队提取") +
        " · 轮换：" +
        (data.rotations
          .map(
            (r) =>
              ({
                ready: "等待安全边界",
                preparing: "准备新epoch",
                complete: "已轮换",
                failed: "轮换受阻",
                cancelled: "已取消",
              })[r.status] || r.status,
          )
          .join("；") || "未排队");
      // 复用详情节点仍会短暂脱离文档；恢复同步布局前的阅读位置。
      window.scrollTo({
        top: readingY,
        left: window.scrollX,
        behavior: "instant",
      });
    } catch (e) {
      if (t === generation && e.name !== "AbortError")
        status.textContent = "自动加载失败：" + e.message + "；将自动重试。";
    } finally {
      if (t === generation) busy = false;
      if (t === generation && root.isConnected)
        timer = setTimeout(() => {
          if (follow.checked && !document.hidden && !before) void load();
          else timer = setTimeout(() => void loadIfFollowing(), 2000);
        }, 2000);
    }
  }
  function loadIfFollowing() {
    if (!root.isConnected) return;
    if (follow.checked && !document.hidden && !before) void load();
    else timer = setTimeout(loadIfFollowing, 2000);
  }
  next.onclick = () => {
    before = cursor;
    signature = "";
    version = "";
    void load();
  };
  back.onclick = () => {
    before = null;
    signature = "";
    version = "";
    void load();
  };
  root.append(
    el("label", {}, follow, "跟随最新（后台标签页暂停）"),
    status,
    capacity,
    usage,
    back,
    next,
    list,
    activities,
  );
  function clear() {
    clearTimeout(timer);
    controller?.abort();
    generation++;
    busy = false;
    query = null;
    version = "";
    signature = "";
    cards.clear();
    turns.clear();
    list.replaceChildren();
    capacity.replaceChildren();
    usage.textContent = "";
    activities.replaceChildren();
    status.textContent = "等待所选会话…";
  }
  return {
    node: root,
    clear,
    set(value) {
      if (JSON.stringify(query) === JSON.stringify(value)) return;
      clearTimeout(timer);
      controller?.abort();
      generation++;
      busy = false;
      query = value;
      before = null;
      signature = "";
      version = "";
      cards.clear();
      turns.clear();
      list.replaceChildren();
      void load();
    },
  };
}
