#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Skills Manager 逻辑元数据层（catalog）

中心库只管「物理存储 + 链接关系」，这一层管「逻辑视图」：
分类、标签、依赖、上游来源、版本、兼容性、项目技能配置。

设计约束：
- 零第三方依赖，只用标准库。
- 不改中心库任何物理目录，不搬动、不复制 skill。
- 不读写中心库里的 skills-manager.db —— 那是另一个桌面程序的私有库。
- 元数据存 D:\\devtool-hub\\catalog.json，原子写入，可进 git。

渐进式加载（Progressive Disclosure）三层的实现就在这里：
  L1  discover  -> skill_index / search_skills   只给 name + 简短描述 + 分类标签
  L2  load      -> skill_instructions            按需读 SKILL.md 正文
  L3  resources -> list_resources / read_resource 按需读 references/ scripts/ 等
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
from pathlib import Path

import hub

CATALOG_FILE = hub.HUB_DIR / "catalog.json"
CATALOG_VERSION = 1

# Agent Skills 规范对 frontmatter 的硬性要求
SPEC_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SPEC_NAME_MAX = 64
SPEC_DESC_MAX = 1024
SPEC_DESC_MIN = 20

# L1 描述裁剪长度：发现阶段只需要判断「要不要用」，不需要全文
L1_DESC_MAX = 200
L2_DEFAULT_CHARS = 8000
L3_DEFAULT_CHARS = 12000

RESOURCE_DIRS = ("references", "scripts", "examples", "assets", "templates", "agents")

# ---------------------------------------------------------------- 分类体系

CATEGORIES = {
    "core-orchestration":   {"label": "Core / Orchestration",   "zh": "核心与编排"},
    "software-engineering": {"label": "Software Engineering",   "zh": "软件工程"},
    "architecture":         {"label": "Architecture",           "zh": "架构"},
    "debugging":            {"label": "Debugging",              "zh": "调试排障"},
    "testing":              {"label": "Testing",                "zh": "测试"},
    "security":             {"label": "Security",               "zh": "安全"},
    "scientific-research":  {"label": "Scientific Research",    "zh": "科学研究"},
    "ai-ml":                {"label": "AI / Machine Learning",  "zh": "AI 与机器学习"},
    "computer-vision":      {"label": "Computer Vision",        "zh": "计算机视觉"},
    "mathematics":          {"label": "Mathematics",            "zh": "数学"},
    "frontend":             {"label": "Frontend",               "zh": "前端"},
    "3d-rendering":         {"label": "3D Rendering",           "zh": "三维渲染"},
    "project-specific":     {"label": "Project-Specific",       "zh": "项目专用"},
}

# 自动分类用的关键词，两档：
#   strong —— 命中一个就足以判定（高置信、歧义小）
#   weak   —— 至少命中两个才计入，避免 "安全""测试" 这类通用词误伤
# 结果写进 catalog 时标记 categories_auto=true，人工覆盖后不再改写。
_CATEGORY_KEYWORDS = {
    "core-orchestration": {
        "strong": ["orchestrat", "编排", "multi-agent", "多智能体", "worker dispatch",
                   "协调者", "task dispatch", "orchestration skill"],
        "weak":   ["调度", "worker", "协调", "dispatch", "orca", "并行任务"],
    },
    "software-engineering": {
        "strong": ["全栈", "full-stack", "refactor", "重构", "code review", "代码审查",
                   "代码库", "codebase", "后端开发", "backend development"],
        "weak":   ["编程", "工程", "implement", "开发", "backend", "后端", "api", "sdk"],
    },
    "architecture": {
        "strong": ["architect", "架构设计", "system design", "设计系统", "design system",
                   "ui library", "组件库"],
        "weak":   ["架构", "模块划分", "技术选型"],
    },
    "debugging": {
        "strong": ["debug", "调试", "排障", "troubleshoot", "根因", "root cause",
                   "bug 修复", "故障排查"],
        "weak":   ["bug", "修复", "报错", "异常"],
    },
    "testing": {
        "strong": ["unit test", "单元测试", "tdd", "e2e", "端到端测试", "测试用例",
                   "test suite", "playwright", "self-test", "自检"],
        "weak":   ["test", "测试", "验收", "验证"],
    },
    "security": {
        "strong": ["security", "安全审计", "security audit", "vulnerab", "漏洞",
                   "渗透", "penetration", "威胁建模", "权限闸门"],
        "weak":   ["安全", "audit", "审计", "permission", "权限"],
    },
    "scientific-research": {
        "strong": ["research", "科研", "论文", "paper", "数据集", "dataset",
                   "reproducib", "可复现", "实验设计", "benchmark"],
        "weak":   ["研究", "experiment", "实验", "证据", "evidence"],
    },
    "ai-ml": {
        "strong": ["machine learning", "机器学习", "pytorch", "tensorflow", "深度学习",
                   "deep learning", "模型训练", "大模型", "llm", "神经网络"],
        "weak":   ["模型", "训练", "推理", "agent skill"],
    },
    "computer-vision": {
        "strong": ["computer vision", "计算机视觉", "opencv", "camera calibration",
                   "相机标定", "摄像机标定", "3d reconstruction", "三维重建",
                   "单目", "monocular", "object tracking", "目标追踪"],
        "weak":   ["图像", "image", "视频", "video", "追踪", "tracking", "几何"],
    },
    "mathematics": {
        "strong": ["linear algebra", "线性代数", "calculus", "微积分", "概率论",
                   "空间几何", "projective geometry", "射影几何", "数学公式"],
        "weak":   ["math", "数学", "几何", "geometry", "formula", "公式", "矩阵"],
    },
    "frontend": {
        "strong": ["frontend", "前端", "react", "vue", "next.js", "nextjs", "tailwind",
                   "three.js", "threejs", "webgl", "css 动画", "gsap"],
        "weak":   ["css", "animation", "动效", "ui", "html", "界面", "组件"],
    },
    "3d-rendering": {
        "strong": ["3d printing", "3d 打印", "三维打印", "blender", "meshy", "slicer",
                   "glb", "fbx", "obj", "3d model", "三维模型", "渲染", "render"],
        "weak":   ["3d", "三维", "建模", "print", "打印", "贴图", "网格"],
    },
    "project-specific": {
        "strong": ["project-only", "项目专用", "saot", "offside", "越位", "足球"],
        "weak":   ["比赛", "match", "球场"],
    },
}

