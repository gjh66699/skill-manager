# MCP 配置通用指南

给市面上各类 AI agent 配置 MCP server 时，**文件位置、语法、字段名全都不一样**。
这份文档按「格式族」归类，给你可以直接照抄的写法。

> 本文以配置 `skill-manager` 为例，换别的 server 只改名字和命令。

## 先确认两个值

```bash
where python     # Windows：Python 绝对路径
which python     # macOS / Linux

# mcp_server.py 的绝对路径 = 本仓库克隆位置
```

下文用 `C:\Python313\python.exe` 和 `D:\skill-manager\mcp_server.py` 占位，**换成你自己的**。

---

# 格式族 A · 标准 JSON（最常见）

**顶层键** `mcpServers`，**启动命令** `command` + `args`。

```json
{
  "mcpServers": {
    "skill-manager": {
      "type": "stdio",
      "command": "C:\\Python313\\python.exe",
      "args": ["D:\\skill-manager\\mcp_server.py"]
    }
  }
}
```

要点：

- `type` 可以省略（默认 stdio）
- Windows 路径的反斜杠在 JSON 里要写成 `\\`
- 文件里已有别的 server 就**合并**，不要覆盖整个文件

| Agent | 文件 |
|---|---|
| WorkBuddy | `~/.workbuddy/mcp.json` |
| WorkBuddy AI | `~/.workbuddy-ai/mcp.json` |
| CodeBuddy | `~/.codebuddy/mcp.json` |
| CommandCode | `~/.commandcode/mcp.json` |
| Factory | `~/.factory/mcp.json` |
| Cursor | `~/.cursor/mcp.json` |
| Junie (JetBrains) | `~/.junie/mcp/*.json` |
| Kiro | `~/.kiro/settings/mcp.json` |
| Amp | `~/.config/amp/settings.json` |
| **Claude Desktop** | Win: `%APPDATA%\Claude\claude_desktop_config.json`<br>mac: `~/Library/Application Support/Claude/claude_desktop_config.json` |
| **Windsurf** | `~/.codeium/windsurf/mcp_config.json` |
| **Cline**（VS Code 扩展） | Win: `%APPDATA%\Code\User\globalStorage\saoudrizwan.claude-dev\settings\cline_mcp_settings.json` |
| **Roo Code**（VS Code 扩展） | Win: `%APPDATA%\Code\User\globalStorage\rooveterinaryinc.roo-cline\settings\mcp_settings.json` |
| **VS Code Copilot** | 工作区 `.vscode/mcp.json`，或用户设置里 `mcp.servers` |
| **Antigravity**（Google） | Win: `%APPDATA%\antigravity\User\mcp.json`<br>mac: `~/Library/Application Support/antigravity/User/mcp.json` |

> Cline / Roo / Windsurf 也可以直接在应用内的 MCP 设置界面里添加，不用手改文件。

---

# 格式族 B · 混在 settings.json 里

**语法和 A 完全一样**，但这个文件里还塞着 model、providers、security 等其它配置。

```json
{
  "model": "claude-sonnet-4",
  "providers": { "...": "..." },
  "mcpServers": {
    "skill-manager": {
      "type": "stdio",
      "command": "C:\\Python313\\python.exe",
      "args": ["D:\\skill-manager\\mcp_server.py"]
    }
  },
  "security": { "...": "..." }
}
```

要点：

- **只往 `mcpServers` 里加一项**，其它键一个字都别动
- 改前备份；JSON 不允许尾逗号
- 验证：`python -m json.tool <文件>`

| Agent | 文件 |
|---|---|
| Qoder | `~/.qoder/settings.json` |
| Qoder CN | `~/.qoder-cn/settings.json` |
| Qwen Code | `~/.qwen/settings.json` |
| Gemini CLI | `~/.gemini/settings.json`（也可能在 `~/.gemini/config/mcp_config.json`） |
| **Zed** | `~/.config/zed/settings.json` —— **键名是 `context_servers`**，不是 `mcpServers` |

Zed 的写法：

```json
{
  "context_servers": {
    "skill-manager": {
      "command": {
        "path": "C:\\Python313\\python.exe",
        "args": ["D:\\skill-manager\\mcp_server.py"]
      }
    }
  }
}
```

---

# 格式族 C · JSONC（带注释）

**语法接近 A，但允许注释和尾逗号**，字段名也可能不同。

### OpenCode

