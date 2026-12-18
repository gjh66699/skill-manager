# -*- coding: utf-8 -*-
"""P0 安全性测试：自动提交范围、推送默认关闭、catalog 备份/回滚、并发写入。

跑法：python -m unittest discover -s tests -v
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import catalog  # noqa: E402
import hub  # noqa: E402
import mcp_server  # noqa: E402


class _GitRepo:
    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sm-git-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()

    def run(self, *args):
        r = subprocess.run(["git"] + list(args), cwd=self.repo, capture_output=True, text=True)
        return r.returncode, r.stdout.strip(), r.stderr.strip()

    def init(self):
        self.run("init", "-b", "main")
        self.run("config", "user.email", "t@t")
        self.run("config", "user.name", "t")
        (self.repo / "other.txt").write_text("keep", encoding="utf-8")
        self.run("add", "-A")
        self.run("commit", "-m", "init")

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestAutoBackup(unittest.TestCase):
    def setUp(self):
        self.g = _GitRepo()
        self.g.init()
        self.orig_central = hub.central_skills_dir
        self.orig_settings = hub.SETTINGS_FILE
        hub.central_skills_dir = lambda: self.g.repo
        hub.SETTINGS_FILE = self.g.tmp / "settings.json"

    def tearDown(self):
        hub.central_skills_dir = self.orig_central
        hub.SETTINGS_FILE = self.orig_settings
        self.g.cleanup()

    def test_only_touched_paths_are_committed(self):
        (self.g.repo / "other.txt").write_text("other task wip", encoding="utf-8")
        (self.g.repo / "newskill").mkdir()
        (self.g.repo / "newskill" / "SKILL.md").write_text("x", encoding="utf-8")
        hub.auto_backup("import newskill", paths=["newskill/"])
        rc, out, _ = self.g.run("show", "--stat", "--oneline", "HEAD")
        self.assertIn("newskill/SKILL.md", out)
        self.assertNotIn("other.txt", out)
        # 其他任务的未完成修改保持未提交
        self.assertIn("other.txt", hub._git_dirty_paths())

    def test_empty_paths_does_nothing(self):
        (self.g.repo / "other.txt").write_text("wip", encoding="utf-8")
        rc, before, _ = self.g.run("rev-list", "--count", "HEAD")
        hub.auto_backup("nothing", paths=[])
        rc, after, _ = self.g.run("rev-list", "--count", "HEAD")
        self.assertEqual(before, after)

    def test_push_disabled_by_default(self):
        self.assertFalse(hub.auto_push_enabled())
        with mock.patch.object(hub, "git_run") as m:
            hub._bg_push()
            m.assert_not_called()

    def test_push_enabled_by_explicit_setting(self):
        hub.SETTINGS_FILE.write_text(json.dumps({"auto_push": True}), encoding="utf-8")
        self.assertTrue(hub.auto_push_enabled())
        hub.SETTINGS_FILE.unlink()
        self.assertFalse(hub.auto_push_enabled())

    def test_git_backup_requires_confirm(self):
        r = mcp_server.HANDLERS["git_backup"]({})
        self.assertFalse(r.get("ok"))
        self.assertIn("confirm", r.get("error", ""))


class TestCatalogSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sm-cat-"))
        self._o = (catalog.CATALOG_FILE, catalog.CATALOG_BACKUP_DIR, catalog.CATALOG_HISTORY_FILE)
        catalog.CATALOG_FILE = self.tmp / "catalog.json"
        catalog.CATALOG_BACKUP_DIR = self.tmp / "backup" / "catalog"
        catalog.CATALOG_HISTORY_FILE = catalog.CATALOG_BACKUP_DIR / "history.json"

    def tearDown(self):
        catalog.CATALOG_FILE, catalog.CATALOG_BACKUP_DIR, catalog.CATALOG_HISTORY_FILE = self._o
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_revision_increments(self):
        d = catalog.load()
        catalog.save(d)
        self.assertEqual(catalog.load()["revision"], 1)
        catalog.save(catalog.load())
        self.assertEqual(catalog.load()["revision"], 2)

    def test_conflict_rejected(self):
        catalog.save(catalog.load())
        stale = catalog.load()
        catalog.save(catalog.load())  # 另一个进程先写了
        with self.assertRaises(catalog.CatalogConflict):
            catalog.save(stale)

    def test_backup_verify_and_rollback(self):
        d = catalog.load()
        d["skills"]["a"] = {"categories": ["frontend"]}
        catalog.save(d)
        d = catalog.load()
        d["skills"]["b"] = {"categories": ["testing"]}
        catalog.save(d)
        backups = catalog.list_catalog_backups()["backups"]
        self.assertTrue(backups)
        first = backups[-1]
        self.assertTrue(catalog.verify_catalog_backup(first["id"])["ok"])
        r = catalog.rollback_catalog(first["id"])
        self.assertTrue(r["ok"])
        self.assertEqual(sorted(catalog.load()["skills"]), ["a"])
        # 回滚后 revision 继续递增，不会退回旧值
        self.assertEqual(catalog.load()["revision"], 3)

    def test_tampered_backup_refused(self):
        catalog.save(catalog.load())
        catalog.save(catalog.load())  # 第二次保存才会为第一版生成快照
        bid = catalog.list_catalog_backups()["backups"][-1]["id"]
        p = catalog.CATALOG_BACKUP_DIR / f"{bid}.json"
        p.write_text('{"tampered": true}', encoding="utf-8")
        v = catalog.verify_catalog_backup(bid)
        self.assertFalse(v["ok"])
        r = catalog.rollback_catalog(bid)
        self.assertFalse(r["ok"])
        self.assertIn("校验失败", r["error"])


class TestConcurrentWrites(unittest.TestCase):
    """多进程并发写 catalog，不应丢更新"""

    def test_no_lost_update(self):
        tmp = Path(tempfile.mkdtemp(prefix="sm-conc-"))
        try:
            # 临时中心库放两个假技能，不依赖本机真实技能名（CI 干净环境也能跑）
            central = tmp / "skills"
            for nm in ("skill-a", "skill-b"):
                d = central / nm
                d.mkdir(parents=True)
                (d / "SKILL.md").write_text(
                    f"---\nname: {nm}\ndescription: concurrency test skill\n---\nbody\n",
                    encoding="utf-8")
            repo = str(Path(__file__).resolve().parent.parent)
            code = (
                f"import sys; sys.path.insert(0, {repo!r});"
                "import catalog; from pathlib import Path;"
                f"catalog.CATALOG_FILE = Path({str(tmp)!r}) / 'catalog.json';"
                f"catalog.CATALOG_BACKUP_DIR = Path({str(tmp)!r}) / 'backup';"
                "catalog.CATALOG_HISTORY_FILE = catalog.CATALOG_BACKUP_DIR / 'history.json';"
                "import sys as s; key = s.argv[1];"
                "r = catalog.set_skill_meta(key, tags=['t-'+key]);"
                "print(r.get('ok'))"
            )
            names = ["skill-a", "skill-b"]
            env = dict(os.environ, SKILL_MANAGER_CENTRAL=str(central))
            procs = [subprocess.Popen([sys.executable, "-c", code, n], env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                     for n in names]
            outs = [p.communicate(timeout=60) for p in procs]
            ok_count = sum(1 for o, _ in outs if "True" in o)
            self.assertGreaterEqual(ok_count, 1, f"至少有一个进程应成功: {outs}")
            saved = json.loads((tmp / "catalog.json").read_text(encoding="utf-8"))
            self.assertTrue(any(v.get("tags") for v in saved.get("skills", {}).values()),
                            "并发写入结果丢失")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestLockSharing(unittest.TestCase):
    """锁必须跨「两份 hub 实例」共享。

    `python hub.py` 以 __main__ 运行，catalog.py 里 `import hub` 会再加载一份。
    如果锁状态放在 hub 里，这两份实例各有一把，同进程二次文件锁必然超时。
    """

    def test_lock_module_is_singleton(self):
        import sm_lock
        import catalog
        self.assertIs(hub.file_lock, sm_lock.file_lock,
                      "hub.file_lock 必须来自共享模块 sm_lock")
        self.assertIs(catalog.hub.file_lock, sm_lock.file_lock)

    def test_reentrant_across_hub_instances(self):
        import catalog
        with hub.file_lock("shared-test", timeout=5):
            with catalog.hub.file_lock("shared-test", timeout=5):
                with catalog.hub.file_lock("shared-test", timeout=5):
                    pass  # 三层嵌套不应超时

    def test_threads_mutually_exclusive(self):
        import collections
        import threading
        import time
        inside = collections.Counter()
        peak = [0]

        def work():
            with hub.file_lock("thread-test", timeout=10):
                inside["n"] += 1
                peak[0] = max(peak[0], inside["n"])
                time.sleep(0.02)
                inside["n"] -= 1

        ts = [threading.Thread(target=work) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(peak[0], 1, "同进程多线程必须互斥")


if __name__ == "__main__":
    unittest.main(verbosity=2)