# 关键词表判不准的，人工指定。键是中心库目录名。
_CATEGORY_OVERRIDES = {
    "orchestration":          ["core-orchestration"],
    "orca-cli":               ["core-orchestration"],
    "orca-computer-use":      ["core-orchestration"],
    "orca-team-local":        ["core-orchestration"],
    "toolhub":                ["core-orchestration", "software-engineering"],
    "workbuddy-bridge":       ["core-orchestration"],
    "manage-skills":          ["core-orchestration"],
    "find-skills":            ["core-orchestration"],
    "create-skill":           ["core-orchestration", "ai-ml"],
    "plugin-creator":         ["software-engineering"],
    "delivery-no-pseudoblock": ["software-engineering", "testing"],
    "dev-god":                ["software-engineering", "debugging", "architecture"],
    "senior-developer__skillhub": ["software-engineering", "architecture"],
    "modern-web-guidance":    ["frontend", "software-engineering"],
    "nextjs-apple-landing":   ["frontend"],
    "apple-design":           ["frontend", "architecture"],
    "astryx":                 ["frontend", "architecture"],
    "oil-ui":                 ["frontend"],
    "unslop":                 ["frontend"],
    "hallmark":               ["frontend"],
    "claude-design":          ["frontend"],
    "motion-lab":             ["frontend"],
    "rive":                   ["frontend"],
    "gsap-core":              ["frontend"],
    "gsap-timeline":          ["frontend"],
    "gsap-react":             ["frontend"],
    "gsap-frameworks":        ["frontend"],
    "gsap-plugins":           ["frontend"],
    "gsap-performance":       ["frontend"],
    "gsap-scrolltrigger":     ["frontend"],
    "gsap-utils":             ["frontend"],
    "gsap-animation-assistant": ["frontend"],
    "meshy-3d-generation":    ["3d-rendering"],
    "meshy-3d-printing":      ["3d-rendering"],
    "meshy-dcc":              ["3d-rendering"],
    "video-screen-chromakey": ["3d-rendering", "computer-vision"],
    "sensenova-image":        ["ai-ml"],
    "agnes-image":            ["ai-ml"],
    "agnes-video":            ["ai-ml"],
    "ai-music-video-clip-maker": ["ai-ml"],
    "saot-research-preflight": ["scientific-research", "computer-vision", "mathematics",
                                "project-specific"],
    "grill-me":               ["core-orchestration"],
    "computer-operator":      ["software-engineering"],
    "computer-use":           ["software-engineering"],
    "computer-use-windows":   ["software-engineering"],
    "magic-hand-windows":     ["software-engineering"],
    "agent-browser__skillhub": ["testing", "frontend"],
    "browser-skill":          ["testing", "frontend"],
    "ego-browser":            ["testing", "frontend"],
    "autoglm-browser-agent":  ["testing", "frontend"],
    "web-access":             ["software-engineering"],
    "agent-reach":            ["software-engineering"],
    "audio-downloader":       ["software-engineering"],
    "douyin-open-cli":        ["software-engineering"],
    "openmotion":             ["software-engineering"],
    "vm-error-recovery":      ["debugging"],
    "install-skill-dependency": ["debugging", "software-engineering"],
    "qoderwork-guidance":     ["software-engineering"],
    "chrome-extensions":      ["software-engineering", "frontend"],
    "docx":                   ["software-engineering"],
    "pptx":                   ["software-engineering"],
    "xlsx":                   ["software-engineering"],
    "pdf":                    ["software-engineering"],
    "ppt-master":             ["software-engineering"],
}

# 搜索用的中英同义词扩展。
# 中心库大部分 skill 的 description 是英文，但用户和协调者常按中文提问
# （"三维渲染""越位""浏览器自动化"）。查询词先展开成同义集合再去匹配，
# 否则中文查询会漏掉几乎全部英文描述的技能。
_SYNONYMS = {
    "三维": ["3d", "three-dimensional"],
    "渲染": ["render", "rendering"],
    "建模": ["model", "modeling", "mesh"],
    "打印": ["print", "printing", "slicer"],
    "足球": ["football", "soccer", "match"],
    "越位": ["offside"],
    "标定": ["calibration", "calibrate"],
    "相机": ["camera"],
    "摄像机": ["camera"],
    "重建": ["reconstruction"],
    "单目": ["monocular"],
    "追踪": ["tracking", "tracker"],
    "视觉": ["vision", "visual"],
    "计算机视觉": ["computer vision", "opencv"],
    "浏览器": ["browser", "chromium", "playwright"],
    "自动化": ["automation", "automate"],
    "测试": ["test", "testing", "e2e"],
    "调试": ["debug", "debugging", "troubleshoot"],
    "排障": ["troubleshoot", "debug"],
    "安全": ["security", "audit"],
    "审计": ["audit", "security"],
    "编排": ["orchestration", "orchestrate"],
    "调度": ["dispatch", "scheduling"],
    "协调": ["coordinate", "coordinator"],
    "多智能体": ["multi-agent", "worker"],
    "前端": ["frontend", "front-end", "ui"],
    "后端": ["backend", "back-end"],
    "动画": ["animation", "animate"],
    "动效": ["animation", "motion"],
    "文档": ["document", "docx", "word"],
    "表格": ["spreadsheet", "xlsx", "excel"],
    "幻灯片": ["pptx", "powerpoint", "slide"],
    "演示": ["pptx", "presentation", "slide"],
    "图像": ["image"],
    "图片": ["image", "picture"],
    "视频": ["视频", "video"],
    "生成": ["generate", "generation"],
    "下载": ["download"],
    "音频": ["audio"],
    "音乐": ["music", "audio"],
    "设计": ["design"],
    "架构": ["architecture", "architect"],
    "研究": ["research"],
    "科研": ["research", "scientific"],
    "数据集": ["dataset"],
    "实验": ["experiment"],
    "论文": ["paper"],
    "数学": ["math", "mathematics"],
    "几何": ["geometry", "geometric"],
    "机器学习": ["machine learning", "ml"],
    "深度学习": ["deep learning"],
    "大模型": ["llm"],
    "训练": ["train", "training"],
    "推理": ["inference"],
    "技能": ["skill"],
    "插件": ["plugin", "extension"],
    "扩展": ["extension", "plugin"],
    "版本": ["version"],
    "备份": ["backup"],
    "部署": ["deploy", "deployment"],
    "仓库": ["repository", "repo", "git"],
    "终端": ["terminal", "shell", "cli"],
    "命令行": ["cli", "command line"],
    "截图": ["screenshot"],
    "网页": ["web", "webpage", "html"],
    "搜索": ["search"],
    "抓取": ["scrape", "fetch", "crawl"],
    "电脑": ["computer", "desktop"],
    "桌面": ["desktop", "gui"],
    "操作": ["operate", "operation"],
    "微信": ["wechat"],
    "小程序": ["miniprogram", "mini program"],
    "印刷": ["print"],
    "界面": ["interface", "ui"],
    "组件": ["component"],
}

# 展开后的词在字段里命中时按原权重打折，避免同义词压过精确匹配
_SYNONYM_WEIGHT = 0.7


def _expand_token(tok: str) -> list[str]:
    """返回 (词, 是否同义词) 列表，原词排第一。"""
    out = [(tok, False)]
    for s in _SYNONYMS.get(tok, []):
        if s and s != tok:
            out.append((s, True))
    return out


_CJK = re.compile(r"[\u4e00-\u9fff]")
# 复合词整体命中时的权重高于二元碎片
_BIGRAM_WEIGHT = 0.8


