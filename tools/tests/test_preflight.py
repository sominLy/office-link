"""preflight.py 테스트. 임시 폴더만 검사한다(키트 폴더에 자동 테스트를 돌리지 않음 → 재귀 없음)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

TOOLS = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import preflight  # noqa: E402

PREFLIGHT = os.path.join(TOOLS, "preflight.py")

PASS_TEST = textwrap.dedent("""\
    import unittest
    from calc import add

    class T(unittest.TestCase):
        def test_add(self):
            self.assertEqual(add(1, 2), 3)
    """)
FAIL_TEST = PASS_TEST.replace("3)", "4)")
CALC = "def add(a, b):\n    return a + b\n"


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="pf-")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        return p

    def run_pf(self, *args, guard=False):
        env = dict(os.environ)
        env.pop(preflight.GUARD_ENV, None)  # 바깥 preflight의 재귀 방지 표시를 지움(임시 폴더라 안전)
        if guard:
            env[preflight.GUARD_ENV] = "1"
        r = subprocess.run([sys.executable, PREFLIGHT, "--root", self.root, "--json",
                            "--timeout", "60"] + list(args),
                           env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        data = json.loads(r.stdout.decode("utf-8"))
        self.assertEqual(r.returncode, data["exit_code"])
        return r.returncode, data

    def status(self, data, cid):
        return [c["status"] for c in data["checks"] if c["id"] == cid]

    # --- 종료 코드 2: 검사한 것이 없음 ---
    def test_empty_dir_exit2(self):
        rc, data = self.run_pf()
        self.assertEqual(rc, 2)
        self.assertEqual(data["counted"], 0)
        self.assertEqual(self.status(data, "plan"), ["warn"])
        self.assertEqual(self.status(data, "tests"), ["warn"])

    # --- PLAN.md 제출물 하나 누락 → 1 ---
    def test_plan_missing_deliverable(self):
        self.write("PLAN.md", textwrap.dedent("""\
            # PLAN
            ## 제출물
            - [ ] `out/result.csv` — 결과
            - [ ] `report.md`
            | 파일 | 위치 |
            |---|---|
            | `src/main.py` | 루트 |
            ## 완료 기준
            - [x] 테스트 통과 — `python3 -m unittest`
            - [ ] 결과 CSV 열 이름 확인
            ### 세부
            - [ ] 하위 항목도 센다
            ## 메모
            - [ ] `not/a/deliverable.txt`
            """))
        self.write("report.md", "ok\n")
        self.write("src/main.py", "print('hi')\n")
        rc, data = self.run_pf()
        self.assertEqual(rc, 1)
        d = [c for c in data["checks"] if c["id"] == "plan_deliverables"][0]
        self.assertEqual(d["status"], "fail")
        self.assertIn("1/3", d["message"])
        self.assertTrue(any("out/result.csv" in x for x in d["details"]))
        self.assertFalse(any("not/a/deliverable" in x for x in d["details"]))
        c = [c for c in data["checks"] if c["id"] == "plan_criteria"][0]
        self.assertEqual(c["status"], "warn")
        self.assertIn("2/3", c["message"])
        # 누락 파일을 만들면 0
        self.write("out/result.csv", "a\n1\n")
        rc, data = self.run_pf()
        self.assertEqual(rc, 0)
        self.assertEqual(self.status(data, "plan_deliverables"), ["ok"])

    def test_parse_plan_unit(self):
        deliv, no_path, crit = preflight.parse_plan(
            "## 제출물\n- [ ] `a.csv`\n- [ ] 경로 없음\n- [ ] `<경로>`\n## 완료 기준\n- [X] 끝\n")
        self.assertEqual(deliv, ["a.csv"])
        self.assertEqual(no_path, 2)
        self.assertEqual(crit, [(True, "끝")])

    # --- 문법 오류 → 1 ---
    def test_syntax_error(self):
        self.write("good.py", "x = 1\n")
        self.write("bad.py", "def f(:\n    pass\n")
        self.write("venv/lib/skip.py", "def (\n")  # 제외 폴더
        rc, data = self.run_pf("--no-auto-test")
        self.assertEqual(rc, 1)
        p = [c for c in data["checks"] if c["id"] == "python"][0]
        self.assertEqual(p["status"], "fail")
        self.assertIn("1/2", p["message"])
        self.assertTrue(p["details"][0].startswith("bad.py:1"))
        self.assertFalse(os.path.exists(os.path.join(self.root, "__pycache__")))

    # --- unittest 자동 감지: 통과 → 0, 실패 → 1 ---
    def test_auto_unittest_pass_in_tests_dir(self):
        self.write("calc.py", CALC)
        self.write("tests/test_calc.py", PASS_TEST.replace("from calc", "import sys, os\nsys.path.insert(0, os.getcwd())\nfrom calc"))
        rc, data = self.run_pf()
        self.assertEqual(rc, 0, data)
        t = [c for c in data["checks"] if c["id"] == "tests"][0]
        self.assertEqual(t["status"], "ok")
        self.assertIn("1개", t["message"])
        if not preflight.importlib.util.find_spec("pytest"):
            self.assertIn("-s tests", t["message"])
        # 테스트 실행이 과제 폴더에 __pycache__를 남기지 않음
        self.assertFalse(os.path.exists(os.path.join(self.root, "tests", "__pycache__")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "__pycache__")))

    def test_auto_unittest_fail(self):
        self.write("calc.py", CALC)
        self.write("test_calc.py", FAIL_TEST)
        rc, data = self.run_pf()
        self.assertEqual(rc, 1)
        t = [c for c in data["checks"] if c["id"] == "tests"][0]
        self.assertEqual(t["status"], "fail")
        self.assertTrue(any("FAIL" in x or "failed" in x for x in t["details"]))

    def test_no_auto_test(self):
        self.write("calc.py", CALC)
        self.write("test_calc.py", FAIL_TEST)
        rc, data = self.run_pf("--no-auto-test")
        self.assertEqual(rc, 0)
        self.assertEqual(self.status(data, "tests"), ["skip"])

    def test_recursion_guard(self):
        self.write("calc.py", CALC)
        self.write("test_calc.py", FAIL_TEST)
        rc, data = self.run_pf(guard=True)
        self.assertEqual(self.status(data, "tests"), ["info"])
        self.assertEqual(rc, 0)

    # --- --test 명령 / 시간 제한 ---
    def test_explicit_test_cmds(self):
        rc, data = self.run_pf("--test", "echo hello", "--test", "echo boom; exit 3")
        self.assertEqual(rc, 1)
        st = self.status(data, "tests")
        self.assertEqual(st, ["ok", "fail"])
        fail = [c for c in data["checks"] if c["id"] == "tests"][1]
        self.assertIn("종료 코드 3", fail["message"])
        self.assertTrue(any("boom" in x for x in fail["details"]))

    def test_timeout(self):
        env = dict(os.environ)
        env.pop(preflight.GUARD_ENV, None)
        r = subprocess.run([sys.executable, PREFLIGHT, "--root", self.root, "--json",
                            "--test", "sleep 30", "--timeout", "1"],
                           env=env, stdout=subprocess.PIPE, timeout=20)
        data = json.loads(r.stdout.decode("utf-8"))
        self.assertEqual(r.returncode, 1)
        t = [c for c in data["checks"] if c["id"] == "tests"][0]
        self.assertIn("시간 초과", t["message"])

    # --- --require ---
    def test_require(self):
        self.write("a.txt", "x")
        rc, data = self.run_pf("--no-auto-test", "--require", "a.txt", "missing.csv")
        self.assertEqual(rc, 1)
        rc, data = self.run_pf("--no-auto-test", "--require", "a.txt", "*.txt")
        self.assertEqual(rc, 0)

    # --- 노트북, 남은 표시, 비밀 ---
    def test_notebook_and_markers(self):
        nb = {"cells": [{"cell_type": "code", "source": [], "outputs": [
            {"output_type": "error", "ename": "ZeroDivisionError", "evalue": "", "traceback": []}]}]}
        self.write("ok.ipynb", json.dumps(nb))
        self.write("note.py", "# TO" + "DO: 고치기\nx = 1\n")
        secret = "sk-" + "a1B2" * 6
        self.write("cfg.py", "KEY = '%s'\n" % secret)
        rc, data = self.run_pf("--no-auto-test")
        self.assertEqual(rc, 0)
        self.assertEqual(self.status(data, "notebook_err"), ["warn"])
        self.assertEqual(self.status(data, "markers"), ["warn"])
        self.assertEqual(self.status(data, "secrets"), ["warn"])
        self.assertNotIn(secret, json.dumps(data))  # 값은 출력하지 않음
        self.write("broken.ipynb", "{not json")
        rc, data = self.run_pf("--no-auto-test")
        self.assertEqual(rc, 1)

    # --- git ---
    @unittest.skipUnless(shutil.which("git"), "git 없음")
    def test_git_uncommitted(self):
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run(g + ["init", "-q"], cwd=self.root, check=True)
        self.write("a.py", "x = 1\n")
        subprocess.run(g + ["add", "."], cwd=self.root, check=True)
        subprocess.run(g + ["commit", "-q", "-m", "first"], cwd=self.root, check=True)
        rc, data = self.run_pf("--no-auto-test")
        self.assertEqual(self.status(data, "git"), ["ok"])
        self.write("b.py", "y = 2\n")
        rc, data = self.run_pf("--no-auto-test")
        g_ = [c for c in data["checks"] if c["id"] == "git"][0]
        self.assertEqual(g_["status"], "warn")
        self.assertTrue(any("first" in x for x in g_["details"]))
        self.assertEqual(rc, 0)

    # --- 사람이 읽는 출력 ---
    def test_text_output_summary(self):
        env = dict(os.environ)
        env.pop(preflight.GUARD_ENV, None)
        r = subprocess.run([sys.executable, PREFLIGHT, "--root", self.root],
                           env=env, stdout=subprocess.PIPE)
        out = r.stdout.decode("utf-8")
        self.assertEqual(r.returncode, 2)
        self.assertIn("0은 정답 보장이 아님", out)
        self.assertIn("PLAN.md 없음", out)


if __name__ == "__main__":
    unittest.main()
