#!/usr/bin/env python3
"""제출 전 점검(preflight). 파일을 고치지 않고 네트워크를 쓰지 않는다.

사용:
  python3 ~/hynix-kit/tools/preflight.py [--root .] [--require 경로 ...]
      [--test "명령" ...] [--no-auto-test] [--timeout 300] [--json]

종료 코드: 0 = ❌ 없음, 1 = ❌ 있음, 2 = 실제로 검사한 항목이 0개.
0은 정답 보장이 아니다. 요구·형식·숫자는 따로 확인한다.
"""
import argparse
import fnmatch
import glob
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys

OK, WARN, FAIL, INFO, SKIP = "ok", "warn", "fail", "info", "skip"
ICON = {OK: "✅", WARN: "⚠️", FAIL: "❌", INFO: "ℹ️", SKIP: "·"}

SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__",
             ".ipynb_checkpoints", ".pytest_cache", ".mypy_cache", ".tox",
             ".hg", ".svn"}
MAX_FILES = 20000
BIG_BYTES = 20 * 1024 * 1024
TEXT_SCAN_MAX = 2 * 1024 * 1024
DATA_EXT = {".csv", ".tsv", ".jsonl", ".ndjson", ".parquet", ".xlsx", ".xls",
            ".zip", ".gz", ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".pkl",
            ".npy", ".npz", ".h5", ".db", ".sqlite", ".pyc", ".whl", ".so"}
GUARD_ENV = "HYNIX_PREFLIGHT_DEPTH"

