#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Skills Manager 只读 MCP 适配器（渐进式加载版）

用途：给 Orca 的协调者 / Worker 一个**只能读**的技能接口。
暴露 L1 发现、L2 读指令、L3 读资源和只读治理工具；所有写操作一律不注册。

与 E:\\AgentWorkspace\\Orca\\Setup\\toolhub-readonly.py 的区别：
- 那份是 Orca 环境里已验收的 4 工具白名单，属于 Orca 配置，不在这里改。
- 这份多暴露了渐进式加载的读取工具（L2/L3）和只读治理查询，
  协调者才能真正按需加载技能，而不是只看到名字列表。
- 两者互不影响；要用哪份由 MCP 配置决定。

配置示例：
{
  "mcpServers": {
    "skill-manager-readonly": {
      "command": "python",
      "args": ["D:/devtool-hub/mcp_readonly.py"]
    }
  }
}
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import mcp_server as upstream  # noqa: E402

# 只读白名单：发现 + 加载 + 读取类治理工具，一个写工具都不放
ALLOW = frozenset({
    # 总览与挂载
    "hub_overview", "list_agents", "agent_skills", "list_skills",
    # L1 发现
    "search_skills", "get_skill_metadata", "list_categories",
    # L2 / L3 按需加载
    "get_skill_instructions", "list_skill_resources", "read_skill_resource",
    # 只读治理
    "validate_skill", "detect_duplicates", "check_dependencies", "check_compatibility",
    # 项目技能配置（只读部分）
    "list_projects", "get_project_profile", "export_project_profile",
    "recommend_skills_for_project",
})

_missing = ALLOW - set(upstream.HANDLERS)
if _missing:
    raise RuntimeError(f"Skills Manager 版本变化，缺少已批准的工具: {sorted(_missing)}")

# 只放「既有白名单、又明确标注 readOnlyHint」的工具。
# 标注缺失或为 false 一律剔除 —— 宁可少暴露，不可误开放。
upstream.TOOLS = [
    t for t in upstream.TOOLS
    if t.get("name") in ALLOW and t.get("annotations", {}).get("readOnlyHint") is True
]

_dropped = ALLOW - {t["name"] for t in upstream.TOOLS}
if _dropped:
    raise RuntimeError(f"这些工具未标注为只读，已拒绝暴露: {sorted(_dropped)}")

# 写操作集合里绝不能出现白名单工具
if set(upstream.hub.WRITE_ACTIONS) & ALLOW:
    raise RuntimeError("Skills Manager 版本变化：只读工具被标记为写操作")

upstream.HANDLERS = {k: upstream.HANDLERS[k] for k in ALLOW}
upstream.SERVER_INFO = {"name": "skill-manager-readonly", "version": upstream.SERVER_INFO["version"]}

if hasattr(sys.stdout, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")

upstream.main()