def _tokenize(query: str) -> list[str]:
    """切查询词。

    中文没有空格，"相机标定""单目三维重建"整串匹配不到任何字段。
    这里对连续中文段做二元切分（bigram）补充召回：整词仍保留，
    二元碎片权重略低，避免噪声压过精确匹配。
    """
    q = (query or "").strip().lower()
    if not q:
        return []
    tokens: list[str] = []
    for part in re.split(r"[\s,，、;；]+", q):
        if not part:
            continue
        tokens.append(part)
        # 连续中文段按二元切分
        for run in re.findall(r"[\u4e00-\u9fff]{2,}", part):
            for i in range(len(run) - 1):
                tokens.append(run[i:i + 2])
    seen, out = set(), []
    for t in tokens:
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _is_bigram(tok: str) -> bool:
    return len(tok) == 2 and bool(_CJK.match(tok[0])) and bool(_CJK.match(tok[1]))


# 项目推荐用的信号：文件名/依赖关键字 -> 分类
_PROJECT_SIGNALS = {
    "package.json":   {"react": "frontend", "next": "frontend", "vue": "frontend", "three": "frontend",
                       "typescript": "software-engineering", "jest": "testing", "vitest": "testing",
                       "playwright": "testing", "express": "software-engineering", "gsap": "frontend"},
    "requirements.txt": {"torch": "ai-ml", "tensorflow": "ai-ml", "opencv": "computer-vision",
                         "numpy": "mathematics", "scipy": "mathematics", "pytest": "testing"},
    "pyproject.toml": {"torch": "ai-ml", "opencv": "computer-vision", "numpy": "mathematics", "pytest": "testing"},
}


# ---------------------------------------------------------------- 存储

def _empty() -> dict:
    return {"version": CATALOG_VERSION, "skills": {}, "projects": {}}


def load() -> dict:
    if not CATALOG_FILE.is_file():
        return _empty()
    try:
        data = json.loads(CATALOG_FILE.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return _empty()
    if not isinstance(data, dict):
        return _empty()
    data.setdefault("version", CATALOG_VERSION)
    data.setdefault("skills", {})
    data.setdefault("projects", {})
    return data


def save(data: dict) -> None:
    """原子写入：先写临时文件再替换，中断不会留下半个 JSON。"""
    CATALOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CATALOG_FILE.with_suffix(".json.tmp")
    payload = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, CATALOG_FILE)


def _entry(name: str, data: dict | None = None) -> dict:
    """取某个 skill 的 catalog 条目，不存在则建一个空的（不落盘）。"""
    data = data if data is not None else load()
    return data["skills"].setdefault(name, {})


# ---------------------------------------------------------------- frontmatter

def _scalar(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    # 未加引号时，' #' 之后是行内注释
    cut = v.find(" #")
    if cut > 0:
        v = v[:cut].rstrip()
    return v


def _split_inline_list(inner: str) -> list[str]:
    out, buf, quote = [], "", ""
    for ch in inner:
        if quote:
            if ch == quote:
                quote = ""
            else:
                buf += ch
            continue
        if ch in "\"'":
            quote = ch
            continue
        if ch == ",":
            out.append(buf)
            buf = ""
            continue
        buf += ch
    if buf.strip():
        out.append(buf)
    return [_scalar(x) for x in out if _scalar(x)]


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip())


def _parse_yaml_block(lines: list[str], indent: int = 0) -> dict:
    """YAML 子集解析：够用即可，不追求完整实现。

    支持：key: value / 引号 / 行内注释 / [a, b] 行内列表 /
          key: 换行后 - item 列表 / key: 换行后缩进子块 / > 和 | 块标量。
    """
    out: dict = {}
    i = 0
    while i < len(lines):
        raw = lines[i]
        if not raw.strip() or raw.lstrip().startswith("#"):
            i += 1
            continue
        cur = _indent_of(raw)
        if cur < indent:
            break
        body = raw.lstrip()
        if body.startswith("- "):
            i += 1
            continue
        if ":" not in body:
            i += 1
            continue
        key, _, val = body.partition(":")
        key = _scalar(key)
        val = val.strip()

        # 块标量：description: > 或 |
        if val in (">", "|", ">-", "|-", ">+", "|+"):
            buf: list[str] = []
            j = i + 1
            while j < len(lines):
                nxt = lines[j]
                if not nxt.strip():
                    if buf:
                        buf.append("")
                    j += 1
                    continue
                if _indent_of(nxt) <= cur:
                    break
                buf.append(nxt.strip())
                j += 1
            joiner = " " if val[0] == ">" else "\n"
            out[key] = joiner.join(x for x in buf if x).strip()
            i = j
            continue

        # 空值：下面可能是列表，也可能是缩进子块
        if not val:
            j = i + 1
            sub: list[str] = []
            while j < len(lines):
                nxt = lines[j]
                if not nxt.strip():
                    j += 1
                    continue
                if _indent_of(nxt) <= cur:
                    break
                sub.append(nxt)
                j += 1
            if sub and sub[0].lstrip().startswith("- "):
                items: list[str] = []
                for s in sub:
                    t = s.lstrip()
                    if t.startswith("- "):
                        items.append(_scalar(t[2:]))
                    elif items:
                        items[-1] = f"{items[-1]} {_scalar(t)}".strip()
                out[key] = [x for x in items if x]
            elif sub:
                out[key] = _parse_yaml_block(sub, indent=cur + 1)
            else:
                out[key] = ""
            i = j
            continue

        if val.startswith("[") and val.endswith("]"):
            out[key] = _split_inline_list(val[1:-1])
            i += 1
            continue

        out[key] = _scalar(val)
        i += 1
    return out


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """返回 (frontmatter 字典, 正文)。没有 frontmatter 时返回 ({}, 全文)。"""
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.splitlines()
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines) or lines[i].strip() != "---":
        return {}, text
    start = i + 1
    end = None
    for j in range(start, len(lines)):
        s = lines[j].strip()
        if s in ("---", "..."):
            end = j
            break
    if end is None:
        return {}, text
    fm = _parse_yaml_block(lines[start:end])
    body = "\n".join(lines[end + 1:])
    return fm, body


def _as_list(v) -> list[str]:
    if v is None or v == "":
        return []
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    if isinstance(v, str):
        return [x.strip() for x in re.split(r"[,;，；]", v) if x.strip()]
    return [str(v)]


def _read_text(p: Path) -> str:
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def skill_dir(name: str) -> Path | None:
    """按目录名定位 skill；大小写不敏感匹配 SKILL.md 所在目录。"""
    root = hub.central_skills_dir()
    if not root.is_dir():
        return None
    cand = root / name
    if cand.is_dir() and hub.find_skill_md(cand) is not None:
        return cand
    low = name.lower()
    for e in root.iterdir():
        if e.is_dir() and e.name.lower() == low and hub.find_skill_md(e) is not None:
            return e
    return None


def all_skill_names() -> list[str]:
    root = hub.central_skills_dir()
    if not root.is_dir():
        return []
    return sorted(e.name for e in root.iterdir()
                  if e.is_dir() and not e.name.startswith(".") and hub.find_skill_md(e) is not None)


# ---------------------------------------------------------------- 元数据合并

