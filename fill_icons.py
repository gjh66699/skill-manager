# -*- coding: utf-8 -*-
"""为所有 agent 补齐图标：优先从本机 exe 提取，找不到的生成品牌色字母图标"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\devtool-hub")
import hub
from PIL import Image, ImageDraw, ImageFont

ICON_DIR = Path(r"D:\devtool-hub\icons")
ICON_DIR.mkdir(exist_ok=True)

# 硬编码的已知 exe（自动扫描覆盖不到的）
KNOWN_EXE = {
    "workbuddy": Path(r"D:\WorkBuddy-CN\versions\5.12.3\WorkBuddy-app.exe"),
    "trae-cn": Path(r"C:\Users\gjh66\AppData\Local\Programs\Trae CN\Trae CN.exe"),
    "opencode": Path(r"C:\Users\gjh66\AppData\Local\Programs\ai.opencode.desktop\OpenCode.exe"),
    "antigravity": Path(r"C:\Users\gjh66\AppData\Local\Programs\antigravity\Antigravity.exe"),
}

# 品牌色（用于生成字母图标）
BRAND = {
    "claude": ("#D97757", "C"), "claude-desktop": ("#D97757", "C"),
    "codex": ("#10A37F", "◎"), "copilot": ("#8957E5", "G"),
    "cursor": ("#000000", "▰"), "windsurf": ("#09B6A2", "W"),
    "gemini": ("#4285F4", "✦"), "qwen": ("#615CED", "Q"),
    "qoder": ("#FF6B35", "Q"), "qoder-cn": ("#FF6B35", "Q"),
    "codebuddy": ("#0052D9", "C"), "commandcode": ("#F97316", "⌘"),
    "factory": ("#1F2937", "F"), "junie": ("#7C3AED", "J"),
    "zed": ("#084CCF", "Z"), "kiro": ("#FF9900", "K"),
    "cline": ("#4A90D9", "C"), "roo": ("#7B61FF", "R"),
    "continue": ("#1A1A1A", "▶"), "goose": ("#F5A623", "G"),
    "amp": ("#F55036", "A"), "mavis": ("#8B5CF6", "M"),
    "dsh": ("#0EA5E9", "D"), "stepcode": ("#22C55E", "S"),
    "zcode": ("#6366F1", "Z"), "minimax": ("#E8352E", "M"),
    "workbuddy-ai": ("#22D3EE", "W"), "agents": ("#64748B", "."),
    "qoderwork": ("#FF6B35", "Q"), "qoderworkcn": ("#FF6B35", "Q"),
}


def _font(size):
    for name in ("msyhbd.ttc", "msyh.ttc", "segoeuib.ttf", "arialbd.ttf"):
        for base in (Path(r"C:\Windows\Fonts"), Path.home() / "AppData/Local/Microsoft/Windows/Fonts"):
            f = base / name
            if f.is_file():
                try:
                    return ImageFont.truetype(str(f), size)
                except OSError:
                    pass
    return ImageFont.load_default()


def make_letter_icon(text, color, size=128):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = int(size * 0.24)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=r, fill=color)
    # 顶部高光，避免死板
    d.rounded_rectangle([0, 0, size - 1, int(size * 0.5)], radius=r,
                        fill=None, outline=(255, 255, 255, 26), width=max(1, size // 96))
    f = _font(int(size * 0.46))
    ch = text[:1]
    bbox = d.textbbox((0, 0), ch, font=f)
    w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    d.text(((size - w) / 2 - bbox[0], (size - h) / 2 - bbox[1]), ch,
           font=f, fill=(255, 255, 255, 240))
    return img


def find_exe_for(agent):
    aid = agent["id"]
    if aid in KNOWN_EXE and KNOWN_EXE[aid].is_file():
        return KNOWN_EXE[aid]
    # agent 根目录里的 exe
    try:
        root = Path(agent["root"])
        for e in root.iterdir():
            if e.is_file() and e.suffix.lower() == ".exe":
                low = e.stem.lower()
                if not any(b in low for b in ("unins", "installer", "setup", "update", "crash")):
                    return e
    except (OSError, StopIteration):
        pass
    # 按扫描逻辑找
    for base in hub._scan_bases():
        try:
            subs = list(base.iterdir())
        except (OSError, PermissionError):
            continue
        for d in subs:
            if not d.is_dir():
                continue
            key = d.name.lower().replace(" ", "-")
            if any(x in key for x in ("updater", "installer", "setup", "-switch")):
                continue
            if aid.replace("-", "") in key.replace("-", "") or \
               key.replace("-", "").startswith(aid.replace("-", "")[:5]):
                exe = hub._find_app_exe(d)
                if exe:
                    return exe
    return None


def main():
    state = hub.scan()
    agents = state["agents"]
    print(f"共 {len(agents)} 个 agent\n")

    result = {"extracted": [], "generated": [], "kept": [], "failed": []}
    for a in agents:
        aid = a["id"]
        dest = ICON_DIR / f"{aid}.png"
        if dest.is_file():
            result["kept"].append(aid)
            continue

        exe = find_exe_for(a)
        if exe:
            if hub.extract_exe_icon(exe, dest_name=aid):
                result["extracted"].append((aid, exe.name))
                print(f"  ✓ {aid:14} 提取自 {exe.name}")
                continue

        # 兜底：品牌色字母图标
        color, ch = BRAND.get(aid, ("#475569", aid[:1].upper()))
        make_letter_icon(ch, color).save(dest, "PNG")
        result["generated"].append(aid)
        print(f"  ○ {aid:14} 生成字母图标")

    print()
    print(f"提取 {len(result['extracted'])} | 生成 {len(result['generated'])} | "
          f"已有 {len(result['kept'])} | 失败 {len(result['failed'])}")
    print("\n已有图标:", ", ".join(sorted(result["kept"])))
    if result["generated"]:
        print("新生成:", ", ".join(result["generated"]))


if __name__ == "__main__":
    main()
