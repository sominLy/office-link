"""clock.py 테스트. 실제 ~/.hynix-clock.json은 건드리지 않는다(HYNIX_CLOCK_FILE 사용)."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

TOOLS = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import clock  # noqa: E402

START = "2026-11-04T19:00:00+09:00"


class ClockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "clock.json")
        self.env = mock.patch.dict(os.environ, {"HYNIX_CLOCK_FILE": self.path})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def run_main(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = clock.main(list(argv))
        return rc, buf.getvalue()

    def stored(self):
        with open(self.path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_state_path_env(self):
        self.assertEqual(clock.state_path(), self.path)

    def test_status_before_start(self):
        rc, out = self.run_main("status")
        self.assertEqual(rc, 0)
        self.assertIn("시작 안 함", out)
        self.assertFalse(os.path.exists(self.path))

    def test_start_records(self):
        rc, out = self.run_main("start", "--now", START)
        self.assertEqual(rc, 0)
        st = self.stored()
        self.assertEqual(st["total"], 180)
        self.assertEqual(clock.parse_time(st["start"]), clock.parse_time(START))
        self.assertIn("19:00 KST", out)

    def test_duplicate_start_keeps_original(self):
        self.run_main("start", "--now", START)
        rc, out = self.run_main("start", "--now", "2026-11-04T19:30:00+09:00")
        self.assertEqual(rc, 0)
        self.assertIn("이미 시작됨", out)
        self.assertEqual(clock.parse_time(self.stored()["start"]), clock.parse_time(START))

    def test_force_overwrites(self):
        self.run_main("start", "--now", START)
        self.run_main("start", "--force", "--total", "120", "--now", "2026-11-04T19:30:00+09:00")
        st = self.stored()
        self.assertEqual(st["total"], 120)
        self.assertEqual(clock.parse_time(st["start"]).minute, 30)

    def test_reset(self):
        self.run_main("start", "--now", START)
        rc, out = self.run_main("reset")
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(self.path))
        rc, out = self.run_main("reset")
        self.assertEqual(rc, 0)

    def test_phases_180(self):
        s = clock.parse_time(START)
        cases = [(0, "파악·질문"), (14, "파악·질문"), (15, "구현·변경 반영"),
                 (124, "구현·변경 반영"), (125, "점검·수정"), (150, "설명 정리·복습"),
                 (165, "제출 확인"), (179, "제출 확인")]
        for m, name in cases:
            now = s + clock.timedelta(minutes=m)
            c = clock.compute(s, 180, now)
            self.assertEqual(c["phase"], name, m)
            self.assertAlmostEqual(c["remaining"], 180 - m)
            self.assertFalse(c["over"])

    def test_stop_new_warning(self):
        s = clock.parse_time(START)
        self.assertFalse(clock.compute(s, 180, s + clock.timedelta(minutes=139))["stop_new"])
        self.assertTrue(clock.compute(s, 180, s + clock.timedelta(minutes=140))["stop_new"])
        rc, out = self.run_main("start", "--now", START)
        rc, out = self.run_main("--now", "2026-11-04T21:25:00+09:00")
        self.assertIn("새 기능 중단", out)
        self.assertIn("남은 35분", out)

    def test_overtime(self):
        self.run_main("start", "--now", START)
        rc, out = self.run_main("status", "--now", "2026-11-04T22:05:00+09:00")
        self.assertEqual(rc, 0)
        self.assertIn("시간 초과 5분", out)
        self.assertIn("플랫폼 타이머 확인", out)

    def test_proportional_total(self):
        s = clock.parse_time(START)
        c = clock.compute(s, 60, s + clock.timedelta(minutes=10))  # 15/180*60 = 5분
        self.assertEqual(c["phase"], "구현·변경 반영")
        self.assertAlmostEqual(c["next"]["at_min"], 125 / 3.0)

    def test_kst_display_from_utc(self):
        self.run_main("start", "--now", "2026-11-04T10:00:00Z")
        rc, out = self.run_main("--now", "2026-11-04T10:20:00Z")
        self.assertIn("시작 19:00 KST", out)
        self.assertIn("경과 20분", out)
        self.assertIn("단계: 구현·변경 반영", out)

    def test_next_milestone(self):
        self.run_main("start", "--now", START)
        rc, out = self.run_main("--now", "2026-11-04T19:10:00+09:00")
        self.assertIn("다음: 19:15 KST 구현·변경 반영 — 5분 뒤", out)

    def test_corrupt_file(self):
        with open(self.path, "w") as fh:
            fh.write("{bad")
        rc, out = self.run_main("status")
        self.assertEqual(rc, 1)
        self.assertIn("손상", out)
        rc, out = self.run_main("start", "--now", START)
        self.assertEqual(rc, 0)
        self.assertEqual(self.stored()["total"], 180)

    def test_cli_subprocess_isolated_home(self):
        env = dict(os.environ)
        env["HYNIX_CLOCK_FILE"] = self.path
        env["HOME"] = self.tmp.name  # 혹시라도 HOME에 쓰면 임시 폴더로
        exe = [sys.executable, os.path.join(TOOLS, "clock.py")]
        r = subprocess.run(exe + ["start", "--now", START], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(r.returncode, 0, r.stdout.decode("utf-8", "replace"))
        r = subprocess.run(exe + ["--now", "2026-11-04T20:00:00+09:00"], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = r.stdout.decode("utf-8")
        self.assertIn("경과 60분", out)
        self.assertIn("남은 120분", out)
        self.assertTrue(os.path.exists(self.path))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, ".hynix-clock.json")))


if __name__ == "__main__":
    unittest.main()
