#!/usr/bin/env python3
"""시험 시계(보조). 플랫폼 타이머가 기준이다.

사용:
  python3 ~/hynix-kit/tools/clock.py start [--total 180] [--force]
  python3 ~/hynix-kit/tools/clock.py [status]
  python3 ~/hynix-kit/tools/clock.py reset

상태 파일: ~/.hynix-clock.json (환경 변수 HYNIX_CLOCK_FILE로 바꿀 수 있음)
"""
import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
DEFAULT_TOTAL = 180
# (시작 분, 끝 분, 이름) — 180분 기준. --total에 비례해서 늘리고 줄인다.
PHASES = [
    (0, 15, "파악·질문"),
    (15, 125, "구현·변경 반영"),
    (125, 150, "점검·수정"),
    (150, 165, "설명 정리·복습"),
    (165, 180, "제출 확인"),
]
STOP_NEW_AT = 40  # 남은 시간(180분 기준)


def state_path():
    p = os.environ.get("HYNIX_CLOCK_FILE")
    return os.path.expanduser(p) if p else os.path.join(os.path.expanduser("~"), ".hynix-clock.json")


def parse_time(s):
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)  # 시간대 없으면 KST로 본다
    return dt


def now_kst(override=None):
    return parse_time(override) if override else datetime.now(KST)


def load(path):
    """(상태 dict 또는 None, 오류 문자열 또는 None)."""
    if not os.path.exists(path):
        return None, None
    try:
        with open(path, encoding="utf-8") as fh:
            st = json.load(fh)
        st["start_dt"] = parse_time(st["start"])
        st["total"] = int(st.get("total", DEFAULT_TOTAL))
        if st["total"] <= 0:
            raise ValueError("total <= 0")
        return st, None
    except (OSError, ValueError, KeyError, TypeError) as e:
        return None, "상태 파일 손상(%s): %s" % (path, e)


def save(path, start, total):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".hynix-clock.", dir=d)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"start": start.astimezone(KST).isoformat(timespec="seconds"),
                   "total": total}, fh, ensure_ascii=False)
    os.replace(tmp, path)


def fmt(dt, ref=None):
    k = dt.astimezone(KST)
    if ref is not None and k.date() != ref.astimezone(KST).date():
        return k.strftime("%m-%d %H:%M KST")
    return k.strftime("%H:%M KST")


def phases_for(total):
    f = total / 180.0
    return [(a * f, b * f, name) for a, b, name in PHASES]


def compute(start, total, now):
    """상태 계산. 테스트에서 직접 부른다."""
    elapsed = (now - start).total_seconds() / 60.0
    future = elapsed < 0
    e = max(elapsed, 0.0)
    remaining = total - e
    ph = phases_for(total)
    idx = len(ph) - 1
    for i, (a, b, _) in enumerate(ph):
        if a <= e < b:
            idx = i
            break
    over = e >= total
    nxt = None
    if not over and idx + 1 < len(ph):
        a = ph[idx + 1][0]
        nxt = {"at_min": a, "name": ph[idx + 1][2],
               "in_min": a - e, "at": start + timedelta(minutes=a)}
    elif not over:
        nxt = {"at_min": total, "name": "종료", "in_min": total - e,
               "at": start + timedelta(minutes=total)}
    stop_new = STOP_NEW_AT * total / 180.0
    return {
        "elapsed": e, "remaining": remaining, "total": total, "future": future,
        "phase": ph[idx][2], "phase_range": (ph[idx][0], ph[idx][1]),
        "next": nxt, "stop_new": (not over) and remaining <= stop_new,
        "stop_new_min": stop_new, "over": over,
        "end": start + timedelta(minutes=total),
    }


def mins(x):
    return int(x) if x >= 0 else -int(-x)


def render_status(st, now):
    c = compute(st["start_dt"], st["total"], now)
    lines = ["⏱ 시작 %s · 경과 %d분 · 남은 %d분 (총 %d분, 종료 %s)" % (
        fmt(st["start_dt"], now), mins(c["elapsed"]), max(mins(c["remaining"]), 0),
        c["total"], fmt(c["end"], now))]
    if c["future"]:
        lines.append("ℹ️ 시작 시각이 현재보다 뒤 — 시계 확인")
    if c["over"]:
        lines.append("⛔ 시간 초과 %d분 — 플랫폼 타이머 확인" % mins(c["elapsed"] - c["total"]))
        return "\n".join(lines)
    a, b = c["phase_range"]
    lines.append("단계: %s (%d–%d분)" % (c["phase"], round(a), round(b)))
    n = c["next"]
    if n:
        lines.append("다음: %s %s — %d분 뒤" % (fmt(n["at"], now), n["name"], max(mins(n["in_min"]), 0)))
    if c["stop_new"]:
        lines.append("⚠️ 남은 %d분 이하 — 새 기능 중단, 점검·정리만" % round(c["stop_new_min"]))
    lines.append("(보조 시계 — 플랫폼 타이머가 기준)")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="시험 시계(보조). 플랫폼 타이머가 기준.")
    ap.add_argument("--now", help=argparse.SUPPRESS)  # 테스트용 현재 시각 주입
    sub = ap.add_subparsers(dest="cmd")
    sp = sub.add_parser("start", help="시작 시각 기록")
    sp.add_argument("--total", type=int, default=DEFAULT_TOTAL, help="총 분 (기본 180)")
    sp.add_argument("--force", action="store_true", help="이미 있어도 덮어쓰기")
    sp.add_argument("--now", dest="now_sub", help=argparse.SUPPRESS)
    ss = sub.add_parser("status", help="현재 상태 (기본)")
    ss.add_argument("--now", dest="now_sub", help=argparse.SUPPRESS)
    sub.add_parser("reset", help="시작 기록 삭제")
    args = ap.parse_args(argv)
    cmd = args.cmd or "status"
    try:
        now = now_kst(getattr(args, "now_sub", None) or args.now)
    except ValueError as e:
        print("❌ --now 형식 오류: %s" % e, file=sys.stderr)
        return 2
    path = state_path()

    if cmd == "reset":
        if os.path.exists(path):
            os.remove(path)
            print("시계 초기화됨 (%s 삭제)" % path)
        else:
            print("시작 기록 없음 — 할 일 없음")
        return 0

    st, err = load(path)

    if cmd == "start":
        if args.total <= 0:
            print("❌ --total은 1 이상", file=sys.stderr)
            return 2
        if st and not args.force:
            print("이미 시작됨: %s (총 %d분) — 그대로 둠. 다시 시작하려면 --force"
                  % (fmt(st["start_dt"], now), st["total"]))
            print(render_status(st, now))
            return 0
        if err:
            print("⚠️ %s — 새로 시작함" % err)
        save(path, now, args.total)
        st, _ = load(path)
        print("시계 시작: %s (총 %d분)" % (fmt(now), args.total))
        print(render_status(st, now))
        return 0

    # status
    if err:
        print("⚠️ %s\n   `clock.py start --force` 또는 `clock.py reset`" % err)
        return 1
    if not st:
        print("시계 시작 안 함 — `python3 ~/hynix-kit/tools/clock.py start` "
              "(시험 시작 시각이 지났으면 플랫폼 타이머를 보고 판단)")
        return 0
    print(render_status(st, now))
    return 0


if __name__ == "__main__":
    sys.exit(main())