def _skillhub_meta(d: Path) -> dict:
    for fn in ("_skillhub_meta.json", "_meta.json"):
        f = d / fn
        if f.is_file():
            try:
                m = json.loads(_read_text(f))
                if isinstance(m, dict):
                    return m
            except (OSError, json.JSONDecodeError):
                continue
    return {}


def skill_meta(name: str, data: dict | None = None) -> dict | None:
    """合并三处来源：SKILL.md frontmatter + 目录内 meta 文件 + catalog 覆盖项。"""
    d = skill_dir(name)
    if d is None:
        return None
    data = data if data is not None else load()
    cat = data["skills"].get(d.name, {})

    md = hub.find_skill_md(d)
    fm: dict = {}
    body = ""
    if md is not None:
        try:
            fm, body = parse_frontmatter(_read_text(md))
        except OSError:
            fm, body = {}, ""
    nested = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
    side = _skillhub_meta(d)

    def pick(*vals):
        for v in vals:
            if v not in (None, "", [], {}):
                return v
        return None

    desc = pick(fm.get("description"), fm.get("description_zh"),
                fm.get("description_en"), fm.get("summary")) or ""
    desc = str(desc).strip()

    version = pick(fm.get("version"), nested.get("version"), side.get("version"))
    tags = _as_list(pick(fm.get("tags"), nested.get("tags"), side.get("tags"))) or _as_list(cat.get("tags"))
    cats = _as_list(cat.get("categories"))

    # upstream.ref 必须是「能定位到具体来源」的值。
    # side["source"] 只是分发渠道（skillhub / marketplace），几十个技能都相同，
    # 拿它当 ref 会让去重把所有同渠道技能误报成一组。
    upstream = cat.get("upstream")
    if not upstream:
        ref = pick(fm.get("github"), fm.get("homepage"), side.get("canonicalName"))
        channel = side.get("source") or side.get("namespace")
        if ref:
            upstream = {"type": str(side.get("source") or "unknown"), "ref": str(ref)}
        elif channel:
            upstream = {"type": str(side.get("source") or "unknown"), "ref": "",
                        "channel": str(channel)}

    return {
        "name": d.name,
        "path": str(d),
        "title": pick(fm.get("displayName"), fm.get("display_name"), fm.get("name")) or d.name,
        "description": desc,
        "summary": pick(fm.get("summary"), nested.get("summary")),
        "version": str(version) if version else None,
        "license": pick(fm.get("license"), nested.get("license"), side.get("license")),
        "tags": tags,
        "categories": cats,
        "categories_auto": bool(cat.get("categories_auto")),
        "scope": pick(nested.get("scope"), fm.get("scope"), cat.get("scope")),
        "compatibility": pick(fm.get("compatibility"), nested.get("compatibility"), cat.get("compatibility")),
        "allowed_tools": _as_list(pick(fm.get("allowed-tools"), fm.get("allowed_tools"))),
        "depends_on": _as_list(cat.get("depends_on")),
        "upstream": upstream,
        "notes": cat.get("notes") or "",
        "frontmatter_keys": sorted(fm.keys()),
        "has_frontmatter": bool(fm),
        "body_chars": len(body),
        "skill_md_bytes": md.stat().st_size if md is not None else 0,
    }


def _index_row(m: dict, full_desc: bool = False) -> dict:
    """L1 行：只保留发现阶段需要的字段，描述裁剪。"""
    desc = m["description"]
    if not full_desc and len(desc) > L1_DESC_MAX:
        desc = desc[:L1_DESC_MAX].rstrip() + "…"
    row = {"name": m["name"], "description": desc}
    if m["categories"]:
        row["categories"] = m["categories"]
    if m["tags"]:
        row["tags"] = m["tags"][:8]
    if m["version"]:
        row["version"] = m["version"]
    if m["scope"] and m["scope"] != "global":
        row["scope"] = m["scope"]
    return row


# ---------------------------------------------------------------- L1 发现

def skill_index(category: str = "", tag: str = "", limit: int = 20, offset: int = 0,
                full_desc: bool = False) -> dict:
    """L1：技能发现。默认分页，一次最多 20 条，不含 SKILL.md 正文。"""
    data = load()
    rows, total = [], 0
    cat_q, tag_q = (category or "").strip().lower(), (tag or "").strip().lower()
    for nm in all_skill_names():
        m = skill_meta(nm, data)
        if m is None:
            continue
        if cat_q and cat_q not in [c.lower() for c in m["categories"]]:
            continue
        if tag_q and tag_q not in [t.lower() for t in m["tags"]]:
            continue
        total += 1
        if total <= offset:
            continue
        if len(rows) < max(1, limit):
            rows.append(_index_row(m, full_desc))
    return {"total": total, "offset": offset, "limit": limit, "count": len(rows),
            "skills": rows,
            "next_offset": offset + len(rows) if offset + len(rows) < total else None}


def _field_score(word: str, fields: dict[str, str]) -> float:
    """一个词在各个字段里的最高得分。"""
    s = 0.0
    if word in fields["name"]:
        s = max(s, 3.0)
    if word in fields["title"]:
        s = max(s, 2.5)
    if word in fields["tags"]:
        s = max(s, 2.0)
    if word in fields["cats"]:
        s = max(s, 2.0)
    if word in fields["desc"]:
        s = max(s, 1.0)
    # 正文只做补充召回：权重最低，且只扫前段，避免长正文把无关技能顶上来
    if word in fields["body"]:
        s = max(s, _BODY_WEIGHT)
    return s


# 正文索引：很多 skill 的 frontmatter 是英文，正文却是中文
# （如 saot-research-preflight 的「标定」「单目」只出现在正文）。
# 只取正文前段做索引，兼顾召回和噪声。
_BODY_INDEX_CHARS = 4000
_BODY_WEIGHT = 0.6

# (path, mtime, size) -> 正文小写片段。搜索是只读操作，缓存安全。
_body_cache: dict[str, tuple[float, int, str]] = {}


def _body_snippet(d: Path) -> str:
    md = hub.find_skill_md(d)
    if md is None:
        return ""
    try:
        st = md.stat()
    except OSError:
        return ""
    key = str(md)
    hit = _body_cache.get(key)
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    try:
        _, body = parse_frontmatter(_read_text(md))
    except OSError:
        return ""
    snip = body[:_BODY_INDEX_CHARS].lower()
    _body_cache[key] = (st.st_mtime, st.st_size, snip)
    return snip


