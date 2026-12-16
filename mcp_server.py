#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Skills Manager MCP Server（零依赖，直接实现 MCP stdio 协议）

把 Skills Manager 的能力暴露成 MCP 工具，让 agent 直接管理本机的 skill / MCP / 插件。
不需要 Skills Manager 的 HTTP 服务在跑 —— 直接复用 hub.py 的函数。

配置示例（加到 agent 的 mcp 配置里）：
{
  "mcpServers": {
    "skill-manager": {
      "command": "python",
      "args": ["<本目录>/mcp_server.py"]
    }
  }
}

协议：JSON-RPC 2.0，一行一条消息，stdout 只输出协议消息，日志一律走 stderr。
"""
import io
import json
import sys
import traceback
from pathlib import Path

# Windows 下保证 stdout 是干净的 utf-8，且不被 print 污染
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", newline="\n")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace", newline="\n")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hub  # noqa: E402

# 工具 annotations 是 2025-06-18 引入的，声明旧版本会让客户端忽略它们
PROTOCOL = "2025-06-18"
SUPPORTED_PROTOCOLS = ("2025-06-18", "2024-11-05")
SERVER_INFO = {"name": "skill-manager", "version": "1.0.0"}


def log(msg):
    sys.stderr.write(f"[skill-manager-mcp] {msg}\n")
    sys.stderr.flush()


def T(name, desc, props=None, required=None):
    return {
        "name": name,
        "description": desc,
        "inputSchema": {"type": "object", "properties": props or {}, "required": required or []},
    }


TOOLS = [
    T("hub_overview",
      "查看本机 skill 管理总览：中心库有多少 skill、多少挂载点、多少个 agent、有没有问题。"
      "用户问『我的 skill 现在什么情况』『有没有问题』时先调这个。"),

    T("list_agents",
      "列出本机检测到的所有 agent（WorkBuddy / Codex / Cursor 等），含各自 skill 挂载数、"
      "MCP 配置数、是否启用。用户问『我装了哪些 agent』『哪个 agent 缺 skill』时用。",
      {"only_enabled": {"type": "boolean", "description": "只看已启用的，默认 false"}}),

    T("list_skills",
      "列出中心库里的所有 skill 名称和描述。用户问『中心库有哪些 skill』时用。",
      {"filter": {"type": "string", "description": "按名字/描述过滤，可选"}}),

    T("agent_skills",
      "查看某个 agent 具体挂了哪些 skill。用户问『Codex 现在有哪些 skill』时用。",
      {"agent": {"type": "string", "description": "agent id，如 workbuddy / codex / cursor"}},
      ["agent"]),

    T("diagnose",
      "跑一次完整体检，返回问题清单：死链、实体副本、agent 自己装的未收编 skill、MCP 配置漂移等。"
      "每条带级别和可执行的修复动作。",
      {"level": {"type": "string", "enum": ["all", "error", "warn"],
                 "description": "只看某个级别，默认 all"}}),

    T("scan_path",
      "扫描一个目录或 zip 包，找出里面的 skill（含 SKILL.md 的目录），并标出哪些还没进中心库。"
      "用户说『我下载了个 skill 帮我装上』时先调这个。",
      {"path": {"type": "string", "description": "目录路径，或 zip 文件路径"},
       "depth": {"type": "integer", "description": "扫描深度，默认 3"}},
      ["path"]),

    T("import_skill",
      "把 skill 导入中心库。传 scan_path 返回的 name 和 path。"
      "源在某个 agent 目录里时，导入后原位置会自动改成链接。",
      {"name": {"type": "string", "description": "skill 名字"},
       "path": {"type": "string", "description": "skill 目录的完整路径"},
       "agent": {"type": "string", "description": "如果是从某个 agent 目录导入的，填 agent id"}},
      ["name", "path"]),

    T("distribute_skills",
      "把中心库现有的所有 skill 补齐到所有启用的 agent（缺哪个补哪个，只建链接）。"
      "新导入 skill 之后必须调这个，否则其它 agent 用不到。"),

    T("link_agent_skills",
      "把某个 agent 目录下的实体副本批量转成指向中心库的链接（省磁盘、保证版本一致）。"
      "diagnose 报『X 有 N 个 skill 存的是实体副本』时用。",
      {"agent": {"type": "string", "description": "agent id"}}, ["agent"]),

    T("adopt_agent_skills",
      "把某个 agent 里中心库没有的 skill 收编进中心库（复制过去 + 原位改链接）。"
      "diagnose 报『X 里有 N 个 skill 不在中心库』时用。",
      {"agent": {"type": "string", "description": "agent id"}}, ["agent"]),

    T("purge_broken_links",
      "清除所有指向已不存在目录的死链。只删链接本身，不碰任何实体文件。"),

    T("set_agents",
      "设置哪些 agent 纳入管理。未启用的不再参与同步和诊断统计，但文件不会被动。",
      {"enabled": {"type": "array", "items": {"type": "string"},
                   "description": "要启用的 agent id 列表"}}, ["enabled"]),

    T("git_backup",
      "把中心库的改动提交并推送到 GitHub。用户说『备份一下』『推到 github』时用。",
      {"message": {"type": "string", "description": "提交说明，可选"}}),

    T("git_status",
      "查看备份状态：绑定的仓库、分支、最后一次提交、有没有未提交的改动。"),

    # ---------- 单项精细操作 ----------
    T("link_skill",
      "把某个 agent 下的一个实体副本 skill 转成指向中心库的链接。",
      {"agent": {"type": "string", "description": "agent id"},
       "name": {"type": "string", "description": "skill 名字"}},
      ["agent", "name"]),

    T("unlink_skill",
      "移除某个 agent 下的一个 skill 挂载（只删链接，不动中心库源）。",
      {"agent": {"type": "string", "description": "agent id"},
       "name": {"type": "string", "description": "skill 名字"}},
      ["agent", "name"]),

    T("mount_skill",
      "把中心库的某个 skill 单独挂到某个 agent（只建链接）。",
      {"agent": {"type": "string", "description": "agent id"},
       "name": {"type": "string", "description": "skill 名字"}},
      ["agent", "name"]),

    T("adopt_skill",
      "把某个 agent 里中心库没有的单个 skill 收编进中心库（复制过去 + 原位改链接）。",
      {"agent": {"type": "string", "description": "agent id"},
       "name": {"type": "string", "description": "skill 名字"}},
      ["agent", "name"]),

    T("remove_skill",
      "【破坏性】从中心库移除一个 skill：目录移到回收区（可恢复，路径见返回的 msg），"
      "同时清理所有 agent 的挂载链接避免死链，并自动本地提交。"
      "用于用户明确说『这个 skill 我不要了』。",
      {"name": {"type": "string", "description": "要移除的 skill 名字"}},
      ["name"]),

    T("set_agent_skills",
      "精确设置某个 agent 应该挂载哪些 skill：缺的补链接、多的删链接（实体目录不碰）。"
      "传全量名字列表即可，等价于 UI 里的全选/勾选后保存。",
      {"agent": {"type": "string", "description": "agent id"},
       "names": {"type": "array", "items": {"type": "string"},
                 "description": "要挂载的 skill 名字全量列表"}},
      ["agent", "names"]),

    # ---------- MCP 配置 ----------
    T("mcp_list",
      "列出所有 MCP server 及它们分布在哪些 agent、配置是否一致。"
      "用户问『MCP 配置有没有重复』『哪个 agent 缺某个 MCP』时用。"),

    T("mcp_sync",
      "把某个 MCP server 的配置同步到其它 agent（只处理 JSON 配置，TOML 的会跳过并说明）。",
      {"server": {"type": "string", "description": "MCP server 名字"},
       "targets": {"type": "array", "items": {"type": "string"},
                   "description": "目标 agent id 列表"}},
      ["server", "targets"]),

    T("mcp_remove",
      "【破坏性】从某个 agent 的配置里删除一个 MCP server（写前自动备份）。",
      {"agent": {"type": "string", "description": "agent id"},
       "server": {"type": "string", "description": "MCP server 名字"}},
      ["agent", "server"]),

    # ---------- Agent 管理 ----------
    T("agent_probe",
      "探测一个目录是否像 agent 目录，返回 skills 路径、skill 数量、MCP 配置、插件目录。"
      "添加自定义 agent 前先调这个确认。",
      {"root": {"type": "string", "description": "要探测的目录路径"}},
      ["root"]),

    T("agent_add",
      "手动添加一个自动探测不到的 agent（装在 ~ 之外，或目录名不以 . 开头）。",
      {"label": {"type": "string", "description": "显示名称"},
       "root": {"type": "string", "description": "agent 根目录路径"}},
      ["label", "root"]),

    T("agent_remove",
      "【破坏性】把手动添加的 agent 从列表移除（只删登记配置，磁盘文件不动）。",
      {"agent": {"type": "string", "description": "agent id"}},
      ["agent"]),

    T("agents_reset",
      "【破坏性】把 agent 启用状态重置为全部启用。"),

    T("agent_cleanup",
      "【破坏性】停用某个 agent 并清理它的 MCP 配置。谨慎使用。",
      {"agent": {"type": "string", "description": "agent id"}},
      ["agent"]),

    # ---------- Git ----------
    T("git_init",
      "把中心库初始化为 git 仓库并绑定远程地址。",
      {"remote": {"type": "string", "description": "GitHub 仓库地址（https 或 git@）"}},
      ["remote"]),

    T("git_set_remote",
      "更换中心库绑定的远程仓库地址。",
      {"remote": {"type": "string", "description": "新的远程地址"}},
      ["remote"]),

    T("git_pull",
      "从 GitHub 拉取最新改动到本地中心库。"),

    T("git_ignore_broken",
      "清理 git 里残留的死链记录（文件已不在磁盘上）。"),
]

# ---------------------------------------------------------------- 工具行为标注
# MCP 规范要求工具声明 annotations，OpenAI 插件目录也强制要求
# readOnlyHint / destructiveHint / openWorldHint 显式取值。
# 关键作用：让调用方知道哪些工具会改磁盘、哪些只是查询 —— 破坏性操作不该被随手调用。
# 格式：name -> (readOnly, destructive, idempotent, openWorld)
_TOOL_ANN = {
    # ---- 纯查询：不改任何东西 ----
    "hub_overview":        (True,  False, True,  False),
    "list_agents":         (True,  False, True,  False),
    "list_skills":         (True,  False, True,  False),
    "agent_skills":        (True,  False, True,  False),
    "diagnose":            (True,  False, True,  False),
    "scan_path":           (True,  False, True,  False),
    "mcp_list":            (True,  False, True,  False),
    "agent_probe":         (True,  False, True,  False),
    "git_status":          (True,  False, True,  False),

    # ---- 新增/补齐：只往空位放东西，幂等 ----
    "import_skill":        (False, False, False, False),
    "mount_skill":         (False, False, True,  False),
    "link_skill":          (False, False, True,  False),
    "distribute_skills":   (False, False, True,  False),
    "mcp_sync":            (False, False, True,  False),
    "agent_add":           (False, False, True,  False),

    # ---- 破坏性：删链接、删配置、改结构，执行前要确认 ----
    "unlink_skill":        (False, True,  True,  False),
    "link_agent_skills":   (False, True,  True,  False),
    "adopt_skill":         (False, True,  False, False),
    "adopt_agent_skills":  (False, True,  False, False),
    "purge_broken_links":  (False, True,  True,  False),
    "remove_skill":        (False, True,  True,  False),
    "set_agent_skills":    (False, True,  True,  False),
    "set_agents":          (False, True,  True,  False),
    "mcp_remove":          (False, True,  True,  False),
    "agent_remove":        (False, True,  True,  False),
    "agents_reset":        (False, True,  True,  False),
    "agent_cleanup":       (False, True,  True,  False),
    "git_ignore_broken":   (False, True,  True,  False),

    # ---- 涉及网络：会跟 GitHub 通信 ----
    "git_backup":          (False, False, False, True),
    "git_init":            (False, False, False, True),
    "git_set_remote":      (False, False, False, True),
    "git_pull":            (False, False, False, True),
}

for _t in TOOLS:
    _a = _TOOL_ANN.get(_t["name"])
    if _a:
        _ro, _de, _idem, _ow = _a
        _t["annotations"] = {
            "readOnlyHint": _ro,
            "destructiveHint": _de,
            "idempotentHint": _idem,
            "openWorldHint": _ow,
        }



# ---------------------------- 具体实现 ----------------------------

def do_overview(_):
    s = hub.scan()
    st = s["stats"]
    return {
        "中心库": {"路径": s["central"]["dir"], "skill 数": st["central_skills"]},
        "agent": {"检测到": st["agents"], "已启用": st.get("agents_enabled")},
        "挂载点": st["mounts"],
        "问题": {"错误": st["issues_error"], "警告": st["issues_warn"], "提示": st["issues_info"]},
        "其他": {"实体副本": st["copies"], "死链": st["broken"],
                 "MCP server": st["mcp_servers"], "插件": st["plugins"]},
        "说明": [n["title"] for n in s.get("notes", [])],
    }


def do_agents(a):
    s = hub.scan()
    rows = []
    for ag in s["agents"]:
        if a.get("only_enabled") and not ag["enabled"]:
            continue
        rows.append({"id": ag["id"], "名称": ag["label"], "启用": ag["enabled"],
                     "skill 数": ag["skill_count"], "MCP": ag["mcp_count"],
                     "插件": ag["plugin_count"], "路径": ag["root"]})
    rows.sort(key=lambda r: (-int(r["启用"]), -r["skill 数"]))
    return {"总数": len(rows), "agent": rows}


def do_skills(a):
    s = hub.scan()
    f = (a.get("filter") or "").lower()
    rows = [{"name": c["name"], "描述": (c["description"] or "")[:100]}
            for c in s["central"]["skills"]
            if not f or f in c["name"].lower() or f in (c["description"] or "").lower()]
    return {"总数": len(rows), "skill": rows}


def do_agent_skills(a):
    aid = a["agent"]
    s = hub.scan()
    ms = [m for m in s["mounts"] if m["agent"] == aid]
    if not ms:
        return {"error": f"没有找到 agent: {aid}",
                "可用 agent": [x["id"] for x in s["agents"]]}
    return {"agent": aid, "数量": len(ms),
            "skill": [{"name": m["name"], "类型": m["kind"],
                       "目标": m.get("target") or ""}
                      for m in sorted(ms, key=lambda x: x["name"])]}


def do_diagnose(a):
    s = hub.scan()
    lv = a.get("level") or "all"
    items = [i for i in s["issues"] if lv == "all" or i["level"] == lv]
    out = []
    for i in items:
        d = {"级别": i["level"], "类型": i["kind"], "问题": i["title"], "说明": i["detail"]}
        if i.get("names"):
            d["涉及 skill"] = i["names"][:30]
        if i.get("agent"):
            d["agent"] = i["agent"]
        if i.get("fix"):
            d["可修复"] = i["fix"]["action"]
            d["修复参数"] = i["fix"]["payload"]
        out.append(d)
    return {"问题数": len(out), "问题": out,
            "说明": [{"标题": n["title"], "详情": n["detail"]} for n in s.get("notes", [])]}


def do_scan(a):
    found, err = hub.scan_skills_under(Path(a["path"]), max_depth=int(a.get("depth") or 3))
    if err:
        return {"ok": False, "error": err}
    return {"ok": True, "找到": len(found),
            "未收录": sum(1 for f in found if not f["in_central"]),
            "skill": [{"name": f["name"], "path": f["path"], "在中心库": f["in_central"],
                       "来源": f["agent"] or ("压缩包" if f["from_zip"] else "外部目录"),
                       "大小": f["size_text"]} for f in found]}


def do_import(a):
    item = {"name": a["name"], "path": a["path"], "agent": a.get("agent")}
    ok, msg = hub.act_skill_import({"items": [item]})
    return {"ok": ok, "msg": msg,
            "下一步": "调 distribute_skills 让所有 agent 都能用" if ok else None}


def do_distribute(_):
    ok, msg = hub.act_skill_distribute({})
    return {"ok": ok, "msg": msg}


def do_link(a):
    ok, msg = hub.act_skill_link_agent({"agent": a["agent"]})
    return {"ok": ok, "msg": msg}


def do_adopt(a):
    ok, msg = hub.act_skill_adopt_agent({"agent": a["agent"]})
    return {"ok": ok, "msg": msg}


def do_purge(_):
    ok, msg = hub.act_skill_purge_broken({})
    return {"ok": ok, "msg": msg}


def do_set_agents(a):
    ok, msg = hub.act_set_agents({"enabled": a["enabled"]})
    return {"ok": ok, "msg": msg}


def do_git_backup(a):
    c_ok, c_msg = hub.act_git_commit({"message": a.get("message") or ""})
    p_ok, p_msg = hub.act_git_push({})
    return {"提交": {"ok": c_ok, "msg": c_msg}, "推送": {"ok": p_ok, "msg": p_msg}}


def do_git_status(_):
    g = hub.git_state()
    return {"是否仓库": g["is_repo"], "远程": g["remote"], "分支": g["branch"],
            "提交数": g["commit_count"], "最后一次": g.get("last"),
            "待提交": len(g["dirty"]) + len(g["untracked"]) + len(g["staged"]),
            "变更": (g["dirty"] + g["untracked"] + g["staged"])[:20]}


def do_link_skill(a):
    ok, msg = hub.act_skill_link({"agent": a["agent"], "name": a["name"]})
    return {"ok": ok, "msg": msg}


def do_unlink_skill(a):
    ok, msg = hub.act_skill_unlink({"agent": a["agent"], "name": a["name"]})
    return {"ok": ok, "msg": msg}


def do_mount_skill(a):
    ok, msg = hub.act_skill_mount({"agent": a["agent"], "name": a["name"]})
    return {"ok": ok, "msg": msg}


def do_adopt_skill(a):
    ok, msg = hub.act_skill_adopt({"agent": a["agent"], "name": a["name"]})
    return {"ok": ok, "msg": msg}


def do_remove_skill(a):
    ok, msg = hub.act_skill_remove({"name": a["name"]})
    return {"ok": ok, "msg": msg,
            "提示": "目录在回收区，需要时可重新导入" if ok else None}


def do_set_agent_skills(a):
    ok, msg = hub.act_skill_set_agent({"agent": a["agent"], "names": a["names"]})
    return {"ok": ok, "msg": msg}


def do_mcp_list(_):
    s = hub.scan()
    out = []
    for srv, per in sorted(s["mcp"].items(), key=lambda x: -len(x[1])):
        cfgs = {ag: e[0]["cfg"] for ag, e in per.items()}
        uniq = {json.dumps(c, sort_keys=True, ensure_ascii=False) for c in cfgs.values()}
        out.append({"server": srv, "agent 数": len(per), "分布": sorted(per.keys()),
                    "配置一致": len(uniq) == 1, "配置版本数": len(uniq)})
    return {"server 总数": len(out), "server": out}


def do_mcp_sync(a):
    ok, msg = hub.act_mcp_sync({"server": a["server"], "targets": a["targets"]})
    return {"ok": ok, "msg": msg}


def do_mcp_remove(a):
    ok, msg = hub.act_mcp_remove({"agent": a["agent"], "server": a["server"]})
    return {"ok": ok, "msg": msg}


def do_agent_probe(a):
    ok, msg = hub.act_agent_probe({"root": a["root"]})
    return {"ok": ok, "探测结果": json.loads(msg) if ok else msg}


def do_agent_add(a):
    ok, msg = hub.act_agent_add({"label": a["label"], "root": a["root"]})
    return {"ok": ok, "msg": msg}


def do_agent_remove(a):
    ok, msg = hub.act_agent_remove({"agent": a["agent"]})
    return {"ok": ok, "msg": msg}


def do_agents_reset(_):
    ok, msg = hub.act_agents_reset({})
    return {"ok": ok, "msg": msg}


def do_agent_cleanup(a):
    ok, msg = hub.act_agent_cleanup({"agent": a["agent"]})
    return {"ok": ok, "msg": msg}


def do_git_init(a):
    ok, msg = hub.act_git_init({"remote": a["remote"]})
    return {"ok": ok, "msg": msg}


def do_git_set_remote(a):
    ok, msg = hub.act_git_set_remote({"remote": a["remote"]})
    return {"ok": ok, "msg": msg}


def do_git_pull(_):
    ok, msg = hub.act_git_pull({})
    return {"ok": ok, "msg": msg}


def do_git_ignore_broken(_):
    ok, msg = hub.act_git_ignore_broken({})
    return {"ok": ok, "msg": msg}


HANDLERS = {
    "hub_overview": do_overview, "list_agents": do_agents, "list_skills": do_skills,
    "agent_skills": do_agent_skills, "diagnose": do_diagnose, "scan_path": do_scan,
    "import_skill": do_import, "distribute_skills": do_distribute,
    "link_agent_skills": do_link, "adopt_agent_skills": do_adopt,
    "purge_broken_links": do_purge, "set_agents": do_set_agents,
    "git_backup": do_git_backup, "git_status": do_git_status,
    # 单项精细操作
    "link_skill": do_link_skill, "unlink_skill": do_unlink_skill,
    "mount_skill": do_mount_skill, "adopt_skill": do_adopt_skill,
    "remove_skill": do_remove_skill, "set_agent_skills": do_set_agent_skills,
    # MCP 配置
    "mcp_list": do_mcp_list, "mcp_sync": do_mcp_sync, "mcp_remove": do_mcp_remove,
    # Agent 管理
    "agent_probe": do_agent_probe, "agent_add": do_agent_add,
    "agent_remove": do_agent_remove, "agents_reset": do_agents_reset,
    "agent_cleanup": do_agent_cleanup,
    # Git
    "git_init": do_git_init, "git_set_remote": do_git_set_remote,
    "git_pull": do_git_pull, "git_ignore_broken": do_git_ignore_broken,
}


# ---------------------------- 协议处理 ----------------------------

def handle(msg):
    method = msg.get("method")
    mid = msg.get("id")

    if method == "initialize":
        # 按 MCP 规范协商：客户端要的版本支持就用它，否则回落到我们支持的最高版本
        requested = (msg.get("params") or {}).get("protocolVersion")
        agreed = requested if requested in SUPPORTED_PROTOCOLS else PROTOCOL
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": agreed,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        }}

    if method in ("notifications/initialized", "initialized"):
        return None

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}

    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        fn = HANDLERS.get(name)
        if not fn:
            return {"jsonrpc": "2.0", "id": mid,
                    "error": {"code": -32601, "message": f"未知工具: {name}"}}
        try:
            data = fn(args)
            # 写操作成功后自动提交（后台推送）
            if isinstance(data, dict) and data.get("ok") and name in hub.WRITE_ACTIONS:
                try:
                    hub.auto_backup(str(data.get("msg", ""))[:60])
                except Exception:
                    pass
            text = json.dumps(data, ensure_ascii=False, indent=2)
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": text}],
                "isError": bool(isinstance(data, dict) and data.get("ok") is False),
            }}
        except Exception as e:
            hub.log(f"MCP {name} 失败: {e}\n{traceback.format_exc()}")
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text",
                             "text": json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"},
                                                ensure_ascii=False)}],
                "isError": True,
            }}

    if method in ("ping",):
        return {"jsonrpc": "2.0", "id": mid, "result": {}}

    return {"jsonrpc": "2.0", "id": mid,
            "error": {"code": -32601, "message": f"未支持的方法: {method}"}}


def main():
    for d in (hub.BACKUP_DIR, hub.LOG_DIR, hub.TMP_DIR):
        d.mkdir(parents=True, exist_ok=True)
    log("已启动，等待请求")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            log(f"收到非法 JSON: {line[:120]}")
            continue
        try:
            resp = handle(msg)
        except Exception as e:
            log(f"处理异常: {e}")
            resp = {"jsonrpc": "2.0", "id": msg.get("id"),
                    "error": {"code": -32603, "message": str(e)}}
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
