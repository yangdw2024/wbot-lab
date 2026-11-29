# 多平台数据源泛化与适配器指南

W-BOT Lab 的分析、榜单可视化、Bug 提取与 MCP 内核与微信采集层完全解耦。你可以把任意数据源映射到统一结构，直接复用全套看板和 MCP 工具。

---

## 1. 标准输入记录格式（JSON / CSV）

任意平台的导出器只要输出以下 JSON 数组（或等效 CSV 列），即可通过 `core.import_data()` 或 Web 界面一键导入：

| 字段 | 是否必填 | 说明 | 示例 |
|---|---|---|---|
| `time` | 必填 | ISO8601（推荐带时区偏移）或 `YYYY-MM-DD HH:MM:SS` | `"2026-11-28T14:30:00+08:00"` |
| `sender` | 必填 | 发送者显示名 / 账号 | `"Alice"` |
| `content` | 必填 | 消息文本或占位符 | `"bug: API 返回 502"` |
| `group` | 建议 | 会话 / 频道 / 项目名称 | `"研发交流频道"` |
| `chat_id` | 可选 | 稳定会话 ID | `"discord_chan_12345"` |
| `chat_type` | 可选 | `group` / `private` / `self` / `service` / `imported` | `"group"` |
| `kind` | 可选 | `text` / `图片` / `文件/链接/卡片` 等 | `"text"` |
| `content_status` | 可选 | `provided_text` / `placeholder` / `nontext_metadata` | `"provided_text"` |

---

## 2. 常见平台泛化示例

- **Discord / Slack / 飞书群**：把频道消息 JSON 映射为 `chat_type="group"`, `chat_id="channel_<id>"`, `group="<频道名>"`。
- **Telegram Export (`result.json`)**：遍历 `messages` 数组，把 `date`、`from`、`text`（拼接富文本片段）映射为标准 JSON 后导入。
- **GitHub Issues / Discussions 评论流**：把每个仓库或 Issue 设为 `group`，评论作者设为 `sender`，即可用 `visual_boards.py` 生成贡献者活跃榜、Bug/TODO 榜单和 24h 活跃热力图。
- **个人笔记 / Bug 备忘流**：设为 `chat_type="self"`，直接利用「Bug 与备忘提取」自动聚合同类报错、命令、路径和参考链接。

---

## 3. 自定义行业榜单词典（`topics.json`）

在 `<data-dir>/data/topics.json` 写入 JSON 对象即可扩展或覆盖内置分类词典：

```json
{
  "计算化学与模拟": ["Gaussian", "GROMACS", "ORCA", "Multiwfn", "ESP", "HOMO", "LUMO"],
  "模型与推理": ["GPT", "Claude", "Gemini", "DeepSeek", "Qwen", "Codex"],
  "线上故障与待办": ["bug", "报错", "traceback", "timeout", "TODO", "FIXME"]
}
```