def search_skills(query: str, category: str = "", limit: int = 10, offset: int = 0) -> dict:
    """L1 搜索。

    权重：name > 标题/标签/分类 > 描述 > 正文片段。
    - 中文查询经同义词表展开，命中英文描述；
    - 复合中文词再按二元切分补充召回；
    - 正文前段参与索引，覆盖「描述英文、正文中文」的技能；
    - 多词查询只命中一部分时降权，避免无关技能排第一。
    """
    q = (query or "").strip().lower()
    if not q:
        return {"error": "query 不能为空", "total": 0, "skills": []}
    all_tokens = _tokenize(q)
    primary = [t for t in all_tokens if not _is_bigram(t)] or all_tokens
    bigrams = [t for t in all_tokens if _is_bigram(t) and t not in primary]
    data = load()
    cat_q = (category or "").strip().lower()
    scored = []
    for nm in all_skill_names():
        m = skill_meta(nm, data)
        if m is None:
            continue
        if cat_q and cat_q not in [c.lower() for c in m["categories"]]:
            continue
        fields = {
            "name": m["name"].lower(),
            "title": str(m["title"] or "").lower(),
            "tags": " ".join(m["tags"]).lower(),
            "cats": " ".join(m["categories"]).lower(),
            "desc": (m["description"] + " " + str(m["summary"] or "")).lower(),
            "body": _body_snippet(Path(m["path"])),
        }
        score, matched = 0.0, 0
        for t in primary:
            best = 0.0
            for word, is_syn in _expand_token(t):
                s = _field_score(word, fields)
                if is_syn:
                    s *= _SYNONYM_WEIGHT
                best = max(best, s)
            if best > 0:
                matched += 1
                score += best
        # 二元碎片只做补充召回：按覆盖率计分，覆盖得越全分越高，
        # 这样「单目三维重建」里覆盖更多的技能会排在只蹭到一个碎片的前面。
        if bigrams:
            hits = sum(1 for b in bigrams if _field_score(b, fields) > 0)
            if hits:
                coverage = hits / len(bigrams)
                score += coverage * _BIGRAM_WEIGHT * len(bigrams) * 0.5
                if not matched:
                    matched = 1
        if q in fields["name"]:
            score += 2.0
        if len(primary) > 1:
            score *= 1.0 if matched >= len(primary) else 0.4
            if matched >= len(primary):
                score += matched * 1.0
        if score <= 0:
            continue
        scored.append((score, m))
    scored.sort(key=lambda x: (-x[0], x[1]["name"]))
    total = len(scored)
    page = scored[offset:offset + max(1, limit)]
    return {"query": query, "total": total, "offset": offset, "limit": limit,
            "count": len(page),
            "skills": [dict(_index_row(m), score=round(s, 1)) for s, m in page],
            "next_offset": offset + len(page) if offset + len(page) < total else None}


def categories_overview() -> dict:
    data = load()
    buckets: dict[str, list[str]] = {k: [] for k in CATEGORIES}
    untagged = []
    for nm in all_skill_names():
        m = skill_meta(nm, data)
        if m is None:
            continue
        if not m["categories"]:
            untagged.append(nm)
            continue
        for c in m["categories"]:
            buckets.setdefault(c, []).append(nm)
    return {
        "categories": [{"id": k, "label": v["label"], "zh": v["zh"],
                        "count": len(buckets.get(k, [])), "skills": buckets.get(k, [])}
                       for k, v in CATEGORIES.items()],
        "unknown_categories": sorted(k for k in buckets if k not in CATEGORIES),
        "uncategorized": untagged,
        "total_skills": sum(1 for _ in all_skill_names()),
    }


# ---------------------------------------------------------------- L2 指令

def skill_instructions(name: str, max_chars: int = L2_DEFAULT_CHARS, offset: int = 0) -> dict:
    """L2：读 SKILL.md 正文（去掉 frontmatter）。超长时截断并给出续读偏移。"""
    d = skill_dir(name)
    if d is None:
        return {"ok": False, "error": f"中心库没有这个 skill: {name}"}
    md = hub.find_skill_md(d)
    if md is None:
        return {"ok": False, "error": f"{name} 没有 SKILL.md"}
    fm, body = parse_frontmatter(_read_text(md))
    total = len(body)
    max_chars = max(500, int(max_chars))
    chunk = body[offset:offset + max_chars]
    truncated = offset + len(chunk) < total
    return {
        "ok": True, "name": d.name, "file": md.name,
        "frontmatter": {k: fm.get(k) for k in ("name", "description", "version", "license",
                                               "compatibility", "allowed-tools") if k in fm},
        "body_chars": total, "offset": offset, "returned_chars": len(chunk),
        "truncated": truncated,
        "next_offset": offset + len(chunk) if truncated else None,
        "instructions": chunk,
    }


# ---------------------------------------------------------------- L3 资源

def list_resources(name: str) -> dict:
    """L3 索引：只列资源和大小，不读内容。"""
    d = skill_dir(name)
    if d is None:
        return {"ok": False, "error": f"中心库没有这个 skill: {name}"}
    items, dirs = [], []
    for e in sorted(d.iterdir()):
        if e.name.startswith(".") or e.name in ("__pycache__", "node_modules"):
            continue
        if e.is_dir():
            n = sum(1 for f in e.rglob("*") if f.is_file())
            if n:
                dirs.append({"dir": e.name, "files": n})
            continue
        if e.name.lower() == "skill.md":
            continue
        try:
            items.append({"path": e.name, "bytes": e.stat().st_size})
        except OSError:
            continue
    md = hub.find_skill_md(d)
    return {"ok": True, "name": d.name,
            "skill_md": {"path": md.name, "bytes": md.stat().st_size} if md else None,
            "dirs": dirs, "files": items}


def read_resource(name: str, relpath: str, max_chars: int = L3_DEFAULT_CHARS,
                  offset: int = 0) -> dict:
    """L3：按需读一个资源文件。路径必须落在 skill 目录内。"""
    d = skill_dir(name)
    if d is None:
        return {"ok": False, "error": f"中心库没有这个 skill: {name}"}
    if not relpath:
        return {"ok": False, "error": "relpath 不能为空"}
    root = d.resolve()
    try:
        target = (d / relpath).resolve()
        target.relative_to(root)
    except (ValueError, OSError):
        return {"ok": False, "error": "路径越界：只能读该 skill 目录内的文件"}
    if not target.is_file():
        return {"ok": False, "error": f"文件不存在: {relpath}"}
    try:
        text = _read_text(target)
    except OSError as e:
        return {"ok": False, "error": f"读取失败: {e}"}
    total = len(text)
    max_chars = max(500, int(max_chars))
    chunk = text[offset:offset + max_chars]
    truncated = offset + len(chunk) < total
    return {"ok": True, "name": d.name, "path": relpath, "chars": total,
            "offset": offset, "returned_chars": len(chunk), "truncated": truncated,
            "next_offset": offset + len(chunk) if truncated else None,
            "content": chunk}


# ---------------------------------------------------------------- 校验

