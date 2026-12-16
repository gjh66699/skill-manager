# -*- coding: utf-8 -*-
"""catalog 逻辑元数据层的自检。

跑法：python -m unittest discover -s tests -v

只用标准库。重点守住三件事：
1. frontmatter 解析不能把正文当元数据，也不能丢多行描述；
2. L3 读资源不能被路径穿越逃出 skill 目录；
3. 写入 catalog 不能污染真实文件 —— 测试全程用临时目录。
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import catalog  # noqa: E402


class TestFrontmatter(unittest.TestCase):
    def test_basic(self):
        fm, body = catalog.parse_frontmatter(
            '---\nname: demo\ndescription: "a demo"\n---\n# Title\n\ntext'
        )
        self.assertEqual(fm["name"], "demo")
        self.assertEqual(fm["description"], "a demo")
        self.assertIn("# Title", body)

    def test_bom_is_stripped(self):
        fm, _ = catalog.parse_frontmatter("\ufeff---\nname: demo\n---\nbody")
        self.assertEqual(fm["name"], "demo")

    def test_inline_list(self):
        fm, _ = catalog.parse_frontmatter('---\ntags: [a, "b c", d]\n---\nx')
        self.assertEqual(fm["tags"], ["a", "b c", "d"])

    def test_block_list(self):
        fm, _ = catalog.parse_frontmatter("---\ntags:\n  - one\n  - two\n---\nx")
        self.assertEqual(fm["tags"], ["one", "two"])

    def test_folded_scalar(self):
        fm, _ = catalog.parse_frontmatter(
            "---\ndescription: >\n  line one\n  line two\n---\nx"
        )
        self.assertEqual(fm["description"], "line one line two")

    def test_nested_mapping(self):
        fm, _ = catalog.parse_frontmatter(
            '---\nname: demo\nmetadata:\n  version: "1.2.3"\n  scope: project-only\n---\nx'
        )
        self.assertEqual(fm["metadata"]["version"], "1.2.3")
        self.assertEqual(fm["metadata"]["scope"], "project-only")

    def test_inline_comment(self):
        fm, _ = catalog.parse_frontmatter("---\nname: demo # note\n---\nx")
        self.assertEqual(fm["name"], "demo")

    def test_no_frontmatter(self):
        fm, body = catalog.parse_frontmatter("# Just a heading\n")
        self.assertEqual(fm, {})
        self.assertIn("Just a heading", body)

    def test_unterminated_frontmatter(self):
        fm, body = catalog.parse_frontmatter("---\nname: demo\nno end marker")
        self.assertEqual(fm, {})
        self.assertTrue(body.startswith("---"))


class TestHelpers(unittest.TestCase):
    def test_as_list(self):
        self.assertEqual(catalog._as_list(None), [])
        self.assertEqual(catalog._as_list("a, b"), ["a", "b"])
        self.assertEqual(catalog._as_list(["a", " b "]), ["a", "b"])

    def test_tokenize_keeps_whole_and_bigrams(self):
        toks = catalog._tokenize("相机标定")
        self.assertIn("相机标定", toks)
        self.assertIn("相机", toks)
        self.assertIn("机标", toks)

    def test_tokenize_dedupes(self):
        toks = catalog._tokenize("react react")
        self.assertEqual(len(toks), len(set(toks)))

    def test_synonym_expansion(self):
        words = [w for w, _ in catalog._expand_token("三维")]
        self.assertIn("3d", words)

    def test_proj_key(self):
        self.assertEqual(catalog._proj_key("My Project!"), "my-project")
        self.assertEqual(catalog._proj_key(""), "default")


class TestResourcePathSafety(unittest.TestCase):
    """L3 读取必须锁在 skill 目录内"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cat-test-"))
        self.skill = self.tmp / "demo"
        (self.skill / "references").mkdir(parents=True)
        (self.skill / "SKILL.md").write_text(
            "---\nname: demo\ndescription: a demo skill for tests\n---\nbody", encoding="utf-8")
        (self.skill / "references" / "note.md").write_text("hello", encoding="utf-8")
        (self.tmp / "outside.txt").write_text("secret", encoding="utf-8")
        self._orig = catalog.skill_dir
        catalog.skill_dir = lambda name: self.skill if name == "demo" else None

    def tearDown(self):
        catalog.skill_dir = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_reads_inside(self):
        r = catalog.read_resource("demo", "references/note.md")
        self.assertTrue(r["ok"])
        self.assertEqual(r["content"], "hello")

    def test_rejects_parent_escape(self):
        for bad in ("../outside.txt", "..\\outside.txt", "references/../../outside.txt"):
            with self.subTest(path=bad):
                r = catalog.read_resource("demo", bad)
                self.assertFalse(r["ok"], f"{bad} 不应被读取")

    def test_rejects_absolute(self):
        r = catalog.read_resource("demo", str(self.tmp / "outside.txt"))
        self.assertFalse(r["ok"])

    def test_rejects_empty(self):
        self.assertFalse(catalog.read_resource("demo", "")["ok"])

    def test_truncation_reports_offset(self):
        (self.skill / "references" / "long.md").write_text("x" * 5000, encoding="utf-8")
        r = catalog.read_resource("demo", "references/long.md", max_chars=1000)
        self.assertTrue(r["truncated"])
        self.assertEqual(r["next_offset"], 1000)
        self.assertEqual(r["returned_chars"], 1000)

    def test_instructions_strips_frontmatter(self):
        r = catalog.skill_instructions("demo")
        self.assertTrue(r["ok"])
        self.assertNotIn("---", r["instructions"])
        self.assertIn("body", r["instructions"])

    def test_unknown_skill(self):
        self.assertFalse(catalog.read_resource("nope", "x.md")["ok"])
        self.assertFalse(catalog.skill_instructions("nope")["ok"])


