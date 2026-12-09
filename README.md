# ToolHub

统一管理本机所有 AI 编码 agent（WorkBuddy / Codex / Cursor / Claude Code / Qoder / Trae …）的 **skill** 与 **MCP 配置**。

核心思路：所有 agent 的 `skills/` 目录都通过 junction 指向**同一个中心库**，装一次 skill，全机通用。

```
                    ┌─────────────────────┐
                    │   中心库 skills/     │
                    │   (git 仓库，可备份)  │
                    └──────────┬──────────┘
              ┌───────────────┼───────────────┐
              ↓               ↓               ↓
        ~/.workbuddy     ~/.codex        ~/.cursor      … 24 个 agent
          /skills         /skills         /skills
```

## 为什么需要它

- 每个 agent 各装一份 skill → 磁盘翻倍、版本分叉、改一处要改 N 处
- agent 自己装的 skill 落在它自己的目录里，别的 agent 拿不到
- MCP 配置散落各处，不知道哪里缺、哪里重复
- 换机器时 skill 全丢

## 特性

**Web 面板**

- **星图总览** — 中心库向各 agent 辐射的关系图，节点颜色即健康状态，悬停看详情，点击下钻
- **按 Agent 看 skill** — 每张卡片有开关（是否纳入管理）、可展开逐个勾选挂载、全选/全不选
- **按 Skill 看** — 紧凑列表，一屏 17 行，悬停出操作按钮
- **扫描任意目录或 zip** — 找出没进中心库的 skill，一键导入
- **MCP 矩阵** — 行是 server、列是 agent，配置漂移一眼可见，支持同步到其它 agent
- **GitHub 备份** — 写操作自动 commit，后台推送
- **体检诊断** — 死链、实体副本、漏收编、配置漂移，每条都能一键修复

**MCP Server（32 个工具）**

让 agent 直接管理，不需要打开面板，也不依赖 HTTP 服务常驻。覆盖：总览 / 诊断 / 扫描导入 / 逐项挂载 / MCP 同步 / agent 增删 / Git 全流程。

## 安装

需要 Python 3.8+（零第三方依赖，MCP server 直接实现 stdio 协议）。

```bash
git clone https://github.com/gjh66699/toolhub.git
cd toolhub
python hub.py --port 8899
```

浏览器打开 http://127.0.0.1:8899

Windows 双击 `启动ToolHub.bat` 即可。

### 中心库位置

首次启动会自动探测，规则是「`~/.agent-skills/skills`，不存在则回落到 `~/.workbuddy/skills`」。
想指定别处：

```bash
python hub.py --port 8899 --central "D:\my-skills"
```

## 接入 MCP

在各 agent 的 MCP 配置里加：

```json
{
  "mcpServers": {
    "toolhub": {
      "command": "python",
      "args": ["<toolhub目录>/mcp_server.py"]
    }
  }
}
```

重启 agent 后就能这样说：

> 帮我看看哪些 agent 缺 skill
> 我刚下了个 skill 放在 D:\下载\xxx.zip，帮我装上
> 把 playwright 这个 MCP 配置同步到所有 agent
> skill 备份一下推到 github

### 工具一览

| 类别 | 工具 |
|---|---|
| 查询 | `hub_overview` `list_agents` `list_skills` `agent_skills` `mcp_list` `git_status` |
| 诊断 | `diagnose` `scan_path` `agent_probe` |
| Skill 批量 | `import_skill` `distribute_skills` `link_agent_skills` `adopt_agent_skills` `purge_broken_links` `set_agent_skills` |
| Skill 单项 | `mount_skill` `unlink_skill` `link_skill` `adopt_skill` `remove_skill` |
| MCP | `mcp_sync` `mcp_remove` |
| Agent | `set_agents` `agent_add` `agent_remove` `agents_reset` `agent_cleanup` |
| Git | `git_init` `git_set_remote` `git_commit` `git_push` `git_pull` `git_backup` `git_ignore_broken` |

标「破坏性」的操作（`remove_skill` `mcp_remove` `agent_cleanup` 等）在描述里已注明，会移到回收区而非直接删除。

## 目录结构

```
toolhub/
├── hub.py            # 后端：扫描、诊断、修复、HTTP 服务
├── mcp_server.py     # MCP server（复用 hub.py 的函数）
├── ui/index.html     # 单文件前端（无构建步骤）
├── icons/            # agent 图标（png/svg）
├── agents.json       # 启用哪些 agent（运行时生成，不入库）
├── custom_agents.json# 手动添加的 agent（运行时生成，不入库）
├── backup/           # 操作前的自动备份（不入库）
└── logs/             # 操作日志（不入库）
```

## 支持的 agent 格式

| 配置 | agent |
|---|---|
| `mcp.json` | WorkBuddy、CodeBuddy、Cursor、Factory、CommandCode、Qoder |
| `settings.json`（混有其它配置，只改 `mcpServers`） | Qoder、Qoder CN、Qwen |
| `~/.claude.json`（在家目录根） | Claude Code |
| `mcp-config.json` | Copilot |
| `config.toml` | Codex（只读，同步会跳过并提示手改） |

插件不纳入统一管理：各家 agent 的插件依赖自己的 marketplace 与 `${PLUGIN_ROOT}` 环境变量，搬过去会失效。

## 安全说明

- 所有写操作前自动备份到 `backup/<时间戳>/`
- 删除 skill 是**移到回收区**，不是 `rm`
- 只处理链接，实体目录不碰（除非显式要求转链接）
- `.gitignore` 已排除 `agents.json`、日志、备份、截图

## 已知限制

- Codex 用 TOML，MCP 同步会自动跳过
- 部分 agent 的 `skills/` 目录整体就是中心库的 junction，无法逐项调整挂载
- 扫描以「目录含 `SKILL.md`」为判定标准（大小写不敏感）

## License

MIT