_MD_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def validate_skill(name: str) -> dict:
    """按 Agent Skills 规范校验一个 skill。返回 errors / warnings / info。"""
    d = skill_dir(name)
    if d is None:
        return {"ok": False, "name": name, "errors": [f"中心库没有这个 skill: {name}"]}
    errors, warns, info = [], [], []
    md = hub.find_skill_md(d)
    if md is None:
        return {"ok": False, "name": d.name, "errors": ["缺少 SKILL.md"]}

    try:
        text = _read_text(md)
    except OSError as e:
        return {"ok": False, "name": d.name, "errors": [f"SKILL.md 读取失败: {e}"]}
    fm, body = parse_frontmatter(text)

    if not fm:
        errors.append("SKILL.md 缺少 frontmatter（开头应为 --- 包裹的键值区）")
    else:
        if not fm.get("name"):
            errors.append("frontmatter 缺 name")
        else:
            nm = str(fm["name"])
            if nm != d.name:
                warns.append(f"frontmatter name「{nm}」与目录名「{d.name}」不一致，"
                             "发现阶段会按目录名索引")
            if not SPEC_NAME_RE.match(nm):
                warns.append("name 不符合规范格式（只允许小写字母、数字和连字符）")
            if len(nm) > SPEC_NAME_MAX:
                warns.append(f"name 超过 {SPEC_NAME_MAX} 字符")
        desc = str(fm.get("description") or "").strip()
        if not desc:
            errors.append("frontmatter 缺 description")
        else:
            if len(desc) < SPEC_DESC_MIN:
                warns.append(f"description 仅 {len(desc)} 字符，模型难以判断何时该用")
            if len(desc) > SPEC_DESC_MAX:
                warns.append(f"description {len(desc)} 字符，超过规范建议的 {SPEC_DESC_MAX}")
            if len(desc) > L1_DESC_MAX:
                info.append(f"description {len(desc)} 字符，L1 发现阶段会裁剪到 {L1_DESC_MAX}")
        if "metadata" in fm and not isinstance(fm["metadata"], dict):
            warns.append("metadata 应为键值对象")

    # 正文里的相对链接必须能解析到真实文件
    missing, outside = [], []
    for link in _MD_LINK.findall(body):
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", link) or link.startswith("#"):
            continue
        clean = link.split("#", 1)[0].split("?", 1)[0]
        if not clean:
            continue
        try:
            tgt = (d / clean).resolve()
            tgt.relative_to(d.resolve())
        except (ValueError, OSError):
            outside.append(clean)
            continue
        if not tgt.exists():
            missing.append(clean)
    if missing:
        warns.append(f"正文引用了不存在的文件: {sorted(set(missing))[:8]}")
    if outside:
        warns.append(f"正文引用了 skill 目录之外的路径: {sorted(set(outside))[:8]}")

    for sub in RESOURCE_DIRS:
        p = d / sub
        if p.is_dir() and not any(f.is_file() for f in p.rglob("*")):
            warns.append(f"{sub}/ 是空目录")

    meta = skill_meta(d.name)
    if meta and meta["scope"] == "project-only":
        info.append("scope=project-only：应只在对应项目启用，不建议全局挂载")

    return {"ok": not errors, "name": d.name, "errors": errors, "warnings": warns, "info": info,
            "body_chars": len(body)}


def validate_all(limit: int = 100) -> dict:
    rows, bad = [], 0
    names = all_skill_names()
    for nm in names[:limit]:
        r = validate_skill(nm)
        if r.get("errors") or r.get("warnings"):
            bad += 1
            rows.append({"name": nm, "errors": r.get("errors", []),
                         "warnings": r.get("warnings", [])})
    return {"checked": min(len(names), limit), "with_findings": bad, "findings": rows}


# ---------------------------------------------------------------- 去重

def _norm_desc(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\u4e00-\u9fff]+", " ", s.lower())).strip()


def detect_duplicates(threshold: float = 0.82) -> dict:
    """三类重复：SKILL.md 完全相同 / 描述高度相似 / 同一上游别名。"""
    names = all_skill_names()
    metas = {nm: skill_meta(nm) for nm in names}
    metas = {k: v for k, v in metas.items() if v}

    by_hash: dict[str, list[str]] = {}
    for nm, m in metas.items():
        md = hub.find_skill_md(Path(m["path"]))
        if md is None:
            continue
        try:
            h = hashlib.sha256(md.read_bytes()).hexdigest()
        except OSError:
            continue
        by_hash.setdefault(h, []).append(nm)
    exact = [{"skills": sorted(v), "reason": "SKILL.md 内容完全相同"}
             for v in by_hash.values() if len(v) > 1]

    keys = sorted(metas)
    similar = []
    for i, a in enumerate(keys):
        da = _norm_desc(metas[a]["description"])
        if len(da) < 30:
            continue
        for b in keys[i + 1:]:
            db = _norm_desc(metas[b]["description"])
            if len(db) < 30:
                continue
            if abs(len(da) - len(db)) > max(len(da), len(db)) * 0.5:
                continue
            r = difflib.SequenceMatcher(None, da, db).ratio()
            if r >= threshold:
                similar.append({"skills": [a, b], "similarity": round(r, 3),
                                "reason": "描述高度相似，功能可能重叠"})

    # 只有能定位到具体来源的 ref 才参与分组。
    # 分发渠道（skillhub/marketplace）和空值不算 —— 那会让整批技能被误报成一组。
    _GENERIC_REF = {"unknown", "local", "skillhub", "marketplace", "import", "none"}
    by_upstream: dict[str, list[str]] = {}
    for nm, m in metas.items():
        up = m.get("upstream") or {}
        ref = str(up.get("ref") or "").strip().lower()
        if ref and ref not in _GENERIC_REF:
            by_upstream.setdefault(ref, []).append(nm)
    alias = [{"skills": sorted(v), "ref": ref,
              "reason": "上游来源相同，可能是同一技能的不同命名"}
             for ref, v in sorted(by_upstream.items()) if len(v) > 1]

    return {"exact": exact, "similar": similar, "same_upstream": alias,
            "total": len(exact) + len(similar) + len(alias)}


# ---------------------------------------------------------------- 依赖

def check_dependencies(name: str, resolve: bool = True) -> dict:
    """显式依赖（catalog 记录）+ 隐式依赖（正文跨目录引用）。"""
    d = skill_dir(name)
    if d is None:
        return {"ok": False, "error": f"中心库没有这个 skill: {name}"}
    meta = skill_meta(d.name)
    declared = meta["depends_on"] if meta else []
    known = set(all_skill_names())
    missing = [x for x in declared if x not in known]

    implied = []
    md = hub.find_skill_md(d)
    if md is not None:
        try:
            _, body = parse_frontmatter(_read_text(md))
        except OSError:
            body = ""
        for link in _MD_LINK.findall(body):
            if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", link):
                continue
            clean = link.split("#", 1)[0].split("?", 1)[0]
            if not clean.startswith("../"):
                continue
            parts = [p for p in clean.replace("\\", "/").split("/") if p not in ("", ".", "..")]
            if parts and parts[0] in known and parts[0] != d.name:
                implied.append(parts[0])

    result = {"ok": not missing, "name": d.name, "declared": declared,
              "missing": missing, "implied": sorted(set(implied)),
              "available": bool(known)}
    if resolve and declared:
        result["load_order"] = _topo_order(d.name, declared, known)
    return result