class TestValidate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cat-val-"))
        self._orig = catalog.skill_dir
        self._meta = catalog.skill_meta

    def tearDown(self):
        catalog.skill_dir = self._orig
        catalog.skill_meta = self._meta
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make(self, text):
        d = self.tmp / "demo"
        d.mkdir(exist_ok=True)
        (d / "SKILL.md").write_text(text, encoding="utf-8")
        catalog.skill_dir = lambda name: d if name == "demo" else None
        catalog.skill_meta = lambda name, data=None: {
            "name": "demo", "scope": None, "depends_on": [], "upstream": None}
        return d

    def test_valid(self):
        self._make("---\nname: demo\ndescription: a demo skill used for tests\n---\nbody")
        r = catalog.validate_skill("demo")
        self.assertTrue(r["ok"], r["errors"])

    def test_missing_frontmatter(self):
        self._make("# no frontmatter here\n")
        r = catalog.validate_skill("demo")
        self.assertFalse(r["ok"])

    def test_missing_description(self):
        self._make("---\nname: demo\n---\nbody")
        r = catalog.validate_skill("demo")
        self.assertFalse(r["ok"])

    def test_name_mismatch_warns(self):
        self._make("---\nname: other\ndescription: a demo skill used for tests\n---\nbody")
        r = catalog.validate_skill("demo")
        self.assertTrue(any("目录名" in w for w in r["warnings"]))

    def test_broken_relative_link_warns(self):
        self._make("---\nname: demo\ndescription: a demo skill used for tests\n---\n"
                   "see [x](references/missing.md)")
        r = catalog.validate_skill("demo")
        self.assertTrue(any("不存在" in w for w in r["warnings"]))

    def test_link_outside_dir_warns(self):
        self._make("---\nname: demo\ndescription: a demo skill used for tests\n---\n"
                   "see [x](../../etc/passwd)")
        r = catalog.validate_skill("demo")
        self.assertTrue(any("之外" in w for w in r["warnings"]))


class TestCatalogStorage(unittest.TestCase):
    """写入必须原子、且不碰真实 catalog.json"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cat-store-"))
        self._orig = catalog.CATALOG_FILE
        catalog.CATALOG_FILE = self.tmp / "catalog.json"

    def tearDown(self):
        catalog.CATALOG_FILE = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_missing_file_returns_empty(self):
        d = catalog.load()
        self.assertEqual(d["skills"], {})
        self.assertEqual(d["projects"], {})

    def test_roundtrip(self):
        data = catalog.load()
        data["skills"]["x"] = {"categories": ["frontend"]}
        catalog.save(data)
        self.assertEqual(catalog.load()["skills"]["x"]["categories"], ["frontend"])

    def test_corrupt_file_falls_back(self):
        catalog.CATALOG_FILE.write_text("{not json", encoding="utf-8")
        self.assertEqual(catalog.load()["skills"], {})

    def test_save_leaves_no_tmp(self):
        catalog.save(catalog.load())
        leftovers = list(self.tmp.glob("*.tmp"))
        self.assertEqual(leftovers, [])

    def test_project_lifecycle(self):
        r = catalog.set_project("demo", name="Demo", skills=["a", "b"])
        self.assertTrue(r["ok"])
        self.assertEqual(catalog.list_projects()["total"], 1)
        e = catalog.export_project("demo")
        self.assertEqual(e["format"], "skills-manager/project-profile@1")
        self.assertTrue(catalog.remove_project("demo")["ok"])
        self.assertEqual(catalog.list_projects()["total"], 0)

    def test_import_refuses_overwrite_by_default(self):
        catalog.set_project("demo", skills=["a"])
        payload = {"profile": {"id": "demo", "skills": ["b"]}}
        self.assertFalse(catalog.import_project(payload)["ok"])
        self.assertTrue(catalog.import_project(payload, overwrite=True)["ok"])

    def test_unknown_project(self):
        self.assertFalse(catalog.get_project("nope")["ok"])


class TestReadOnlyAdapter(unittest.TestCase):
    """只读适配器不得暴露任何写工具"""

    def test_allowlist_is_all_readonly(self):
        import mcp_server
        by_name = {t["name"]: t for t in mcp_server.TOOLS}
        src = Path(__file__).resolve().parent.parent / "mcp_readonly.py"
        text = src.read_text(encoding="utf-8")
        # 白名单里的名字必须都能在工具表里找到，且都标了只读
        import re
        block = text.split("ALLOW = frozenset({", 1)[1].split("})", 1)[0]
        names = set(re.findall(r'"([a-z_]+)"', block))
        self.assertTrue(names, "白名单解析失败")
        for n in names:
            with self.subTest(tool=n):
                self.assertIn(n, by_name, f"{n} 不存在")
                self.assertTrue(by_name[n]["annotations"]["readOnlyHint"],
                                f"{n} 不是只读工具，不能进只读白名单")

    def test_no_write_tools_in_allowlist(self):
        import mcp_server
        src = Path(__file__).resolve().parent.parent / "mcp_readonly.py"
        text = src.read_text(encoding="utf-8")
        block = text.split("ALLOW = frozenset({", 1)[1].split("})", 1)[0]
        for n in set(__import__("re").findall(r'"([a-z_]+)"', block)):
            with self.subTest(tool=n):
                self.assertNotIn(n, mcp_server.hub.WRITE_ACTIONS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
