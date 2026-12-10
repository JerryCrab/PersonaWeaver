import {displayJSON} from './time-display.js';
import { scopeSelector } from "./scope-ui.js";
import { el, api, safe, notify } from "./api.js";
const json = (value) => el("pre", { text: displayJSON(value) });
export function parseConfig(snapshot, editor) {
  const draft = JSON.parse(editor.value);
  draft.permissions = snapshot.value.permissions;
  draft.enabled = snapshot.value.enabled;
  draft.napcat.bot_id = snapshot.value.napcat.bot_id;
  for (const item of snapshot.fields) {
    let value = draft;
    for (const key of item.path.split(".")) value = value?.[key];
    const valid =
      item.type === "int"
        ? Number.isInteger(value)
        : item.type === "bool"
          ? typeof value === "boolean"
          : item.type === "list"
            ? Array.isArray(value) && value.every((v) => typeof v === "string")
            : typeof value === "string";
    if (
      !valid ||
      (item.range && (value < item.range[0] || value > item.range[1]))
    )
      throw Error(item.label + "：类型或范围不合法");
  }
  if (draft.rotation.soft_percent >= draft.rotation.hard_percent)
    throw Error("软水位必须小于硬水位");
  const reserve =
    Math.max(
      draft.model.max_tokens,
      draft.execution.extract_output_tokens,
      draft.execution.summary_output_tokens,
    ) + draft.rotation.reserve_tokens;
  if (
    reserve + 512 >
    Math.floor(
      (Math.min(draft.rotation.target_tokens, draft.model.context_window) *
        draft.rotation.hard_percent) /
        100,
    )
  )
    throw Error("阶段输出与提示预留后，硬水位内必须至少剩余512 token输入空间");
  if (
    Math.max(
      draft.model.max_tokens,
      draft.execution.extract_output_tokens,
      draft.execution.summary_output_tokens,
    ) > draft.model.max_output_tokens
  )
    throw Error("阶段输出不能超过模型最大输出能力");
  return draft;
}
export function configFields(snapshot, editor) {
  const section = el("section"),
    groups = new Map();
  for (const item of snapshot.fields) {
    if (
      ["permissions.master_accounts", "napcat.bot_id", "enabled"].includes(
        item.path,
      )
    )
      continue;
    if (!groups.has(item.group)) {
      const group = el("fieldset", {}, el("legend", { text: item.group }));
      groups.set(item.group, group);
      section.append(group);
    }
    let value = snapshot.value;
    for (const part of item.path.split(".")) value = value[part];
    const field = el(item.type === "list" ? "textarea" : "input", {
      "aria-label": item.label,
      "data-setting": item.path,
    });
    if (item.type === "bool") {
      field.type = "checkbox";
      field.checked = value;
    } else {
      field.value = Array.isArray(value) ? value.join("\n") : value;
      if (item.type !== "list")
        field.type = item.type === "int" ? "number" : "text";
    }
    if (item.range) {
      field.min = item.range[0];
      field.max = item.range[1];
      field.step = 1;
    }
    field.disabled = item.readonly;
    field.onchange = () => {
      const draft = JSON.parse(editor.value),
        parts = item.path.split(".");
      let target = draft;
      for (const part of parts.slice(0, -1)) target = target[part];
      target[parts.at(-1)] =
        item.type === "bool"
          ? field.checked
          : item.type === "int"
            ? Number(field.value)
            : item.type === "list"
              ? field.value.split("\n").filter(Boolean)
              : field.value;
      editor.value = JSON.stringify(draft, null, 2);
    };
    groups
      .get(item.group)
      .append(
        el("label", {}, item.label, field),
        el("small", {
          text: `默认 ${JSON.stringify(item.default)}${item.range ? " · 范围 " + item.range.join("–") : ""} · ${item.effect}`,
        }),
      );
  }
  section.append(
    el("p", {
      text: "实际生效监听设置（与已保存不同则需重启）；平台是否在线请看总览。保存不是连通验证。水位相对 min(日常目标, 模型窗口)，计入输入、最大阶段输出及提示预留；输出含reasoning。原图bytes不同于base64，最终完整JSON另有硬检查。模型流空闲与任务总期限独立；超时先取消结算，unknown不自动重发。自动提取由软水位触发；人工提取在任务页，工具主动提取不另设虚假开关。人格在机器人核心人格页，scope 在总览独立配置。",
    }),
    json({
      effective_web: snapshot.effective_web,
      model_validation: snapshot.model_validation,
      connections: snapshot.connection_state.connection_application,
    }),
    el("button", {
      text: "验证模型连接（发送合成请求）",
      onclick: safe(async () => {
        const result = await api("/api/model-check", "POST", {});
        notify(JSON.stringify(result));
      }),
    }),
  );
  return section;
}
export async function prompts(root, heading) {
  root = heading("集中 Prompt 管理");
  const snapshot = await api("/api/prompts");
  root.append(
    el("p", {
      text: "纯文字模板，无插值变量。人格字段在“机器人核心人格”编辑。固定十工具 schema、领域校验和阶段权限不能通过模板修改。已保存版本只用于新 epoch/新任务/新操作；在途与重试保持已绑定版本。",
    }),
  );
  for (const item of snapshot.items) {
    const edit = el("textarea", {
      "aria-label": item.name,
      rows: 8,
      value: item.text,
    });
    const status = el("p", {role: "status"});
    root.append(
      el(
        "section",
        { class: "card" },
        el("h2", { text: item.purpose + " · " + item.name }),
        el("p", { text: `已保存版本 ${item.revision} · ${item.effect}` }),
        ...(item.contract_review_required ? [el("p", { role:"alert", text:item.contract_notice })] : []),
        edit,
        el("p", {text: "恢复默认会替换此编辑框内容（包括未保存草稿），不会立即保存；默认来自当前安装版本。"}),
        el("button", {
          text: "恢复默认 " + item.name,
          onclick: () => {
            if (edit.value !== item.text && edit.value !== item.default_text &&
                !confirm("恢复默认将替换 " + item.name + " 的未保存草稿，是否继续？")) return;
            edit.value = item.default_text;
            status.textContent = "已载入默认，点击保存后生效";
          },
        }),
        status,
        el("button", {
          text: "保存 " + item.name,
          onclick: safe(async () => {
            await api("/api/prompts", "PUT", {
              name: item.name,
              text: edit.value,
              revision: item.revision,
            });
            notify("模板已保存，旧历史与在途任务不变");
            await prompts(root, heading);
          }),
        }),
      ),
    );
  }
  root.append(
    el("h2", { text: "正在使用/历史绑定版本（最近200项）" }),
    json(snapshot.bindings),
  );
}
export { history } from "./history-ui.js";
