# -*- coding: utf-8 -*-
"""用 GitHub Contents API 同步（git push 因代理/SSL 失败时的兜底）

用法: python sync.py [提交说明]
不传说明时用本地最新 commit 的 message。
"""
import base64, json, subprocess, sys
from pathlib import Path

ROOT = Path(r"D:\devtool-hub")
REPO = "gjh66699/skills-manager"
BRANCH = "main"

# 要同步的文件：全部源码与文档，排除运行时数据
SKIP_DIRS = {".git", "backup", "logs", "tmp", "__pycache__", "node_modules"}
SKIP_NAMES = {"agents.json", "custom_agents.json", "server.log"}
SKIP_PREFIX = ("shot-", "_", ".")


def should_sync(p: Path) -> bool:
    rel = p.relative_to(ROOT)
    if any(part in SKIP_DIRS for part in rel.parts):
        return False
    if p.name in SKIP_NAMES:
        return False
    if p.name.startswith(SKIP_PREFIX):
        return False
    if p.suffix in (".pyc", ".bak", ".log"):
        return False
    return True


def gh(*args, input_text=None, timeout=60):
    return subprocess.run(["gh"] + list(args), input=input_text,
                          capture_output=True, text=True, encoding="utf-8",
                          timeout=timeout)


msg = sys.argv[1] if len(sys.argv) > 1 else ""
if not msg:
    r = subprocess.run(["git", "log", "-1", "--pretty=%s"], cwd=str(ROOT),
                       capture_output=True, text=True, encoding="utf-8")
    msg = r.stdout.strip() or "chore: sync"

files = sorted(p for p in ROOT.rglob("*") if p.is_file() and should_sync(p))
print(f"同步 {len(files)} 个文件 → {REPO}@{BRANCH}")
print(f"提交说明: {msg}\n")

ok, fail, changed = [], [], 0
for f in files:
    rel = f.relative_to(ROOT).as_posix()
    r = gh("api", f"repos/{REPO}/contents/{rel}", "--jq", ".sha")
    remote_sha = r.stdout.strip() if r.returncode == 0 else ""

    # 本地内容哈希与远程一致就跳过（git blob 对象哈希）
    raw = f.read_bytes()
    local_b64 = base64.b64encode(raw).decode()
    if remote_sha:
        import hashlib
        blob = b"blob " + str(len(raw)).encode() + b"\0" + raw
        if hashlib.sha1(blob).hexdigest() == remote_sha:
            continue

    payload = {"message": msg, "content": local_b64, "branch": BRANCH}
    if remote_sha:
        payload["sha"] = remote_sha
    p = gh("api", "--method", "PUT", f"repos/{REPO}/contents/{rel}",
           "--input", "-", input_text=json.dumps(payload), timeout=120)
    if p.returncode == 0:
        ok.append(rel); changed += 1
        print(f"  ↑ {rel}")
    else:
        fail.append((rel, (p.stderr or p.stdout)[:120]))
        print(f"  ✗ {rel}: {(p.stderr or p.stdout)[:90]}")

print(f"\n更新 {changed} 个 | 未变 {len(files) - changed - len(fail)} 个 | 失败 {len(fail)} 个")
if fail:
    for rel, e in fail:
        print(f"  {rel}: {e}")
    sys.exit(1)
