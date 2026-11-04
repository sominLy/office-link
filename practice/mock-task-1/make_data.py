#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""연습용 가상 데이터 생성기 — 실제 시험·실제 회사 데이터와 무관하다.

연습 과제 1(EDS 웨이퍼 수율)의 data/ 파일을 만든다.
표준 라이브러리만 쓰고, 고정 시드라 몇 번 실행해도 같은 파일이 나온다.
(파이썬 버전이 달라도 같게 나오도록 random()만 쓰고 정수 뽑기·섞기는 직접 구현했다.)

주의: 이 파일에는 데이터에 심은 함정이 보인다. 연습을 마치기 전에는 읽지 마라.

사용법:
    python3 make_data.py            # 이 파일 옆 data/ 에 생성
    python3 make_data.py --out DIR  # 다른 폴더에 생성
"""
import argparse
import csv
import math
import os
import random
import sys
from datetime import datetime, timedelta, timezone

SEED = 20261104
KST = timezone(timedelta(hours=9))
UTC = timezone.utc

LOTS = [  # (lot_id, 첫 웨이퍼 공정 시각 KST)
    ("LT6101", "2026-03-02 09:00"),
    ("LT6102", "2026-03-02 21:00"),
    ("LT6103", "2026-03-03 11:00"),
    ("LT6104", "2026-03-03 22:00"),
    ("LT6105", "2026-03-04 10:00"),
    ("LT6106", "2026-03-04 20:30"),
]
WAFERS_PER_LOT = 6
EQPS = ["EQ-01", "EQ-02", "EQ-03", "EQ-04"]
PM_LOG = [  # (eqp_id, 시작 KST, 끝 KST) — 파일에는 UTC로 쓴다
    ("EQ-01", "2026-03-02 13:00", "2026-03-02 15:00"),
    ("EQ-03", "2026-03-03 16:00", "2026-03-03 19:30"),
    ("EQ-04", "2026-03-04 13:00", "2026-03-04 14:30"),
]
BAD_PM = ("EQ-03", "2026-03-03 19:30")  # 이 PM 뒤 EQ-03 웨이퍼는 수율이 떨어진다
RING_WAFER = ("LT6102", 4)              # 가장자리 링 불량
CONTACT_WAFER = ("LT6105", 2)           # 접촉 불량: 최초 불량 많지만 재검사로 회복
PARTIAL_WAFER = ("LT6106", 6)           # 테스트 중단: die_y >= 0 다이만 측정됨

# 영역 경계(다이 중심 거리). 반지름 7.3 안의 다이만 웨이퍼에 있다.
R_WAFER, R_MID, R_CENTER = 7.3, 6.3, 3.5
BASE_HARD = {"CENTER": 0.02, "MID": 0.025, "EDGE": 0.06}
BASE_SOFT = 0.015
HARD_BINS = [(3, 0.25), (4, 0.25), (6, 0.2), (7, 0.2), (8, 0.1)]
SOFT_BINS = [(2, 0.5), (5, 0.5)]
TESTER_FMT = {  # 테스터마다 시각 기록 방식이 다르다
    "TS-A": ("%Y-%m-%d %H:%M:%S", KST),       # 표기 없음(KST)
    "TS-B": ("%Y-%m-%dT%H:%M:%SZ", UTC),      # UTC
    "TS-C": ("%Y-%m-%dT%H:%M:%S+09:00", KST),  # KST 명시
}


class Rng(object):
    """random()만 쓰는 결정적 난수 도우미."""

    def __init__(self, seed):
        self.r = random.Random(seed)

    def u(self, a=0.0, b=1.0):
        return a + (b - a) * self.r.random()

    def chance(self, p):
        return self.r.random() < p

    def pick_weighted(self, pairs):
        x = self.r.random() * sum(w for _, w in pairs)
        for v, w in pairs:
            x -= w
            if x < 0:
                return v
        return pairs[-1][0]

    def shuffle(self, items):
        for i in range(len(items) - 1, 0, -1):
            j = int(self.r.random() * (i + 1))
            items[i], items[j] = items[j], items[i]


def kst(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=KST)


def die_map():
    dies = []
    n = int(math.ceil(R_WAFER))
    for y in range(n, -n - 1, -1):
        for x in range(-n, n + 1):
            r = math.hypot(x, y)
            if r > R_WAFER:
                continue
            zone = "CENTER" if r <= R_CENTER else ("MID" if r <= R_MID else "EDGE")
            dies.append((x, y, zone))
    return dies


def fmt_time(t, tester):
    f, tz = TESTER_FMT[tester]
    return t.astimezone(tz).strftime(f)


def messy_lot(rng, lot):
    x = rng.u()
    if x < 0.04:
        return lot.lower()
    if x < 0.07:
        return " " + lot
    if x < 0.10:
        return lot + " "
    return lot


def make(out_dir):
    rng = Rng(SEED)
    dies = die_map()
    bad_pm_end = kst(BAD_PM[1])
    history, eds = [], []

    for li, (lot, start) in enumerate(LOTS):
        for w in range(1, WAFERS_PER_LOT + 1):
            eqp = EQPS[(li + w - 1) % len(EQPS)]
            proc = kst(start) + timedelta(minutes=20 * (w - 1))
            history.append((lot, w, eqp, proc.strftime("%Y-%m-%d %H:%M:%S")))

            factor = rng.u(0.6, 1.5)
            post_pm = eqp == BAD_PM[0] and proc > bad_pm_end
            ring = (lot, w) == RING_WAFER
            contact = (lot, w) == CONTACT_WAFER
            first_tester = "TS-A" if (contact or rng.chance(0.5)) else "TS-C"
            t0 = proc + timedelta(hours=rng.u(28, 40))
            t_re = t0 + timedelta(minutes=30) + timedelta(hours=rng.u(1.0, 3.0))
            re_tester = "TS-B" if (contact or rng.chance(0.8)) else "TS-A"

            rows = []
            partial = (lot, w) == PARTIAL_WAFER
            for k, (x, y, zone) in enumerate(dies):
                if partial and y < 0:
                    continue  # 측정 행 자체가 없다
                p_hard = BASE_HARD[zone] * factor
                if post_pm:
                    p_hard += 0.10
                if ring and zone == "EDGE":
                    p_hard += 0.75
                p_soft = BASE_SOFT + (0.12 if contact else 0.0)
                v = rng.u()
                if v < p_hard:
                    kind = "hard"
                    if ring and zone == "EDGE":
                        b = 4
                    elif post_pm and rng.chance(0.7):
                        b = 7
                    else:
                        b = rng.pick_weighted(HARD_BINS)
                elif v < p_hard + p_soft:
                    kind, b = "soft", rng.pick_weighted(SOFT_BINS)
                else:
                    kind, b = "pass", 1

                t1 = t0 + timedelta(seconds=8 * k + int(rng.u(0, 5)))
                first = str(b)
                invalid_first = rng.chance(0.012)
                if invalid_first:
                    first = "" if rng.chance(0.6) else "-999"
                rows.append((x, y, first, first_tester, fmt_time(t1, first_tester)))

                # 재검사 여부
                if invalid_first:
                    retest = rng.chance(0.85)
                elif kind == "pass":
                    retest = rng.chance(0.005)
                elif contact:
                    retest = True
                else:
                    retest = rng.chance(0.6)
                if not retest:
                    continue
                if kind == "pass":
                    rb = 5 if (not invalid_first and rng.chance(0.6)) else 1
                elif kind == "soft":
                    rb = 1 if rng.chance(0.85 if contact else 0.5) else b
                else:
                    rb = b if rng.chance(0.95) else rng.pick_weighted(HARD_BINS)
                re_bin = str(rb)
                if rng.chance(0.04):
                    re_bin = "-999"
                t2 = t_re + timedelta(seconds=8 * k + int(rng.u(0, 5)))
                rows.append((x, y, re_bin, re_tester, fmt_time(t2, re_tester)))

            rng.shuffle(rows)  # 파일 안 순서 = 시간 순서가 아니다
            for x, y, b, tester, ts in rows:
                eds.append((messy_lot(rng, lot), w, x, y, b, tester, ts))

    os.makedirs(out_dir, exist_ok=True)

    def write(name, header, rows):
        path = os.path.join(out_dir, name)
        with open(path, "w", encoding="utf-8", newline="") as f:
            wr = csv.writer(f, lineterminator="\n")
            wr.writerow(header)
            wr.writerows(rows)
        return path

    pm_rows = [
        (e, kst(a).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
         kst(b).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
        for e, a, b in PM_LOG
    ]
    paths = [
        write("eds_results.csv",
              ["lot_id", "wafer_no", "die_x", "die_y", "bin", "tester_id", "test_time"], eds),
        write("die_map.csv", ["die_x", "die_y", "zone"], dies),
        write("wafer_history.csv", ["lot_id", "wafer_no", "eqp_id", "process_time"], history),
        write("pm_log.csv", ["eqp_id", "pm_start", "pm_end"], pm_rows),
    ]
    return paths


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="연습 과제 1 데이터 생성(결정적)")
    ap.add_argument("--out", default=os.path.join(here, "data"), help="출력 폴더 (기본: 이 파일 옆 data/)")
    args = ap.parse_args(argv)
    paths = make(args.out)
    total = 0
    print("생성 완료: %s" % args.out)
    for p in paths:
        size = os.path.getsize(p)
        total += size
        with open(p, encoding="utf-8") as f:
            n = sum(1 for _ in f) - 1
        print("- %s: %d행, %.1f KB" % (os.path.basename(p), n, size / 1024.0))
    print("합계 %.1f KB" % (total / 1024.0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
