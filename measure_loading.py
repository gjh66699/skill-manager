#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""测量渐进式加载的实际开销，区分字符数 / UTF-8 字节数 / 估算 Token。

为什么需要三种口径：
- 字符数：中文 1 个字算 1，英文 1 个字母算 1，不能直接比较；
- UTF-8 字节数：中文占 3 字节，英文占 1 字节，是网络传输和文件体积口径；
- Token 数：模型实际计费口径。**本机没有 tokenizer，所以只能给估算区间**，
  不把估算值当成真实 Token 数。

估算规则（粗略，仅用于判断量级）：
- ASCII 文本约 4 字符 / Token；
- 中文约 1 字符 / Token（常见 BPE 对单个汉字切 1~2 个 token，取 1.5 估算区间）；
- 标点与换行各算 1 字符 / Token 左右。

用法：
    python measure_loading.py
    python measure_loading.py --skill saot-research-preflight
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog  # noqa: E402

# 每一步的说明，测量的是「这一步返回给模型的文本」
FLOW = [
    ("L1 发现", "search_skills", {"query": "上下文管理 多智能体", "limit": 3}),
    ("L1 详情", "get_skill_metadata", None),
    ("L2 指令(首段)", "get_skill_instructions", {"max_chars": 1500}),
    ("L2 指令(续读)", "get_skill_instructions", {"offset": 1500, "max_chars": 1500}),
    ("L3 资源索引", "list_skill_resources", None),
    ("L3 资源读取", "read_skill_resource", None),
]


def _stats(text: str) -> dict:
    chars = len(text)
    utf8 = len(text.encode("utf-8"))
    ascii_n = sum(1 for c in text if ord(c) < 128)
    cjk_n = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    other = chars - ascii_n - cjk_n
    # 估算区间：下界按 4 字符/token（纯 ASCII 假设），上界按 1 字符/token
    lo = max(1, ascii_n // 4 + cjk_n // 2 + other // 2)
    hi = max(lo, ascii_n // 3 + int(cjk_n * 1.5) + other)
    return {"chars": chars, "utf8_bytes": utf8,
            "ascii": ascii_n, "cjk": cjk_n, "other": other,
            "token_estimate_low": lo, "token_estimate_high": hi}


def measure(skill: str = "agent-context-protocol",
            resource: str = "references/task-brief.md") -> dict:
    import mcp_server

    steps = []
    total = {"chars": 0, "utf8_bytes": 0,
             "token_estimate_low": 0, "token_estimate_high": 0}
    for label, tool, args in FLOW:
        a = dict(args or {})
        if tool in ("get_skill_metadata", "get_skill_instructions",
                    "list_skill_resources", "read_skill_resource"):
            a["name"] = skill
        if tool == "read_skill_resource":
            a["path"] = resource
        data = mcp_server.HANDLERS[tool](a)
        text = json.dumps(data, ensure_ascii=False)
        st = _stats(text)
        st["step"] = label
        st["tool"] = tool
        steps.append(st)
        for k in total:
            total[k] += st[k]

    # 对照：整库全部 SKILL.md
    lib_chars = lib_bytes = lib_ascii = lib_cjk = 0
    names = catalog.all_skill_names()
    for nm in names:
        md = catalog.hub.find_skill_md(catalog.skill_dir(nm))
        if md is None:
            continue
        try:
            t = md.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lib_chars += len(t)
        lib_bytes += len(t.encode("utf-8"))
        lib_ascii += sum(1 for c in t if ord(c) < 128)
        lib_cjk += sum(1 for c in t if "\u4e00" <= c <= "\u9fff")
    lib_other = lib_chars - lib_ascii - lib_cjk
    lib_lo = max(1, lib_ascii // 4 + lib_cjk // 2 + lib_other // 2)
    lib_hi = max(lib_lo, lib_ascii // 3 + int(lib_cjk * 1.5) + lib_other)

    return {
        "skill": skill,
        "resource": resource,
        "flow": steps,
        "flow_total": total,
        "library_all_skill_md": {
            "skill_count": len(names),
            "chars": lib_chars,
            "utf8_bytes": lib_bytes,
            "token_estimate_low": lib_lo,
            "token_estimate_high": lib_hi,
        },
        "method_note": "三种口径分别报告：字符数、UTF-8 字节数、估算 Token 区间。"
                       "本机没有 tokenizer，Token 为估算区间，不是模型真实计费值。",
        "do_not_claim": "不要把 flow_total 与 library 的比值表述为真实 Token 节省比例。"
                        "原因：① Token 是估算的；② 实际消耗取决于模型是否真的加载了全部技能，"
                        "取决于框架行为，不是文件体积；③ 缓存命中会改变真实计费。",
    }


if __name__ == "__main__":
    skill = "agent-context-protocol"
    resource = "references/task-brief.md"
    argv = sys.argv[1:]
    if "--skill" in argv:
        skill = argv[argv.index("--skill") + 1]
    if "--resource" in argv:
        resource = argv[argv.index("--resource") + 1]
    print(json.dumps(measure(skill, resource), ensure_ascii=False, indent=2))
