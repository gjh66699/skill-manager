#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查各执行框架的技能加载行为（只读，不启动任何模型）。

这个脚本回答三个问题：
1. 每个 agent 的 skills 目录里实际能看到多少技能、怎么挂的（junction / copy / 整目录链接）；
2. 框架的配置文件里有没有「按技能开关」的机制，还是只能靠目录内容；
3. Project Skill Profile 在这个 agent 上到底生不生效。

不启动模型、不读会话内容、不改任何文件。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog  # noqa: E402
import hub  # noqa: E402

FOCUS = ("antigravity", "codex", "workbuddy", "workbuddy-ai", "dsh")

# 框架配置文件里可能出现的「技能加载」相关键。只做字面匹配，不解释语义。
SKILL_KEYS = ("skill", "skills", "skill_dir", "skills_dir", "skill_path", "enabled_skills")


def _config_skill_lines(path: Path) -> list[str]:
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        low = line.lower()
        if any(k in low for k in SKILL_KEYS):
            out.append(line.strip()[:140])
    return out


def inspect(aid: str) -> dict:
    a = next((x for x in hub.discover_agents() if x["id"] == aid), None)
    if a is None:
        return {"agent": aid, "found": False}
    sd = a.get("skills_dir")
    p = Path(sd) if sd else None
    row = {"agent": aid, "found": True, "label": a.get("label"),
           "root": a.get("root"), "skills_dir": sd}
    if not p or not p.is_dir():
        row["error"] = "skills 目录不存在"
        return row

    try:
        entries = [e for e in p.iterdir() if e.is_dir() and not e.name.startswith(".")]
    except OSError as e:
        row["error"] = f"读取 skills 目录失败: {e}"
        return row

    kinds: dict[str, int] = {}
    for e in entries:
        k, _ = hub.link_kind(e)
        kinds[k] = kinds.get(k, 0) + 1
    try:
        whole = hub._is_whole_linked(p)
    except Exception:
        whole = False

    row.update({
        "visible_skills": len(entries),
        "link_kinds": kinds,
        "whole_dir_linked": whole,
        "mcp_files": [f for f, _ in (a.get("mcp_files") or [])],
    })

    # 配置里有没有按技能控制的机制
    cfg_lines = []
    for fp, _fmt in (a.get("mcp_files") or []):
        cfg_lines += _config_skill_lines(Path(fp))
    # 额外看几个已知的框架配置文件
    for extra in (Path(a["root"]) / "settings.yaml", Path(a["root"]) / "config.toml",
                  Path(a["root"]) / "skills.json"):
        if extra.is_file() and str(extra) not in [f for f, _ in (a.get("mcp_files") or [])]:
            cfg_lines += _config_skill_lines(extra)
    row["config_skill_lines"] = cfg_lines[:10]
    row["has_per_skill_switch"] = any(
        any(k in l.lower() for k in ("enabled", "disabled", "allow", "deny", "list"))
        for l in cfg_lines)

    # profile 在这个 agent 上生不生效
    row["profile_enforceable"] = not whole
    row["profile_note"] = (
        "整目录链接：无法按技能排除，profile 不生效"
        if whole else
        "逐个 junction：可以用 set_agent_skills 摘掉 profile 之外的技能")
    return row


def main(argv: list[str]) -> int:
    targets = [a for a in argv[1:] if not a.startswith("-")] or list(FOCUS)
    rows = [inspect(a) for a in targets]
    out = {
        "checked": targets,
        "agents": rows,
        "conclusion": {
            "profile_mechanism": "logical-only",
            "explanation": "Project Skill Profile 不改动任何 agent 的 skills 目录。"
                           "所有 agent 当前都能看到中心库的全部技能。",
        },
        "limits": [
            "只做静态检查：看目录内容、挂载方式、配置文件里的技能相关键。",
            "没有启动任何模型，因此不能证明框架运行时是否把全部 SKILL.md 注入上下文。",
            "要确认运行时行为，需要在对应框架里实测一次 token 用量或上下文内容。",
        ],
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