# 소스에 표시 글자를 그대로 쓰지 않는다(키트 자체 검사 때 자기 자신이 걸리지 않게)
MARK_WORDS = ["TO" + "DO", "FIX" + "ME", "X" * 3, "HA" + "CK"]
MARK_LABEL = "/".join(MARK_WORDS)
MARK_RE = re.compile(r"\b(" + "|".join(MARK_WORDS) + r")\b")
SECRET_RES = [
    ("sk-키", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}")),
    ("AWS 키", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("api_key=", re.compile(r"(?i)\bapi[_-]?key\s*[=:]\s*['\"]?[A-Za-z0-9_\-./+]{8,}")),
    ("password=", re.compile(r"(?i)\bpassword\s*[=:]\s*['\"]?[^\s'\"]{4,}")),
]
CHECKBOX_RE = re.compile(r"^\s*[-*+]\s*\[([ xX])\]\s*(.*)$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
BACKTICK_RE = re.compile(r"`([^`]+)`")


class Report:
    def __init__(self):
        self.checks = []
        self.counted = 0  # 실제로 무언가를 검사한 항목 수

    def add(self, cid, title, status, message, details=None, counted=False):
        self.checks.append({"id": cid, "title": title, "status": status,
                            "message": message, "details": list(details or [])})
        if counted:
            self.counted += 1


def rel(path, root):
    try:
        return os.path.relpath(path, root)
    except ValueError:
        return path


def walk_files(root):
    """(경로, 크기) 목록. 제외 폴더·가상환경은 건너뛴다."""
    files, truncated = [], False
    for dirpath, dirnames, filenames in os.walk(root):
        keep = []
        for d in sorted(dirnames):
            if d in SKIP_DIRS:
                continue
            if os.path.isfile(os.path.join(dirpath, d, "pyvenv.cfg")):
                continue
            keep.append(d)
        dirnames[:] = keep
        for f in sorted(filenames):
            p = os.path.join(dirpath, f)
            if os.path.islink(p):
                continue
            try:
                size = os.path.getsize(p)
            except OSError:
                continue
            files.append((p, size))
            if len(files) >= MAX_FILES:
                truncated = True
                return files, truncated
    return files, truncated


def path_exists(spec, root):
    spec = spec.strip().rstrip("/") or spec
    p = os.path.expanduser(spec)
    if not os.path.isabs(p):
        p = os.path.join(root, p)
    if any(ch in spec for ch in "*?["):
        return bool(glob.glob(p, recursive=True))
    return os.path.exists(p)


def placeholder(path):
    s = path.strip()
    return (not s) or s in {"경로", "path", "..."} or "<" in s or ">" in s


# ---------- 1. PLAN.md ----------
def parse_plan(text):
    """제출물 경로 목록, 미경로 항목 수, 완료 기준 (체크됨, 문구) 목록."""
    deliverables, no_path, criteria = [], 0, []
    section, level = None, 0
    for line in text.splitlines():
        m = HEADING_RE.match(line)
        if m:
            lv, name = len(m.group(1)), m.group(2)
            if section and lv > level:
                continue  # 하위 제목은 같은 절로 본다
            if "제출물" in name:
                section, level = "deliv", lv
            elif "완료 기준" in name or "완료기준" in name:
                section, level = "crit", lv
            else:
                section = None
            continue
        if section == "deliv":
            s = line.strip()
            if not (s.startswith("|") or CHECKBOX_RE.match(line)):
                continue  # 체크박스 항목과 표 행만 본다
            if s.startswith("|") and set(s) <= set("|-: "):
                continue  # 표 구분선
            b = BACKTICK_RE.search(s)
            if b and not placeholder(b.group(1)):
                deliverables.append(b.group(1).strip())
            elif CHECKBOX_RE.match(line):
                no_path += 1
        elif section == "crit":
            c = CHECKBOX_RE.match(line)
            if c:
                criteria.append((c.group(1) in "xX", c.group(2).strip()))
    return deliverables, no_path, criteria


def check_plan(root, rep):
    plan = None
    for name in ("PLAN.md", "plan.md", "Plan.md"):
        p = os.path.join(root, name)
        if os.path.isfile(p):
            plan = p
            break
    if not plan:
        rep.add("plan", "PLAN.md", WARN, "PLAN.md 없음 — 제출물·완료 기준을 대조하지 못함")
        return
    try:
        with open(plan, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError as e:
        rep.add("plan", "PLAN.md", FAIL, "PLAN.md 읽기 실패: %s" % e)
        return
    deliv, no_path, crit = parse_plan(text)
    if deliv:
        missing = [d for d in deliv if not path_exists(d, root)]
        if missing:
            rep.add("plan_deliverables", "제출물", FAIL,
                    "PLAN 제출물 %d/%d개 없음" % (len(missing), len(deliv)),
                    ["없음: `%s`" % d for d in missing[:10]], counted=True)
        else:
            rep.add("plan_deliverables", "제출물", OK,
                    "PLAN 제출물 %d개 모두 있음" % len(deliv), counted=True)
    else:
        rep.add("plan_deliverables", "제출물", WARN,
                "PLAN `## 제출물`에서 경로(`백틱`)를 못 찾음" +
                (" (경로 없거나 예시 그대로인 항목 %d개 — 실제 경로로 바꾸기)" % no_path if no_path else ""))
    if crit:
        todo = [t for done, t in crit if not done]
        if todo:
            rep.add("plan_criteria", "완료 기준", WARN,
                    "완료 기준 %d/%d개 미체크" % (len(todo), len(crit)),
                    ["[ ] %s" % t for t in todo[:10]] +
                    (["... 외 %d개" % (len(todo) - 10)] if len(todo) > 10 else []))
        else:
            rep.add("plan_criteria", "완료 기준", OK,
                    "완료 기준 %d개 모두 체크됨 (체크는 사람이 한 것 — 근거 확인)" % len(crit))
    else:
        rep.add("plan_criteria", "완료 기준", WARN, "PLAN `## 완료 기준`에 체크박스 항목 없음")


# ---------- 2. --require ----------
def check_require(root, reqs, rep):
    if not reqs:
        return
    missing = [r for r in reqs if not path_exists(r, root)]
    if missing:
        rep.add("require", "필수 경로", FAIL, "필수 경로 %d/%d개 없음" % (len(missing), len(reqs)),
                ["없음: `%s`" % m for m in missing], counted=True)
    else:
        rep.add("require", "필수 경로", OK, "필수 경로 %d개 모두 있음" % len(reqs), counted=True)


# ---------- 3. 테스트 ----------
def run_cmd(cmd, root, timeout, shell):
    """(종료코드 또는 None(시간 초과), 출력 마지막 20줄, 전체 출력)."""
    env = dict(os.environ)
    env[GUARD_ENV] = str(int(env.get(GUARD_ENV, "0") or 0) + 1)
    env["PYTHONDONTWRITEBYTECODE"] = "1"  # 과제 폴더에 __pycache__를 남기지 않게
    kw = {}
    if os.name == "posix":
        kw["start_new_session"] = True
    try:
        proc = subprocess.Popen(cmd, cwd=root, shell=shell, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, **kw)
    except OSError as e:
        return -1, ["실행 실패: %s" % e], ""
    try:
        out, _ = proc.communicate(timeout=timeout)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        try:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except OSError:
            pass
        try:
            out, _ = proc.communicate(timeout=5)
        except Exception:
            out = b""
        rc = None
    text = (out or b"").decode("utf-8", errors="replace")
    lines = [l.rstrip() for l in text.rstrip().splitlines()]
    return rc, lines[-20:], text


def unittest_start_dirs(root, files):
    """test*.py 파일마다 unittest discover가 닿는 시작 폴더(루트 기준 상대)."""
    starts = set()
    for p, _ in files:
        name = os.path.basename(p)
        if not (fnmatch.fnmatch(name, "test*.py")):
            continue
        d = os.path.dirname(p)
        # d에서 위로 올라가며 __init__.py가 있는 동안 계속 올라간다
        s = d
        while os.path.abspath(s) != os.path.abspath(root) and \
                os.path.isfile(os.path.join(s, "__init__.py")):
            s = os.path.dirname(s)
        starts.add(rel(s, root))
    # 다른 시작 폴더 안에 포함된 것은 뺀다 (루트 '.'은 별도)
    result = []
    for s in sorted(starts, key=lambda x: (x.count(os.sep), x)):
        if s == ".":
            result.append(s)
            continue
        if any(t != "." and (s + os.sep).startswith(t + os.sep) for t in result):
            continue
        result.append(s)
    return result


def auto_test_cmds(root, files):
    names = [os.path.basename(p) for p, _ in files]
    py_tests = [n for n in names if fnmatch.fnmatch(n, "test_*.py") or fnmatch.fnmatch(n, "*_test.py")]
    has_tests_dir = os.path.isdir(os.path.join(root, "tests"))
    cmds = []
    if py_tests or (has_tests_dir and any(n.endswith(".py") for n in names)):
        if importlib.util.find_spec("pytest") is not None:
            cmds.append(("python3 -m pytest -q", [sys.executable, "-m", "pytest", "-q"], "pytest"))
        else:
            for s in unittest_start_dirs(root, files)[:5]:
                if s == ".":
                    cmds.append(("python3 -m unittest discover",
                                 [sys.executable, "-m", "unittest", "discover"], "unittest"))
                else:
                    cmds.append(("python3 -m unittest discover -s %s" % s,
                                 [sys.executable, "-m", "unittest", "discover", "-s", s], "unittest"))
    pkg = os.path.join(root, "package.json")
    if os.path.isfile(pkg):
        try:
            with open(pkg, encoding="utf-8") as fh:
                script = (json.load(fh).get("scripts") or {}).get("test", "")
        except (OSError, ValueError, AttributeError):
            script = ""
        if script and "no test specified" not in script and \
                os.path.isdir(os.path.join(root, "node_modules")) and shutil.which("npm"):
            cmds.append(("npm test --silent", "npm test --silent", "npm"))
    return cmds


def count_tests(kind, text):
    """실행된 테스트 수 추정 (모르면 None)."""
    if kind == "unittest":
        m = re.findall(r"^Ran (\d+) tests? in", text, re.M)
        return sum(int(x) for x in m) if m else None
    if kind == "pytest":
        nums = re.findall(r"(\d+) (?:passed|failed|error|errors)\b", text)
        if nums:
            return sum(int(x) for x in nums)
        if "no tests ran" in text:
            return 0
    return None


def check_tests(root, files, args, rep):
    cmds = [(c, c, "shell") for c in (args.test or [])]
    if not cmds:
        if args.no_auto_test:
            rep.add("tests", "테스트", SKIP, "자동 테스트 끔(--no-auto-test), --test도 없음")
            return
        if int(os.environ.get(GUARD_ENV, "0") or 0) > 0:
            rep.add("tests", "테스트", INFO,
                    "preflight 안에서 실행됨 — 자동 테스트 생략(재귀 방지). 필요하면 --test 사용")
            return
        cmds = auto_test_cmds(root, files)
        if not cmds:
            hint = []
            if os.path.isfile(os.path.join(root, "package.json")):
                hint.append("package.json 있음 — node_modules가 없거나 test 스크립트가 없어 건너뜀. "
                            "필요하면 --test \"npm test\"")
            rep.add("tests", "테스트", WARN, "테스트 없음 — 감지된 테스트 파일/명령이 없음", hint)
            return
    for label, cmd, kind in cmds:
        rc, tail, text = run_cmd(cmd, root, args.timeout, shell=isinstance(cmd, str))
        n = count_tests(kind, text)
        detail = ["$ %s" % label] + ["  " + l for l in tail]
        ntxt = "" if n is None else " (%d개)" % n
        if rc is None:
            rep.add("tests", "테스트", FAIL, "`%s` 시간 초과 (%ds)" % (label, args.timeout),
                    detail, counted=True)
        elif kind != "shell" and n == 0:
            rep.add("tests", "테스트", WARN, "테스트 없음 — `%s`가 0개 실행" % label, detail)
        elif rc == 0:
            rep.add("tests", "테스트", OK, "`%s` 통과%s" % (label, ntxt), counted=True)
        else:
            rep.add("tests", "테스트", FAIL, "`%s` 실패 (종료 코드 %d)%s" % (label, rc, ntxt),
                    detail, counted=True)


# ---------- 4. Python 문법 ----------
def check_python(root, files, rep):
    pys = [p for p, s in files if p.endswith(".py")]
    if not pys:
        rep.add("python", "Python 문법", SKIP, ".py 파일 없음")
        return
    bad = []
    for p in pys:
        try:
            with open(p, "rb") as fh:
                src = fh.read()
            compile(src, p, "exec", dont_inherit=True)  # 파일을 쓰지 않는 컴파일 검사
        except SyntaxError as e:
            bad.append("%s:%s %s" % (rel(p, root), e.lineno, e.msg))
        except (ValueError, OSError) as e:
            bad.append("%s %s" % (rel(p, root), e))
    if bad:
        rep.add("python", "Python 문법", FAIL, "문법 오류 %d/%d개 파일" % (len(bad), len(pys)),
                bad[:10], counted=True)
    else:
        rep.add("python", "Python 문법", OK, ".py %d개 컴파일 통과" % len(pys), counted=True)


# ---------- 5. 노트북 ----------
def check_notebooks(root, files, rep):
    nbs = [p for p, s in files if p.endswith(".ipynb")]
    if not nbs:
        return
    broken, errs = [], []
    for p in nbs:
        try:
            with open(p, encoding="utf-8") as fh:
                nb = json.load(fh)
        except (OSError, ValueError) as e:
            broken.append("%s: JSON 오류 %s" % (rel(p, root), str(e)[:80]))
            continue
        for i, cell in enumerate(nb.get("cells", []) if isinstance(nb, dict) else []):
            for out in cell.get("outputs", []) or []:
                if isinstance(out, dict) and out.get("output_type") == "error":
                    errs.append("%s 셀 %d: %s" % (rel(p, root), i + 1, out.get("ename", "error")))
    if broken:
        rep.add("notebook", "노트북", FAIL, "노트북 %d개 JSON 파싱 실패" % len(broken),
                broken[:5], counted=True)
    if not broken:
        rep.add("notebook", "노트북", OK, "노트북 %d개 JSON 정상" % len(nbs), counted=True)
    if errs:
        rep.add("notebook_err", "노트북 출력", WARN, "노트북 출력에 오류 %d개" % len(errs), errs[:5])


# ---------- 6·8. 남은 표시 / 비밀 ----------
def read_text(p, size):
    if size > TEXT_SCAN_MAX or os.path.splitext(p)[1].lower() in DATA_EXT:
        return None
    try:
        with open(p, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    if b"\x00" in data[:4096]:
        return None
    return data.decode("utf-8", errors="replace")


def check_text(root, files, rep):
    marks, secrets = [], []
    for p, size in files:
        text = read_text(p, size)
        if text is None:
            continue
        r = rel(p, root)
        for ln, line in enumerate(text.splitlines(), 1):
            found = MARK_RE.findall(line)
            if found:
                marks.append("%s:%d %s" % (r, ln, ",".join(sorted(set(found)))))
            for label, rx in SECRET_RES:
                if rx.search(line):
                    secrets.append("%s:%d (%s)" % (r, ln, label))
    if marks:
        rep.add("markers", "남은 표시", WARN, "%s %d줄" % (MARK_LABEL, len(marks)), marks[:5])
    else:
        rep.add("markers", "남은 표시", OK, "%s 없음" % MARK_LABEL)
    if secrets:
        rep.add("secrets", "비밀 문자열", WARN,
                "비밀처럼 보이는 문자열 %d곳 (값은 표시 안 함)" % len(secrets), secrets[:10])
    else:
        rep.add("secrets", "비밀 문자열", OK, "비밀처럼 보이는 문자열 없음")


# ---------- 7. git ----------
def git(root, *a):
    try:
        r = subprocess.run(["git"] + list(a), cwd=root, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=30)
        return r.returncode, r.stdout.decode("utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return -1, ""


def check_git(root, rep):
    if not shutil.which("git"):
        rep.add("git", "git", INFO, "git 명령 없음 — 건너뜀")
        return
    rc, out = git(root, "rev-parse", "--is-inside-work-tree")
    if rc != 0 or out.strip() != "true":
        rep.add("git", "git", INFO, "git 저장소 아님 — 로컬 커밋 기록 없음")
        return
    rc, out = git(root, "status", "--porcelain")
    changed = [l for l in out.splitlines() if l.strip()] if rc == 0 else []
    rc2, log = git(root, "log", "--oneline", "-3")
    recent = [l for l in log.splitlines() if l.strip()] if rc2 == 0 else []
    if not recent:
        recent = ["(커밋 없음)"]
    if changed:
        rep.add("git", "git", WARN, "커밋 안 된 변경 %d개 — 로컬 커밋 권장" % len(changed),
                ["최근: " + l for l in recent])
    else:
        rep.add("git", "git", OK, "커밋 안 된 변경 없음", ["최근: " + l for l in recent])
    rc, rem = git(root, "remote")
    if rc == 0 and rem.strip():
        rep.add("git_remote", "git remote", INFO,
                "remote 있음(%s) — push 금지" % ", ".join(rem.split()))


# ---------- 9. 큰 파일 ----------
def check_big(root, files, rep):
    big = [(p, s) for p, s in files if s > BIG_BYTES]
    if big:
        rep.add("bigfiles", "큰 파일", WARN, "20MB 넘는 파일 %d개" % len(big),
                ["%s (%.1fMB)" % (rel(p, root), s / 1048576.0) for p, s in big[:5]])
    else:
        rep.add("bigfiles", "큰 파일", OK, "20MB 넘는 파일 없음")


# ---------- 출력 ----------
def summarize(rep):
    n = {k: sum(1 for c in rep.checks if c["status"] == k) for k in (OK, WARN, FAIL)}
    if n[FAIL]:
        code = 1
    elif rep.counted == 0:
        code = 2
    else:
        code = 0
    return n, code


def render(root, rep, n, code, truncated):
    out = ["## preflight — %s" % root]
    if truncated:
        out.append("⚠️ 파일이 많아 앞 %d개만 검사함" % MAX_FILES)
    for c in rep.checks:
        out.append("%s %s: %s" % (ICON[c["status"]], c["title"], c["message"]))
        for d in c["details"]:
            out.append("    %s" % d)
    verdict = {0: "❌ 없음", 1: "❌ 있음 — 고친 뒤 다시 실행", 2: "실제로 검사한 항목 0개 — 통과로 읽지 말 것"}[code]
    out.append("")
    out.append("**요약**: ❌ %d · ⚠️ %d · ✅ %d · 검사 %d개 → 종료 %d (%s). "
               "0은 정답 보장이 아님 — 요구·형식·숫자는 따로 확인."
               % (n[FAIL], n[WARN], n[OK], rep.counted, code, verdict))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="제출 전 점검. 파일을 고치지 않는다.")
    ap.add_argument("--root", default=".", help="검사할 폴더 (기본: 현재 폴더)")
    ap.add_argument("--require", nargs="+", action="extend", default=[],
                    metavar="경로", help="반드시 있어야 하는 경로(글롭 가능)")
    ap.add_argument("--test", action="append", default=[], metavar="명령",
                    help="실행할 테스트 명령(셸). 여러 번 가능. 주면 자동 감지 안 함")
    ap.add_argument("--no-auto-test", action="store_true", help="테스트 자동 감지·실행 끄기")
    ap.add_argument("--timeout", type=int, default=300, help="테스트 명령당 시간 제한(초)")
    ap.add_argument("--json", action="store_true", help="기계용 JSON 출력")
    args = ap.parse_args(argv)

    root = os.path.abspath(os.path.expanduser(args.root))
    if not os.path.isdir(root):
        print("❌ 폴더 없음: %s" % root, file=sys.stderr)
        return 2
    if args.timeout <= 0:
        print("❌ --timeout은 1 이상", file=sys.stderr)
        return 2

    rep = Report()
    files, truncated = walk_files(root)
    check_plan(root, rep)
    check_require(root, args.require, rep)
    check_tests(root, files, args, rep)
    check_python(root, files, rep)
    check_notebooks(root, files, rep)
    check_text(root, files, rep)
    check_git(root, rep)
    check_big(root, files, rep)
    n, code = summarize(rep)

    if args.json:
        print(json.dumps({"root": root, "checks": rep.checks, "counted": rep.counted,
                          "summary": {"fail": n[FAIL], "warn": n[WARN], "ok": n[OK]},
                          "exit_code": code, "truncated": truncated,
                          "note": "0은 정답 보장이 아님"}, ensure_ascii=False, indent=1))
    else:
        print(render(root, rep, n, code, truncated))
    return code


if __name__ == "__main__":
    sys.exit(main())