文件：`~/.config/opencode/opencode.jsonc`

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "skill-manager": {
      "type": "local",                        // local = 本地进程，remote = 远程
      "command": ["C:\\Python313\\python.exe", "D:\\skill-manager\\mcp_server.py"],
      "environment": { "KEY": "value" },      // 注意不是 env
      "enabled": true
    }
  }
}
```

三个差异要记住：

1. `type` 用 **`local` / `remote`**，不是 `stdio` / `http`
2. `command` 是**数组**，第一个元素是程序、其余是参数（没有独立的 `args`）
3. 环境变量字段叫 **`environment`**，不是 `env`

远程 server：

```jsonc
"my-remote": { "type": "remote", "url": "https://example.com/mcp", "enabled": true }
```

---

# 格式族 D · TOML

表名是小写下划线的 `mcp_servers`，语法和 JSON 完全不同。

文件：`~/.codex/config.toml`

```toml
[mcp_servers.skill-manager]
command = 'C:\Python313\python.exe'
args = ['D:\skill-manager\mcp_server.py']
```

要点：

- TOML 用**单引号**，反斜杠**不用转义**
- `env_vars` 和 JSON 的 `env` **不是一个东西**：
  - `env_vars` = 允许透传的系统环境变量**名单**（值来自系统环境）
  - 要写具体值，用子表：

```toml
[mcp_servers.skill-manager.env]
MY_TOKEN = "abc123"
```

- 支持 `startup_timeout_sec = 120`、`enabled = false` 等独有字段
- **TOML 写错会让 agent 直接启动失败**，改前备份，改后验证：

```bash
python -c "import tomllib;tomllib.load(open(r'C:\Users\你\.codex\config.toml','rb'))"
```

| Agent | 文件 | 说明 |
|---|---|---|
| Codex | `~/.codex/config.toml` | 支持完整 |
| StepCode | `~/.stepcode/config.toml` | 取决于版本，不生效说明该版本不支持 MCP |

---

# 格式族 E · YAML

文件：`~/.config/goose/config.yaml`

```yaml
extensions:
  skill-manager:
    type: stdio
    cmd: C:\Python313\python.exe
    args:
      - D:\skill-manager\mcp_server.py
    enabled: true