def _topo_order(root: str, deps: list[str], known: set[str], depth: int = 0) -> list[str]:
    """依赖闭包，先依赖后自身。带深度上限，防止循环依赖把栈打爆。"""
    if depth > 8:
        return []
    out, seen = [], set()

    def walk(nm: str, level: int):
        if nm in seen or level > 8:
            return
        seen.add(nm)
        if nm not in known:
            return
        m = skill_meta(nm)
        for dep in (m["depends_on"] if m else []):
            walk(dep, level + 1)
        if nm != root:
            out.append(nm)

    for dep in deps:
        walk(dep, 0)
    return out


# ---------------------------------------------------------------- 兼容性

_RUNTIME_EXT = {
    ".py": "python", ".ps1": "powershell", ".sh": "bash", ".js": "node",
    ".mjs": "node", ".ts": "node", ".bat": "cmd", ".exe": "windows",
}


def check_compatibility(name: str, agent: str = "") -> dict:
    """报告一个 skill 的运行前提和挂载情况。不做运行时探测，只做静态判断。"""
    d = skill_dir(name)
    if d is None:
        return {"ok": False, "error": f"中心库没有这个 skill: {name}"}
    meta = skill_meta(d.name)
    if meta is None:
        return {"ok": False, "error": f"读取元数据失败: {name}"}

    runtimes: dict[str, int] = {}
    for f in d.rglob("*"):
        if not f.is_file() or "__pycache__" in f.parts or "node_modules" in f.parts:
            continue
        rt = _RUNTIME_EXT.get(f.suffix.lower())
        if rt:
            runtimes[rt] = runtimes.get(rt, 0) + 1

    notes, warns = [], []
    if meta["compatibility"]:
        notes.append(str(meta["compatibility"]))
    if meta["allowed_tools"]:
        notes.append("allowed-tools: " + ", ".join(meta["allowed_tools"]))
    if runtimes:
        notes.append("bundled runtimes: " + ", ".join(f"{k}×{v}" for k, v in sorted(runtimes.items())))
    if meta["scope"] == "project-only":
        warns.append("声明为 project-only，不应全局挂载到所有 agent")

    mounted_on = []
    try:
        for a in hub.discover_agents():
            sd = a.get("skills_dir")
            if not sd:
                continue
            p = Path(sd)
            if not p.is_dir():
                continue
            if hub._is_whole_linked(p):
                mounted_on.append(a["id"])
            elif (p / d.name).exists():
                mounted_on.append(a["id"])
    except Exception as e:  # agent 发现失败不该让兼容性检查整体失败
        warns.append(f"agent 挂载探测失败: {type(e).__name__}")

    if agent and agent not in mounted_on:
        warns.append(f"未挂载到 {agent}")

    return {"ok": True, "name": d.name, "version": meta["version"], "license": meta["license"],
            "scope": meta["scope"], "notes": notes, "warnings": warns,
            "mounted_on": sorted(mounted_on), "agent": agent or None}


# ---------------------------------------------------------------- 项目技能配置

