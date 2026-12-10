# 静态牌堆配置

`draw_cards`仅供主会话使用，不自动发送群消息。内容由启动时加载的静态 JSON 决定，工具参数不能指定文件路径，不执行代码、模板、递归引用或网络请求。

启动时将实际可用牌堆的 `deck_id`、名称、`description`、别名和张数追加到 `draw_cards` 工具描述，模型无需猜测牌堆名称；不会把全部牌面内容放入描述。描述和抽取使用同一份启动快照。静态 `product-tools.json` 保留通用合同，实际模型请求包含追加后的目录。

## 路径、覆盖与生效

- 固定用户路径为 **`<data-dir>/decks.json`**；`data-dir`就是启动 CLI 时的`--data-dir`，不是当前工作目录。例如用`--data-dir /srv/personaweaver/state`启动，则用户牌堆位于`/srv/personaweaver/state/decks.json`。
- 文件不存在时加载安装包内`personaweaver/decks.json`：默认22张大阿卡纳，ID `tarot`、名称“塔罗牌”。
- 用户文件存在时，**整个目录替换内置目录，不合并**。若既要塔罗又要自定义牌堆，先复制内置 JSON 到用户路径，再向`decks`数组添加牌堆。只放下面的示例就只有“每日灵感”，不再提供塔罗。
- 停止程序，修改文件，再启动生效。若名称、说明、别名或张数改变，工具描述也随之改变；暂停空闲后在管理台显式重置旧上下文，再启用接纳，不能续接旧工具合同。首次采用动态描述也需重置旧上下文。运行中修改不会热加载；已启动实例保持原目录。启动发现无效文件会报错退出，不偷偷退回默认牌堆。
- 程序、升级和安装流程都不生成或覆盖用户`decks.json`；升级只替换安装包默认文件。备份数据目录时应包含用户牌堆。此文件不属于管理台配置/Prompt资产导入导出。
- 用户文件必须是普通 UTF-8 JSON，最多4 MiB，拒绝符号链接和重复JSON键；错误信息不回显牌面内容。建议只授予本机管理员写权限。

## 完整普通牌堆示例

保存为上述用户`decks.json`。这是一副两张的普通牌堆，不含正逆位：

```json
{
  "schema_version": 1,
  "decks": [
    {
      "deck_id": "daily",
      "name": "每日灵感",
      "description": "通过观察与感谢提示记录日常体验。",
      "aliases": ["灵感"],
      "provenance": "由本机管理员独立编写。",
      "cards": [
        {"card_id": "observe", "name": "观察", "text": "记录今天一个以前没有注意到的细节。"},
        {"card_id": "thank", "name": "感谢", "text": "向一位帮助过你的人表达感谢。"}
      ]
    }
  ]
}
```

调用`draw_cards({"deck_name":"daily","count":2})`，也可用“每日灵感”或“灵感”。返回`deck_id`、`deck_name`及有序`cards`；普通牌含`card_id`、`name`、`text`，没有强制生成的`orientation`或`meaning`。

## Schema v1

牌堆可选 `description` 为 1–1000 字符的非空说明，不允许首尾空白。旧文件省略时工具目录显示“未提供说明”；`provenance` 仍仅用于来源记录，不作为面向模型的用途说明。

机器可读定义：[decks.schema.json](../personaweaver/decks.schema.json)。启动校验同时检查JSON Schema无法独立表达的跨牌堆名称冲突和按ID唯一性。

| 字段 | 规则 |
| --- | --- |
| schema_version | 必须是整数1，不接受true；未知版本拒绝 |
| decks | 1–100副牌；不存在隐式默认牌或自动补牌 |
| deck_id | 全目录唯一，1–64字符，首字符为ASCII字母或数字，其余可含`_.-` |
| name | 必填非空名称，最多100字符，不含首尾空白 |
| aliases | 可选，至多20个不同的非空名称，各至多100字符；允许同一牌堆别名等于自身ID |
| ID/名称/别名 | 区分大小写；不同牌堆间不能冲突，避免选牌歧义 |
| provenance | 可选非空来源说明，最多4000字符 |
| cards | 每副1–10000张；抽取数量由所选牌堆大小决定，不受22限制 |
| card_id | 在该牌堆内唯一，格式同deck_id；全局身份为(deck_id, card_id) |
| 卡牌name | 必填，规则同牌堆name；可以同名，由card_id区分 |
| text | 可选普通文本，1–12000字符，无首尾空白，不解释执行 |
| orientations | 可选对象，必须同时提供非空`upright`和`reversed`文本，各至多12000字符 |

每张牌必须至少提供`text`或`orientations`之一，可以两者都有；未知字段拒绝。带正逆位的单牌示例：

```json
{
  "card_id": "balance",
  "name": "平衡",
  "text": "思考时间分配。",
  "orientations": {"upright": "保留稳定的节奏。", "reversed": "调整失衡的安排。"}
}
```

带`orientations`的牌独立等概率选择正位/逆位，返回`orientation`和对应`meaning`，若有`text`也保留；同一牌堆允许普通牌和带正逆位的牌共存。系统随机源抽取，单次无放回；不同operation重新抽取。

## 错误与恢复

启动错误包括`deck_config_json`（畸形JSON/编码）、`deck_config_version`、`deck_config_empty_deck`、`deck_config_duplicate_deck_id`、`deck_config_duplicate_card_id`、`deck_config_ambiguous_name`、`deck_config_fields`、`deck_config_text`、`deck_config_missing_content`、`deck_config_duplicate_json_key`、`deck_config_too_large`、`deck_config_symlink`或`deck_config_unreadable`。修正文件后重新启动，不自动跳过坏牌。

工具错误`unknown_deck`表示启动目录无此选择；`invalid_card_parameters`表示参数不合法（count必须为正整数，不接受布尔）；`card_count_out_of_range`表示超过牌堆张数。模型收到明确错误及下一步建议，不随机选其他牌堆。

已完成operation将参数指纹及结果持久保存在SQLite。相同会话、operation和参数的重试先返回原回执，即使停机修改后该牌堆已缩小、改名或删除，也不重抽。复用operation但改变参数或会话会报`card_operation_conflict`。新operation使用当前启动目录；回执不是跨会话授权。

## 默认数据与许可证

PersonaWeaver采用 **GPL-3.0-only**，全文见顶层[LICENSE](../LICENSE)，不是“GPL-3.0-or-later”。上游依赖保持各自许可证，不据此重新授权依赖。

默认牌组参考OlivaDiceCore的22张大阿卡纳及正逆位结构，释义为本项目独立编写的简短反思提示。**不宣称与OlivaDiceCore原释义完全一致**，不复制其AGPL释义或代码，运行包也不依赖同级仓库。自定义牌堆内容由管理员负责确认来源及复用权限；放入JSON并不消除来源的许可要求。

## 主机时间与中文说明

默认 Prompt、工具及嵌套参数说明以中文叙述，机器标识保持原值。新模型消息及管理台可读时间按服务端主机时区显示，不按浏览器时区；存储与审计原文不重写。已有自定义模板不自动覆盖，旧工具合同须暂停空闲后显式重置上下文。详细边界与采用步骤见[时间与中文提示](time_and_prompt_language.md)。