```

要点：Goose 的键是 `extensions`，程序字段叫 `cmd`。也支持在应用内的 Extensions 面板添加。

---

# 格式族 F · 特殊位置

| Agent | 文件 | 特殊之处 |
|---|---|---|
| **Claude Code** | `~/.claude.json` | 在 **home 根目录**，不在 `~/.claude/` 里。文件通常很大（含项目历史），改前务必备份 |
| **Copilot** | `~/.copilot/mcp-config.json` | `type` 用 `local`/`http`；**`tools` 字段必填**，不写不加载 |
| **Gemini CLI** | `~/.gemini/settings.json` | 也可能读 `~/.gemini/config/mcp_config.json` |

### Claude Code

```json
{
  "mcpServers": {
    "skill-manager": {
      "type": "stdio",
      "command": "C:\\Python313\\python.exe",
      "args": ["D:\\skill-manager\\mcp_server.py"]
    }
  }
}
```

也可以用命令：`claude mcp add skill-manager -- python D:\skill-manager\mcp_server.py`

### Copilot

```json
{
  "mcpServers": {
    "skill-manager": {
      "type": "local",
      "command": "C:\\Python313\\python.exe",
      "args": ["D:\\skill-manager\\mcp_server.py"],
      "tools": ["*"]
    }
  }
}
```

- `type` 必须是 `"local"` 或 `"http"`，**没有 stdio 这个值**
- `tools: ["*"]` 开放全部工具；也可以写具体名单来限制权限
- 远程：`{"type": "http", "url": "...", "tools": ["*"]}`

---

# 完整对照表

| Agent | 文件 | 顶层键 | type 值 | 特殊 |
|---|---|---|---|---|
| WorkBuddy | `~/.workbuddy/mcp.json` | `mcpServers` | `stdio` | — |
| WorkBuddy AI | `~/.workbuddy-ai/mcp.json` | `mcpServers` | `stdio` | — |
| CodeBuddy | `~/.codebuddy/mcp.json` | `mcpServers` | `stdio` | — |
| CommandCode | `~/.commandcode/mcp.json` | `mcpServers` | `stdio` | — |
| Factory | `~/.factory/mcp.json` | `mcpServers` | `stdio` | — |
| Cursor | `~/.cursor/mcp.json` | `mcpServers` | `stdio` | — |
| Junie | `~/.junie/mcp/*.json` | `mcpServers` | `stdio` | — |
| Kiro | `~/.kiro/settings/mcp.json` | `mcpServers` | `stdio` | — |
| Amp | `~/.config/amp/settings.json` | `mcpServers` | `stdio` | — |
| Claude Desktop | `%APPDATA%\Claude\claude_desktop_config.json` | `mcpServers` | `stdio` | 位置随系统 |
| Windsurf | `~/.codeium/windsurf/mcp_config.json` | `mcpServers` | `stdio` | — |
| Cline | VS Code globalStorage | `mcpServers` | `stdio` | 扩展目录 |
| Roo Code | VS Code globalStorage | `mcpServers` | `stdio` | 扩展目录 |
| VS Code Copilot | `.vscode/mcp.json` | `servers` | `stdio` | 工作区级 |
| Qoder | `~/.qoder/settings.json` | `mcpServers` | `stdio` | 混在其它配置 |
| Qoder CN | `~/.qoder-cn/settings.json` | `mcpServers` | `stdio` | 混在其它配置 |
| Qwen Code | `~/.qwen/settings.json` | `mcpServers` | `stdio` | 混在其它配置 |
| Gemini CLI | `~/.gemini/settings.json` | `mcpServers` | `stdio` | 两个位置 |
| **Zed** | `~/.config/zed/settings.json` | **`context_servers`** | 无 | 嵌套 command |
| **OpenCode** | `~/.config/opencode/opencode.jsonc` | **`mcp`** | **`local`/`remote`** | **command 是数组**，`environment` |
| **Copilot** | `~/.copilot/mcp-config.json` | `mcpServers` | **`local`/`http`** | **`tools` 必填** |
| **Claude Code** | `~/.claude.json` | `mcpServers` | `stdio` | 在 home 根目录 |
| **Codex** | `~/.codex/config.toml` | **`mcp_servers`** | 无 | **TOML** |
| **Goose** | `~/.config/goose/config.yaml` | **`extensions`** | `stdio` | **YAML**，字段叫 `cmd` |
| StepCode | `~/.stepcode/config.toml` | `mcp_servers` | 无 | TOML，看版本 |

---

# skill-manager 怎么处理这些差异

**不需要你手工登记。** 探测逻辑按**内容**识别，不依赖文件名：

1. 扫描目录里的 `.json` / `.jsonc` / `.toml` / `.yaml` 文件
2. 检查是否含 MCP 顶层键（`mcpServers` / `mcp_servers` / `mcp` / `context_servers` / `extensions` / `servers`）
3. 检查条目里是否有 `command` / `url` / `type` 之类的字段

所以：

- 改名、换位置、新增 agent —— 只要配置放在它自己的目录下，**自动就能认出来**
- JSONC 的注释会自动剥离，尾逗号自动处理
- `command` 是数组的会被拆成命令 + 参数
- `type: local/remote` 会归一成 stdio/http
- `environment` / `env` / `envs` 都认

**识别不到的情况**：配置不在 `~/.xxx` 布局下（比如 VS Code 扩展的 globalStorage）。
这时用面板 Agent 弹窗的「+ 添加」，填根目录即可。

**MCP 同步的边界**：

| 目标格式 | 能否自动写 | 说明 |
|---|---|---|
| JSON / JSONC | ✅ | 只改 MCP 那个键，其余配置一个字不动 |
| Copilot 风格 | ✅ | 自动加 `type: "local"` 和必填的 `tools: ["*"]` |
| TOML（Codex） | ✅ | 追加 `[mcp_servers.x]` 块，写前用 tomllib 校验整个文件 |
| YAML（Goose） | ❌ | 层级缩进差异大，跳过并提示手改 |

写 TOML 时会先备份原文件，再用 `tomllib` 解析一遍确认没写坏，才真正落盘。

---

# 常见问题

**配好了但 agent 里看不到工具？**
MCP 配置是**启动时读取**的，必须**完全退出再打开**那个 agent，刷新页面没用。

**提示找不到 python？**
用绝对路径。Windows 用 `where python` 查；有多个版本时选想要的那个。

**提示 No module named ...？**
`mcp_server.py` 是零依赖的（只用标准库）。报缺模块说明用的不是这个脚本，或 Python 环境不对。

**同一个 server 要在多个 agent 各配一份？**
架构必然 —— 每个 agent 独立进程、各读各的配置，没有全局注册表。
用面板 **MCP 页 → 同步到其它 agent**，一次写进所有兼容的 agent。

**怎么确认配好了？**
重启 agent 后问它：「列一下我现在有哪些 agent」—— 能列出 24 个就说明 toolhub 的工具已加载。

---

# 参考

- MCP 官方客户端列表：https://modelcontextprotocol.io/clients
- 客户端大全：https://github.com/punkpeye/awesome-mcp-clients
- 各 agent 的官方文档（MCP 支持情况以官方为准，本文可能滞后）
