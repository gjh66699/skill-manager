# -*- coding: utf-8 -*-
"""P2：渐进式加载的统计口径与完整流程复现。

跑法：python -m unittest discover -s tests -v

三个重点：
1. 三种口径（字符 / UTF-8 字节 / 估算 Token）必须分别报告，不能混用；
2. 完整流程必须真的跑通：发现 → 加载 → 截断续读 → 读参考资源；
3. 续读必须无重叠、无缺口地拼回完整正文。
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import catalog  # noqa: E402
import measure_loading  # noqa: E402
import mcp_server  # noqa: E402

SKILL = "agent-context-protocol"
RESOURCE = "references/task-brief.md"


def _local_skill_ready():
    """本机中心库是否有完整的 agent-context-protocol；CI 干净环境没有就跳过。"""
    try:
        d = catalog.skill_dir(SKILL)
    except Exception:
        return False
    if d is None:
        return False
    return ((d / "SKILL.md").is_file()
            and (d / "references" / "task-brief.md").is_file()
            and (d / "scripts" / "check_brief.py").is_file())


HAS_LOCAL_SKILL = _local_skill_ready()
SKIP_LOCAL = f"本机中心库没有 {SKILL}（CI 干净环境跳过）"


@unittest.skipUnless(HAS_LOCAL_SKILL, SKIP_LOCAL)
class TestMeasurementUnits(unittest.TestCase):
    """三种口径必须分开，不能只报一个数"""

    @classmethod
    def setUpClass(cls):
        cls.r = measure_loading.measure(SKILL, RESOURCE)

    def test_flow_reports_three_units(self):
        for step in self.r["flow"]:
            with self.subTest(step=step["step"]):
                self.assertIn("chars", step)
                self.assertIn("utf8_bytes", step)
                self.assertIn("token_estimate_low", step)
                self.assertIn("token_estimate_high", step)

    def test_bytes_are_never_less_than_chars(self):
        """UTF-8 下每个字符至少 1 字节，中文 3 字节"""
        for step in self.r["flow"]:
            with self.subTest(step=step["step"]):
                self.assertGreaterEqual(step["utf8_bytes"], step["chars"])

    def test_token_estimate_is_a_range(self):
        for step in self.r["flow"]:
            with self.subTest(step=step["step"]):
                self.assertLess(step["token_estimate_low"], step["token_estimate_high"],
                                "Token 只能给估算区间，不能给单点值")

    def test_cjk_is_counted_separately(self):
        """中文技能内容必须单独计数，否则估算会系统性偏低"""
        total_cjk = sum(s["cjk"] for s in self.r["flow"])
        self.assertGreater(total_cjk, 0, "流程里应包含中文内容")

    def test_total_equals_sum_of_steps(self):
        t = self.r["flow_total"]
        for k in ("chars", "utf8_bytes", "token_estimate_low", "token_estimate_high"):
            with self.subTest(field=k):
                self.assertEqual(t[k], sum(s[k] for s in self.r["flow"]))

    def test_library_also_reports_three_units(self):
        lib = self.r["library_all_skill_md"]
        for k in ("chars", "utf8_bytes", "token_estimate_low", "token_estimate_high"):
            with self.subTest(field=k):
                self.assertIn(k, lib)
                self.assertGreater(lib[k], 0)

    def test_does_not_claim_token_savings(self):
        """必须明确声明不能把比值当成真实 Token 节省"""
        self.assertIn("do_not_claim", self.r)
        self.assertIn("估算", self.r["do_not_claim"] + self.r["method_note"])
        self.assertIn("不要", self.r["do_not_claim"])


@unittest.skipUnless(HAS_LOCAL_SKILL, SKIP_LOCAL)
class TestFullFlowReproducible(unittest.TestCase):
    """完整流程：发现 → 加载 → 截断续读 → 读参考资源"""

    def test_search_finds_the_skill(self):
        r = mcp_server.HANDLERS["search_skills"]({"query": "上下文管理 多智能体", "limit": 5})
        names = [s["name"] for s in r["skills"]]
        self.assertIn(SKILL, names, f"搜索应能找到 {SKILL}，实际 {names}")

    def test_metadata_before_body(self):
        m = mcp_server.HANDLERS["get_skill_metadata"]({"name": SKILL})
        self.assertTrue(m["ok"])
        s = m["skill"]
        self.assertNotIn("instructions", s, "L1 详情不应包含正文")
        self.assertIn("resources", s)
        self.assertIn("sources", s, "每个字段应标注来源")

    def test_instructions_truncated_then_continued(self):
        first = mcp_server.HANDLERS["get_skill_instructions"](
            {"name": SKILL, "max_chars": 1000})
        self.assertTrue(first["ok"])
        self.assertTrue(first["truncated"], "1000 字符应触发截断")
        self.assertEqual(first["next_offset"], 1000)
        self.assertEqual(first["returned_chars"], 1000)

        second = mcp_server.HANDLERS["get_skill_instructions"](
            {"name": SKILL, "max_chars": 1000, "offset": first["next_offset"]})
        self.assertTrue(second["ok"])
        self.assertEqual(second["offset"], 1000)
        # 续读不重叠
        self.assertNotEqual(first["instructions"], second["instructions"])
        self.assertFalse(second["instructions"].startswith(first["instructions"][:50]))

    def test_pagination_reassembles_full_body(self):
        """分段续读拼起来必须等于完整正文，无缺口无重叠"""
        full = mcp_server.HANDLERS["get_skill_instructions"](
            {"name": SKILL, "max_chars": 60000})
        self.assertFalse(full["truncated"])

        chunks, offset, guard = [], 0, 0
        while guard < 100:
            guard += 1
            r = mcp_server.HANDLERS["get_skill_instructions"](
                {"name": SKILL, "max_chars": 800, "offset": offset})
            chunks.append(r["instructions"])
            if not r["truncated"]:
                break
            offset = r["next_offset"]
        self.assertEqual("".join(chunks), full["instructions"],
                         "分段续读拼接结果与完整正文不一致")

    def test_resource_index_then_read(self):
        idx = mcp_server.HANDLERS["list_skill_resources"]({"name": SKILL})
        self.assertTrue(idx["ok"])
        dirs = [d["dir"] for d in idx["dirs"]]
        self.assertIn("references", dirs)
        self.assertIn("scripts", dirs)

        r = mcp_server.HANDLERS["read_skill_resource"](
            {"name": SKILL, "path": RESOURCE, "max_chars": 8000})
        self.assertTrue(r["ok"])
        self.assertEqual(r["path"], RESOURCE)
        self.assertIn("user_constraints", r["content"],
                      "task-brief.md 应包含 user_constraints 字段说明")

    def test_resource_truncation_continues(self):
        # read_resource 的 max_chars 下限是 500
        first = mcp_server.HANDLERS["read_skill_resource"](
            {"name": SKILL, "path": RESOURCE, "max_chars": 500})
        if not first["truncated"]:
            self.skipTest("该资源短于 500 字符，无截断可测")
        self.assertEqual(first["returned_chars"], 500)
        second = mcp_server.HANDLERS["read_skill_resource"](
            {"name": SKILL, "path": RESOURCE, "max_chars": 500,
             "offset": first["next_offset"]})
        self.assertTrue(second["ok"])
        self.assertEqual(second["offset"], 500)
        self.assertNotEqual(first["content"], second["content"])

    def test_path_escape_still_blocked(self):
        for bad in ("../../../hub.py", "..\\..\\hub.py"):
            with self.subTest(path=bad):
                r = mcp_server.HANDLERS["read_skill_resource"](
                    {"name": SKILL, "path": bad})
                self.assertFalse(r["ok"], f"{bad} 不应被读取")

    def test_flow_order_is_discover_then_load(self):
        """L1 必须不返回正文，L2 才返回"""
        l1 = mcp_server.HANDLERS["list_skills"]({"limit": 3})
        blob = json.dumps(l1, ensure_ascii=False)
        self.assertNotIn("# Agent context protocol", blob,
                         "L1 发现阶段不应包含 SKILL.md 正文")
        l2 = mcp_server.HANDLERS["get_skill_instructions"]({"name": SKILL, "max_chars": 3000})
        self.assertIn("# Agent context protocol", l2["instructions"])


@unittest.skipUnless(HAS_LOCAL_SKILL, SKIP_LOCAL)
class TestProtocolFieldsPresent(unittest.TestCase):
    """协议技能必须包含任务 11 要求保留的四类信息"""

    def test_brief_keeps_user_constraints_and_git(self):
        t = (catalog.skill_dir(SKILL) / "references" / "task-brief.md").read_text(encoding="utf-8")
        for field in ("user_constraints", "git_policy", "base_commit", "prior_failure"):
            with self.subTest(field=field):
                self.assertIn(field, t, f"简报格式缺 {field}")

    def test_receipt_keeps_tests_git_and_evidence(self):
        t = (catalog.skill_dir(SKILL) / "references" / "handoff.md").read_text(encoding="utf-8")
        for field in ("test_results", "git_state", "failure_evidence",
                      "user_constraints_check", "commands_run"):
            with self.subTest(field=field):
                self.assertIn(field, t, f"凭据格式缺 {field}")

    def test_ledger_documents_worktree_ownership(self):
        t = (catalog.skill_dir(SKILL) / "references" / "ledger.md").read_text(encoding="utf-8")
        self.assertIn("worktree", t.lower())
        self.assertIn("coordinator", t.lower())

    def test_validator_rejects_unauthorized_push(self):
        import subprocess
        brief = {
            "task_id": "T1", "objective": "o", "relevant_files": ["a.py"],
            "required_skills": [], "dependencies": [], "base_commit": "abc",
            "write_scope": ["a.py"],
            "acceptance": [{"condition": "c", "check": "pytest -q"}],
            "user_constraints": [{"text": "随便改", "source": "user"}],
            "git_policy": {"may_commit": True, "may_push": True, "may_create_branch": False},
        }
        script = catalog.skill_dir(SKILL) / "scripts" / "check_brief.py"
        p = subprocess.run([sys.executable, str(script), "--json", "-"],
                           input=json.dumps(brief, ensure_ascii=False),
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 1, "未授权推送必须被拒绝")
        res = json.loads(p.stdout)
        self.assertFalse(res["ok"])
        self.assertTrue(any("may_push" in e for e in res["errors"]))

    def test_validator_rejects_violated_constraint_as_done(self):
        import subprocess
        receipt = {
            "task_id": "T1", "status": "done", "changed_files": [],
            "commands_run": [], "results": {}, "acceptance_check": [], "blockers": [],
            "ledger_entries": [],
            "git_state": {"branch": "b", "base_commit": "c", "commits": [], "pushed": False},
            "test_results": [{"command": "pytest -q", "exit_code": 0}],
            "user_constraints_check": [
                {"text": "不要动 src/tracking/", "status": "violated", "how": "改了"}],
            "failure_evidence": {},
        }
        script = catalog.skill_dir(SKILL) / "scripts" / "check_brief.py"
        p = subprocess.run([sys.executable, str(script), "--json", "--receipt", "-"],
                           input=json.dumps(receipt, ensure_ascii=False),
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 1)
        res = json.loads(p.stdout)
        self.assertFalse(res["ok"])


class TestFrontmatterMultiline(unittest.TestCase):
    """frontmatter 的跨行纯文本标量（YAML 折叠标量）。

    真实上游技能里有 `description:` 换行后直接写正文的写法
    （如 vercel-labs 的 composition-patterns），解析器曾把它误当成嵌套映射。
    """

    def test_folded_plain_description(self):
        text = ("---\nname: demo-skill\ndescription:\n  first line\n  second line\n"
                "license: MIT\nmetadata:\n  author: x\n---\nbody\n")
        fm, body = catalog.parse_frontmatter(text)
        self.assertEqual(fm.get("description"), "first line second line")
        self.assertEqual(fm.get("license"), "MIT")
        self.assertEqual(fm.get("metadata"), {"author": "x"})
        self.assertEqual(body, "body")

    def test_continuation_after_inline_value(self):
        text = ("---\nname: demo\ndescription: first part\n  second part\n"
                "license: MIT\n---\n")
        fm, _ = catalog.parse_frontmatter(text)
        self.assertEqual(fm.get("description"), "first part second part")
        self.assertEqual(fm.get("license"), "MIT")


if __name__ == "__main__":
    unittest.main(verbosity=2)