def _proj_key(pid: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", (pid or "").strip().lower()).strip("-") or "default"


def list_projects() -> dict:
    data = load()
    known = set(all_skill_names())
    rows = []
    for pid, p in sorted(data["projects"].items()):
        skills = _as_list(p.get("skills"))
        rows.append({
            "id": pid, "name": p.get("name") or pid, "path": p.get("path") or "",
            "skill_count": len(skills),
            "missing": [s for s in skills if s not in known],
            "disabled": _as_list(p.get("disabled")),
            "notes": p.get("notes") or "",
        })
    return {"total": len(rows), "projects": rows}


def get_project(pid: str, resolve: bool = True) -> dict:
    data = load()
    key = _proj_key(pid)
    p = data["projects"].get(key)
    if p is None:
        return {"ok": False, "error": f"没有这个项目配置: {pid}",
                "available": sorted(data["projects"].keys())}
    out = {"ok": True, "id": key, "name": p.get("name") or key, "path": p.get("path") or "",
           "notes": p.get("notes") or ""}
    if resolve:
        out.update(resolve_project(key))
    else:
        out["skills"] = _as_list(p.get("skills"))
        out["disabled"] = _as_list(p.get("disabled"))
    return out


def resolve_project(pid: str) -> dict:
    """算出项目实际启用集合：声明项 - 禁用项 + 依赖闭包，并报告缺失。"""
    data = load()
    key = _proj_key(pid)
    p = data["projects"].get(key)
    if p is None:
        return {"ok": False, "error": f"没有这个项目配置: {pid}"}
    known = set(all_skill_names())
    declared = _as_list(p.get("skills"))
    disabled = set(_as_list(p.get("disabled")))
    missing = [s for s in declared if s not in known]

    enabled, pulled = [], []
    for s in declared:
        if s in disabled or s not in known:
            continue
        enabled.append(s)
        for dep in _topo_order(s, skill_meta(s, data)["depends_on"], known):
            if dep not in enabled and dep not in disabled:
                enabled.append(dep)
                pulled.append(dep)

    return {"ok": True, "id": key,
            "declared": declared, "disabled": sorted(disabled),
            "enabled": enabled, "pulled_by_dependencies": pulled,
            "missing": missing,
            "recommend": _as_list(p.get("recommend"))}


def set_project(pid: str, name: str = "", path: str = "", skills: list | None = None,
                disabled: list | None = None, recommend: list | None = None,
                notes: str | None = None) -> dict:
    """写入项目配置。传 None 的字段保持原值。"""
    data = load()
    key = _proj_key(pid)
    p = data["projects"].setdefault(key, {})
    if name:
        p["name"] = name
    if path:
        p["path"] = path
    if skills is not None:
        p["skills"] = sorted({str(x).strip() for x in skills if str(x).strip()})
    if disabled is not None:
        p["disabled"] = sorted({str(x).strip() for x in disabled if str(x).strip()})
    if recommend is not None:
        p["recommend"] = sorted({str(x).strip() for x in recommend if str(x).strip()})
    if notes is not None:
        p["notes"] = notes
    save(data)
    return get_project(key)


def remove_project(pid: str) -> dict:
    data = load()
    key = _proj_key(pid)
    if key not in data["projects"]:
        return {"ok": False, "error": f"没有这个项目配置: {pid}"}
    data["projects"].pop(key)
    save(data)
    return {"ok": True, "removed": key}


def export_project(pid: str) -> dict:
    """导出成可移植 JSON：只带 skill 名字，导入方按自己的中心库解析。"""
    r = get_project(pid, resolve=False)
    if not r.get("ok"):
        return r
    return {"ok": True, "format": "skills-manager/project-profile@1", "profile": {
        "id": r["id"], "name": r["name"], "path": r["path"],
        "skills": r["skills"], "disabled": r["disabled"], "notes": r["notes"]}}


def import_project(payload: dict, overwrite: bool = False) -> dict:
    if not isinstance(payload, dict):
        return {"ok": False, "error": "payload 必须是对象"}
    prof = payload.get("profile") if "profile" in payload else payload
    if not isinstance(prof, dict) or not prof.get("id"):
        return {"ok": False, "error": "缺少 profile.id"}
    data = load()
    key = _proj_key(str(prof["id"]))
    if key in data["projects"] and not overwrite:
        return {"ok": False, "error": f"项目配置已存在: {key}（overwrite=true 才覆盖）"}
    known = set(all_skill_names())
    skills = _as_list(prof.get("skills"))
    return set_project(key, name=str(prof.get("name") or key), path=str(prof.get("path") or ""),
                       skills=skills, disabled=_as_list(prof.get("disabled")),
                       notes=prof.get("notes") or "") | {
        "imported": key, "missing": [s for s in skills if s not in known]}


def recommend_for_path(path: str, limit: int = 15) -> dict:
    """按项目目录里的真实信号推荐技能：依赖清单 + 文件类型 + 关键词。"""
    root = Path(path).expanduser()
    if not root.is_dir():
        return {"ok": False, "error": f"目录不存在: {path}"}
    signals: dict[str, str] = {}
    hits: list[str] = []
    for fn, mapping in _PROJECT_SIGNALS.items():
        f = root / fn
        if not f.is_file():
            continue
        try:
            text = _read_text(f).lower()
        except OSError:
            continue
        for kw, cat in mapping.items():
            if kw in text:
                signals.setdefault(cat, f"{fn}:{kw}")
                hits.append(f"{fn}:{kw}")
    exts: dict[str, int] = {}
    try:
        for f in root.rglob("*"):
            if not f.is_file() or any(p in f.parts for p in
                                      ("node_modules", ".git", "__pycache__", "venv", ".venv", "dist", "build")):
                continue
            exts[f.suffix.lower()] = exts.get(f.suffix.lower(), 0) + 1
            if len(exts) > 40:
                break
    except OSError:
        pass
    if exts.get(".tsx") or exts.get(".jsx"):
        signals.setdefault("frontend", "source:tsx/jsx")
    if exts.get(".py"):
        signals.setdefault("software-engineering", "source:py")
    if exts.get(".blend"):
        signals.setdefault("3d-rendering", "source:blend")

    data = load()
    # 弱信号（只有文件扩展名）不该和强信号（依赖清单里真的写了某个库）等权
    strong_cats = {c for c, src in signals.items() if not src.startswith("source:")}
    ranked = []
    for nm in all_skill_names():
        m = skill_meta(nm, data)
        if m is None:
            continue
        cats = set(m["categories"])
        score = 0.0
        for c in cats & set(signals):
            score += 3.0 if c in strong_cats else 1.0
        # 分类越集中越相关：命中 1 个分类的项目通用技能，
        # 应当排在同时沾了 3 个分类的宽泛技能后面
        if cats:
            score *= 1.0 / (1.0 + 0.35 * (len(cats) - 1))
        hay = (m["name"] + " " + m["title"] + " " + m["description"]).lower()
        for h in hits:
            kw = h.split(":", 1)[1]
            if kw in hay:
                score += 2.0
            else:
                for syn in _SYNONYMS.get(kw, []):
                    if syn.lower() in hay:
                        score += 1.4
                        break
        # project-only 的技能只在对应项目里有用，不进通用推荐
        if m["scope"] == "project-only":
            continue
        if score > 0:
            ranked.append((score, m))
    ranked.sort(key=lambda x: (-x[0], x[1]["name"]))
    return {"ok": True, "path": str(root), "signals": signals,
            "total": len(ranked), "recommended": [dict(_index_row(m), score=round(s, 2))
                                                  for s, m in ranked[:limit]]}


# ---------------------------------------------------------------- 自动分类

def suggest_categories(name: str) -> list[str]:
    """给一个 skill 建议分类。

    优先级：人工覆盖表 > 关键词（strong 命中即算，weak 至少两个）。
    """
    m = skill_meta(name)
    if m is None:
        return []
    if m["name"] in _CATEGORY_OVERRIDES:
        return list(_CATEGORY_OVERRIDES[m["name"]])
    hay = " ".join([m["name"], m["title"], m["description"], " ".join(m["tags"])]).lower()
    out = []
    for cid, rule in _CATEGORY_KEYWORDS.items():
        strong = sum(1 for k in rule.get("strong", []) if k.lower() in hay)
        weak = sum(1 for k in rule.get("weak", []) if k.lower() in hay)
        if strong >= 1 or weak >= 2:
            out.append(cid)
    return out


def seed_catalog(overwrite: bool = False) -> dict:
    """把 frontmatter 里已有的 tags/version/upstream 落进 catalog，并补上分类。

    自动分类标记 categories_auto=true；人工覆盖表里的条目标记 categories_auto=false，
    后续再跑 seed 也不会改写。
    """
    data = load()
    known = set(all_skill_names())
    auto = manual = uncategorized = 0
    for nm in sorted(known):
        m = skill_meta(nm, data)
        if m is None:
            continue
        e = data["skills"].setdefault(nm, {})
        if not e.get("tags") and m["tags"]:
            e["tags"] = m["tags"]
        if not e.get("upstream") and m["upstream"]:
            e["upstream"] = m["upstream"]
        if e.get("categories") and not e.get("categories_auto") and not overwrite:
            manual += 1
            continue  # 人工分类，不动
        sug = suggest_categories(nm)
        if sug:
            e["categories"] = sug
            e["categories_auto"] = nm not in _CATEGORY_OVERRIDES
            if e["categories_auto"]:
                auto += 1
            else:
                manual += 1
        elif not e.get("categories"):
            uncategorized += 1
    save(data)
    return {"ok": True, "skills": len(known), "auto_categorized": auto,
            "manual": manual, "uncategorized": uncategorized, "file": str(CATALOG_FILE)}


def set_skill_meta(name: str, categories: list | None = None, tags: list | None = None,
                   depends_on: list | None = None, upstream: dict | None = None,
                   notes: str | None = None) -> dict:
    """人工覆盖元数据。传了 categories 就视为人工分类，取消 auto 标记。"""
    d = skill_dir(name)
    if d is None:
        return {"ok": False, "error": f"中心库没有这个 skill: {name}"}
    data = load()
    e = _entry(d.name, data)
    if categories is not None:
        e["categories"] = sorted({str(x).strip() for x in categories if str(x).strip()})
        e["categories_auto"] = False
    if tags is not None:
        e["tags"] = sorted({str(x).strip() for x in tags if str(x).strip()})
    if depends_on is not None:
        e["depends_on"] = sorted({str(x).strip() for x in depends_on if str(x).strip()})
    if upstream is not None:
        e["upstream"] = upstream
    if notes is not None:
        e["notes"] = notes
    save(data)
    m = skill_meta(d.name, data)
    return {"ok": True, "skill": _index_row(m, full_desc=True) if m else None}


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "seed"
    if cmd == "seed":
        print(json.dumps(seed_catalog(), ensure_ascii=False, indent=2))
    elif cmd == "categories":
        print(json.dumps(categories_overview(), ensure_ascii=False, indent=2))
    elif cmd == "validate":
        print(json.dumps(validate_all(), ensure_ascii=False, indent=2))
    elif cmd == "duplicates":
        print(json.dumps(detect_duplicates(), ensure_ascii=False, indent=2))
    else:
        print("用法: python catalog.py [seed|categories|validate|duplicates]", file=sys.stderr)
        sys.exit(2)
