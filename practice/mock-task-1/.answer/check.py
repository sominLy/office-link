#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""연습 과제 1 채점기 — 실제 시험과 무관한 가상 과제용이다. 연습을 마치기 전에는 열지 마라.

기준 답을 하드코딩하지 않고, data/ 를 STAKEHOLDER.md 정의대로 직접 계산해서
응시자의 out/wafer_yield.csv, out/eqp_summary.csv 와 비교한다.

사용법:
    python3 check.py --version before --out 작업폴더/out_before   # 요구 변경 전 정의
    python3 check.py --version after  --out 작업폴더/out          # 요구 변경 후 정의(엣지 제외)
    python3 check.py --version after --show                       # 기준 답 요약(채점 뒤에만)

종료 코드: 0 통과 / 1 내용 불일치 / 2 파일·형식 오류
표준 라이브러리만 쓴다(Python 3.8+). 파일을 쓰지 않는다.
"""
import argparse
import csv
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
LOW_LIMIT = 0.90  # 90% 미만이면 저수율 (반올림 전 값으로 비교)
WAFER_COLS = ["lot_id", "wafer_no", "eqp_id", "total_dies", "good_dies", "yield_pct", "low_yield"]
EQP_COLS = ["eqp_id", "wafer_count", "total_dies", "good_dies", "yield_pct", "low_yield_wafers"]
VERSION_TEXT = {
    "before": "요구 변경 전 (엣지 다이 포함)",
    "after": "요구 변경 후 (엣지 다이 = die_map zone EDGE 를 분자·분모에서 제외)",
}
# 틀린 답이 어떤 정의와 맞는지 알려 주는 힌트용 대안 정의
ALT_POLICIES = [
    ("first", "최초 측정 기준(재검사 결과 무시)"),
    ("file_last", "파일에서 나중에 나온 행 기준(시각 정렬 안 함)"),
    ("naive_tz", "시각의 시간대 표기(Z, +09:00)를 떼고 비교"),
    ("all_rows", "재검사 행까지 다이 하나로 셈(중복 미제거)"),
    ("invalid_fail", "빈 bin·-999 를 불량으로 보고 분모에 포함"),
    ("any_pass", "한 번이라도 bin 1이면 양품"),
    ("map_total", "분모를 die_map 의 전체 다이 수로 둠(측정 안 된 다이 포함)"),
]


class FormatError(Exception):
    pass


# ---------------------------------------------------------------- 기준 답 계산

def parse_time(s, naive=False):
    """시각 문자열 → UTC 기준 비교 가능한 datetime. 표기 없으면 KST."""
    t = s.strip()
    if naive:
        t = t.replace("Z", "").replace("+09:00", "").replace("+00:00", "")
    elif t.endswith("Z"):
        t = t[:-1] + "+00:00"
    t = t.replace(" ", "T", 1)
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            d = datetime.strptime(t, fmt)
        except ValueError:
            continue
        if d.tzinfo is None:
            d = d.replace(tzinfo=KST)
        return d
    raise ValueError("시각 형식을 읽을 수 없음: %r" % s)


def norm_lot(s):
    return s.strip().upper()


def read_dicts(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def load_data(data_dir):
    need = ["eds_results.csv", "die_map.csv", "wafer_history.csv", "pm_log.csv"]
    for n in need:
        p = os.path.join(data_dir, n)
        if not os.path.isfile(p):
            raise FormatError("데이터 파일이 없다: %s\n  → make_data.py 를 먼저 실행하거나 --data 로 폴더를 지정하라." % p)
    zone = {}
    for r in read_dicts(os.path.join(data_dir, "die_map.csv")):
        zone[(int(r["die_x"]), int(r["die_y"]))] = r["zone"].strip().upper()
    eqp, proc = {}, {}
    for r in read_dicts(os.path.join(data_dir, "wafer_history.csv")):
        k = (norm_lot(r["lot_id"]), int(r["wafer_no"]))
        eqp[k] = r["eqp_id"].strip().upper()
        proc[k] = parse_time(r["process_time"])
    pms = []
    for r in read_dicts(os.path.join(data_dir, "pm_log.csv")):
        pms.append((r["eqp_id"].strip().upper(), r["pm_start"], r["pm_end"]))
    rows = []
    for i, r in enumerate(read_dicts(os.path.join(data_dir, "eds_results.csv"))):
        b = (r["bin"] or "").strip()
        try:
            bv = int(b)
        except ValueError:
            bv = None
        valid = bv is not None and bv >= 0  # 빈칸·-999(음수) = 측정 실패
        rows.append({
            "i": i,
            "lot": norm_lot(r["lot_id"]),
            "wafer": int(r["wafer_no"]),
            "xy": (int(r["die_x"]), int(r["die_y"])),
            "bin": bv if valid else None,
            "time": r["test_time"],
        })
    return {"zone": zone, "eqp": eqp, "proc": proc, "pms": pms, "rows": rows}


def compute(data, version, policy="ok"):
    """웨이퍼 표 계산. policy='ok' 가 STAKEHOLDER.md 정의, 나머지는 힌트용 오답 정의."""
    zone = data["zone"]
    naive = policy == "naive_tz"
    dies = defaultdict(list)
    for r in data["rows"]:
        if r["bin"] is None and policy != "invalid_fail":
            continue  # 측정 실패 행은 없는 것으로 본다
        key = (r["lot"], r["wafer"], r["xy"])
        if policy == "all_rows":
            key = key + (r["i"],)
        dies[key].append((parse_time(r["time"], naive), r["i"], r["bin"]))
    wafers = defaultdict(lambda: [0, 0])
    for key, recs in dies.items():
        if version == "after" and zone.get(key[2]) == "EDGE":
            continue
        if policy == "file_last":
            b = max(recs, key=lambda t: t[1])[2]
        elif policy == "first":
            b = min(recs)[2]
        elif policy == "any_pass":
            b = 1 if any(t[2] == 1 for t in recs) else 0
        else:
            b = max(recs)[2]  # 시간상 마지막 (유효) 측정
        w = wafers[(key[0], key[1])]
        w[0] += 1
        w[1] += 1 if b == 1 else 0
    if policy == "map_total":
        n_map = sum(1 for z in zone.values() if not (version == "after" and z == "EDGE"))
        for w in wafers.values():
            w[0] = n_map
    out = {}
    for k, (total, good) in wafers.items():
        ratio = float(good) / total if total else 0.0
        out[k] = {
            "eqp_id": data["eqp"].get(k, "?"),
            "total_dies": total,
            "good_dies": good,
            "yield_pct": round(ratio * 100.0, 2),
            "low_yield": "Y" if ratio < LOW_LIMIT else "N",
        }
    return out


def eqp_table(wafer_tab, mean=False):
    agg = defaultdict(lambda: {"wafer_count": 0, "total_dies": 0, "good_dies": 0,
                               "low_yield_wafers": 0, "ys": []})
    for w in wafer_tab.values():
        a = agg[w["eqp_id"]]
        a["wafer_count"] += 1
        a["total_dies"] += w["total_dies"]
        a["good_dies"] += w["good_dies"]
        a["low_yield_wafers"] += 1 if w["low_yield"] == "Y" else 0
        a["ys"].append(100.0 * w["good_dies"] / w["total_dies"] if w["total_dies"] else 0.0)
    for a in agg.values():
        if mean:
            a["yield_pct"] = round(sum(a["ys"]) / len(a["ys"]), 2)
        else:
            a["yield_pct"] = round(100.0 * a["good_dies"] / a["total_dies"], 2) if a["total_dies"] else 0.0
    return dict(agg)


# ---------------------------------------------------------------- 제출물 읽기

def read_submission(path, cols, label):
    """제출 CSV 를 읽어 (헤더 정규화된 dict 목록, 원래 순서 키 목록)을 돌려준다."""
    if not os.path.isfile(path):
        raise FormatError("%s 파일이 없다: %s\n  → TASK.md 의 제출물 위치·파일명을 확인하라." % (label, path))
    raw = open(path, "rb").read()
    text = None
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise FormatError("%s: 인코딩을 읽을 수 없다(UTF-8 로 저장하라)." % label)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise FormatError("%s: 파일이 비어 있다." % label)
    reader = csv.reader(lines)
    header = [h.strip().lower() for h in next(reader)]
    if len(header) == 1 and (";" in header[0] or "\t" in header[0]):
        raise FormatError("%s: 구분자가 쉼표(,)가 아닌 것 같다. 헤더: %r" % (label, header[0]))
    missing = [c for c in cols if c not in header]
    if missing:
        raise FormatError("%s: 필요한 열이 없다: %s\n  기대: %s\n  실제: %s"
                          % (label, ", ".join(missing), ", ".join(cols), ", ".join(header)))
    problems = []
    if header[:len(cols)] != cols:
        problems.append("열 순서가 TASK.md 와 다르다 (기대: %s)" % ", ".join(cols))
    extra = [h for h in header if h not in cols]
    if extra:
        problems.append("TASK.md 에 없는 열: %s" % ", ".join(extra))
    rows, bad = [], []
    for ln, rec in enumerate(reader, start=2):
        if len(rec) != len(header):
            bad.append("%d행: 열 수 %d (헤더는 %d)" % (ln, len(rec), len(header)))
            continue
        d = dict(zip(header, [v.strip() for v in rec]))
        d["_line"] = ln
        d["_raw"] = dict(zip(header, rec))
        rows.append(d)
    if bad:
        raise FormatError("%s: 열 수가 맞지 않는 행이 있다:\n  - %s" % (label, "\n  - ".join(bad[:5])))
    if not rows:
        raise FormatError("%s: 헤더만 있고 데이터 행이 없다." % label)
    return rows, problems


def to_int(v, what, ln, label):
    try:
        f = float(v)
        if f != int(f):
            raise ValueError
        return int(f)
    except ValueError:
        raise FormatError("%s %d행: %s 가 정수가 아니다: %r" % (label, ln, what, v))


def to_pct(v, ln, label):
    s = v.replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        raise FormatError("%s %d행: yield_pct 가 숫자가 아니다: %r (예: 93.27)" % (label, ln, v))


def to_yn(v, ln, label):
    s = v.strip().upper()
    if s in ("Y", "N"):
        return s
    raise FormatError("%s %d행: low_yield 는 Y 또는 N 이어야 한다: %r" % (label, ln, v))


def parse_wafer(rows):
    label = "wafer_yield.csv"
    out, order, notes = {}, [], []
    unnorm = pct_sign = 0
    for d in rows:
        ln = d["_line"]
        lot = norm_lot(d["lot_id"])
        if d["_raw"]["lot_id"] != lot:
            unnorm += 1
        if "%" in d["yield_pct"]:
            pct_sign += 1
        k = (lot, to_int(d["wafer_no"], "wafer_no", ln, label))
        if k in out:
            raise FormatError("%s %d행: 같은 웨이퍼가 두 번 나온다: %s-%d\n"
                              "  → lot_id 의 공백·대소문자를 통일하지 않았을 가능성이 크다." % (label, ln, k[0], k[1]))
        out[k] = {
            "eqp_id": d["eqp_id"].strip().upper(),
            "total_dies": to_int(d["total_dies"], "total_dies", ln, label),
            "good_dies": to_int(d["good_dies"], "good_dies", ln, label),
            "yield_pct": to_pct(d["yield_pct"], ln, label),
            "low_yield": to_yn(d["low_yield"], ln, label),
        }
        order.append(k)
    ys = [v["yield_pct"] for v in out.values()]
    if ys and max(ys) <= 1.0:
        raise FormatError("%s: yield_pct 가 모두 1 이하다 — 0~1 비율로 쓴 것 같다. %% 단위(예: 93.27)로 써라." % label)
    if pct_sign:
        notes.append("yield_pct 에 %% 기호가 붙은 행 %d개 — 숫자만 써라(예: 93.27)" % pct_sign)
    if unnorm:
        notes.append("lot_id 표기가 통일되지 않은 행 %d개 (앞뒤 공백·소문자)" % unnorm)
    return out, order, notes


def parse_eqp(rows):
    label = "eqp_summary.csv"
    out, order = {}, []
    for d in rows:
        ln = d["_line"]
        k = d["eqp_id"].strip().upper()
        if k in out:
            raise FormatError("%s %d행: 같은 설비가 두 번 나온다: %s" % (label, ln, k))
        out[k] = {
            "wafer_count": to_int(d["wafer_count"], "wafer_count", ln, label),
            "total_dies": to_int(d["total_dies"], "total_dies", ln, label),
            "good_dies": to_int(d["good_dies"], "good_dies", ln, label),
            "yield_pct": to_pct(d["yield_pct"], ln, label),
            "low_yield_wafers": to_int(d["low_yield_wafers"], "low_yield_wafers", ln, label),
        }
        order.append(k)
    ys = [v["yield_pct"] for v in out.values()]
    if ys and max(ys) <= 1.0:
        raise FormatError("%s: yield_pct 가 모두 1 이하다 — %% 단위(예: 93.27)로 써라." % label)
    return out, order


# ---------------------------------------------------------------- 비교

def fmt_key(k):
    return "%s-%s" % k if isinstance(k, tuple) else str(k)


def compare(ref, sub, fields, tol):
    """필드별 불일치 목록과 빠진/남는 키를 돌려준다."""
    missing = sorted(set(ref) - set(sub))
    extra = sorted(set(sub) - set(ref))
    diffs = defaultdict(list)
    for k in sorted(set(ref) & set(sub)):
        for f in fields:
            a, b = ref[k][f], sub[k][f]
            same = abs(a - b) <= tol + 1e-9 if f == "yield_pct" else a == b
            if not same:
                diffs[f].append("%s: 기대 %s, 제출 %s" % (fmt_key(k), a, b))
    return missing, extra, diffs


def best_hint(data, version, sub):
    """제출한 웨이퍼 표가 어떤 오답 정의와 가장 잘 맞는지 찾는다."""
    def score(tab):
        return sum(1 for k, v in sub.items() if k in tab and
                   tab[k]["total_dies"] == v["total_dies"] and tab[k]["good_dies"] == v["good_dies"])
    base = score(compute(data, version))
    cands = [(p, text, version) for p, text in ALT_POLICIES]
    other = "after" if version == "before" else "before"
    cands.append(("ok", "다른 버전(--version %s)" % other, other))
    best = None
    for p, text, ver in cands:
        s = score(compute(data, ver, p))
        if s > base and (best is None or s > best[0]):
            best = (s, text)
    return best


def check(args):
    here = os.path.dirname(os.path.abspath(__file__))
    data_dir = args.data or os.path.join(os.path.dirname(here), "data")
    out_dir = args.out
    wafer_path = args.wafer or os.path.join(out_dir, "wafer_yield.csv")
    eqp_path = args.eqp or os.path.join(out_dir, "eqp_summary.csv")
    data = load_data(data_dir)
    ref_w = compute(data, args.version)
    ref_e = eqp_table(ref_w)

    print("## 연습 과제 1 채점 — %s" % VERSION_TEXT[args.version])
    print("- 데이터: %s" % data_dir)
    print("- 제출: %s, %s" % (wafer_path, eqp_path))
    print("- 허용 오차: yield_pct ±%.2f, 개수는 정확히 일치" % args.tol)
    print("")

    fails, fmt_errors = [], []
    sub_w = sub_e = None
    order_w = order_e = []
    try:
        rows, probs = read_submission(wafer_path, WAFER_COLS, "wafer_yield.csv")
        sub_w, order_w, notes = parse_wafer(rows)
        for p in probs + notes:
            print("❌ wafer_yield.csv 형식: %s" % p)
            fails.append(p)
    except FormatError as e:
        fmt_errors.append(str(e))
    try:
        rows, probs = read_submission(eqp_path, EQP_COLS, "eqp_summary.csv")
        sub_e, order_e = parse_eqp(rows)
        for p in probs:
            print("❌ eqp_summary.csv 형식: %s" % p)
            fails.append(p)
    except FormatError as e:
        fmt_errors.append(str(e))
    for e in fmt_errors:
        print("❌ 형식 오류: %s" % e)

    if sub_w is not None:
        if order_w != sorted(order_w):
            print("❌ wafer_yield.csv 정렬: lot_id, wafer_no 오름차순이 아니다")
            fails.append("sort_w")
        miss, extra, diffs = compare(ref_w, sub_w, ["eqp_id", "total_dies", "good_dies", "yield_pct", "low_yield"], args.tol)
        if miss:
            print("❌ 빠진 웨이퍼 %d개: %s" % (len(miss), ", ".join(fmt_key(k) for k in miss[:6])))
            fails.append("miss_w")
        if extra:
            print("❌ 없어야 할 웨이퍼 %d개: %s" % (len(extra), ", ".join(fmt_key(k) for k in extra[:6])))
            fails.append("extra_w")
        for f in ["eqp_id", "total_dies", "good_dies", "yield_pct", "low_yield"]:
            if diffs.get(f):
                print("❌ 웨이퍼 %s 불일치 %d건 — 예: %s" % (f, len(diffs[f]), "; ".join(diffs[f][:3])))
                fails.append("w_" + f)
            elif not miss or len(miss) < len(ref_w):
                print("✅ 웨이퍼 %s 일치 (%d개 웨이퍼)" % (f, len(set(ref_w) & set(sub_w))))
        if any(diffs.get(f) for f in ("total_dies", "good_dies")):
            h = best_hint(data, args.version, sub_w)
            if h:
                print("   힌트: 제출 값이 '%s' 정의와 더 많이 맞는다(%d개 웨이퍼). STAKEHOLDER.md 답을 다시 보라." % (h[1], h[0]))
        ref_low = sorted(fmt_key(k) for k, v in ref_w.items() if v["low_yield"] == "Y")
        sub_low = sorted(fmt_key(k) for k, v in sub_w.items() if v["low_yield"] == "Y")
        if ref_low != sub_low:
            print("   저수율 목록 — 기대 %d개, 제출 %d개 (자세한 목록은 --show)" % (len(ref_low), len(sub_low)))

    if sub_e is not None:
        if order_e != sorted(order_e):
            print("❌ eqp_summary.csv 정렬: eqp_id 오름차순이 아니다")
            fails.append("sort_e")
        miss, extra, diffs = compare(ref_e, sub_e, ["wafer_count", "total_dies", "good_dies", "yield_pct", "low_yield_wafers"], args.tol)
        if miss or extra:
            print("❌ 설비 목록 불일치 — 빠짐: %s / 남음: %s" % (", ".join(miss) or "없음", ", ".join(extra) or "없음"))
            fails.append("eqp_keys")
        for f in ["wafer_count", "total_dies", "good_dies", "yield_pct", "low_yield_wafers"]:
            if diffs.get(f):
                print("❌ 설비 %s 불일치 %d건 — 예: %s" % (f, len(diffs[f]), "; ".join(diffs[f][:3])))
                fails.append("e_" + f)
            else:
                print("✅ 설비 %s 일치" % f)
        if diffs.get("yield_pct") and sub_w is not None:
            # 제출한 웨이퍼 표로 계산한 '웨이퍼 평균'과 맞고 '다이 합산'과는 다르면 힌트
            mean_tab, sum_tab = eqp_table(sub_w, mean=True), eqp_table(sub_w)
            hits = sum(1 for k, v in sub_e.items() if k in mean_tab
                       and abs(mean_tab[k]["yield_pct"] - v["yield_pct"]) <= args.tol + 1e-9
                       and abs(sum_tab[k]["yield_pct"] - v["yield_pct"]) > args.tol + 1e-9)
            if hits:
                print("   힌트: 설비 수율이 '웨이퍼 수율 단순 평균'과 맞는다. 정의는 다이 합산(good 합 ÷ total 합)이다.")
        if sub_w is not None and fails and any(x.startswith("w_") for x in fails):
            print("   참고: 웨이퍼 표가 틀리면 설비 표도 따라 틀린다. 웨이퍼 표부터 고쳐라.")

    report = os.path.join(os.path.dirname(os.path.abspath(wafer_path)), "report.md")
    if os.path.isfile(report):
        print("ℹ️ report.md 있음 — 자동 채점하지 않는다. .answer/README.md 의 체크리스트로 직접 확인.")
    else:
        print("⚠️ report.md 없음 (%s) — 제출물 3번. 자동 채점은 안 하지만 빠뜨리면 안 된다." % report)

    print("")
    if fmt_errors:
        print("**결과: 형식 오류 %d건** — 위 메시지대로 파일을 고친 뒤 다시 채점하라. (종료 코드 2)" % len(fmt_errors))
        return 2
    if fails:
        print("**결과: 불일치 %d항목** — 통과 아님. (종료 코드 1)" % len(fails))
        return 1
    print("**결과: 통과** — 웨이퍼 %d개·설비 %d개가 기준 답과 일치. (리포트는 따로 확인) (종료 코드 0)" % (len(ref_w), len(ref_e)))
    return 0


def show(args):
    here = os.path.dirname(os.path.abspath(__file__))
    data = load_data(args.data or os.path.join(os.path.dirname(here), "data"))
    ver = args.version
    w = compute(data, ver)
    e = eqp_table(w)
    print("## 기준 답 요약 — %s" % VERSION_TEXT[ver])
    low = sorted(k for k, v in w.items() if v["low_yield"] == "Y")
    print("- 웨이퍼 %d개, 저수율 %d개: %s" % (len(w), len(low), ", ".join(
        "%s(%.2f%%, %s)" % (fmt_key(k), w[k]["yield_pct"], w[k]["eqp_id"]) for k in low)))
    other = compute(data, "after" if ver == "before" else "before")
    olow = set(k for k, v in other.items() if v["low_yield"] == "Y")
    if set(low) != olow:
        print("- 다른 버전과 저수율 차이: 이 버전에만 %s / 다른 버전에만 %s" % (
            ", ".join(fmt_key(k) for k in sorted(set(low) - olow)) or "없음",
            ", ".join(fmt_key(k) for k in sorted(olow - set(low))) or "없음"))
    print("")
    print("| eqp_id | wafer_count | total_dies | good_dies | yield_pct | low_yield_wafers |")
    print("|---|---|---|---|---|---|")
    for k in sorted(e):
        a = e[k]
        print("| %s | %d | %d | %d | %.2f | %d |" % (k, a["wafer_count"], a["total_dies"], a["good_dies"], a["yield_pct"], a["low_yield_wafers"]))
    print("")
    print("PM 전후 (공정 시각 KST, pm_log 는 UTC):")
    for eq, s, t in data["pms"]:
        start, end = parse_time(s), parse_time(t)
        bef = [k for k in w if w[k]["eqp_id"] == eq and data["proc"][k] < start]
        aft = [k for k in w if w[k]["eqp_id"] == eq and data["proc"][k] >= end]

        def y(ks):
            tt = sum(w[k]["total_dies"] for k in ks)
            return "%.2f%%(%d매)" % (100.0 * sum(w[k]["good_dies"] for k in ks) / tt, len(ks)) if tt else "-"
        wrong_end = parse_time(t, naive=True)  # UTC 를 KST 로 잘못 읽은 경우
        moved = sorted(k for k in bef if data["proc"][k] >= wrong_end)
        line = "- %s PM %s~%s KST: 전 %s / 후 %s" % (
            eq, start.astimezone(KST).strftime("%m-%d %H:%M"), end.astimezone(KST).strftime("%H:%M"), y(bef), y(aft))
        if moved:
            line += " / PM 시각을 KST 로 잘못 읽으면 PM 뒤로 잘못 분류: %s" % ", ".join(fmt_key(k) for k in moved)
        print(line)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="연습 과제 1 채점기 (가상 과제)")
    ap.add_argument("--version", choices=["before", "after"], required=True,
                    help="before=요구 변경 전 정의, after=60분 요구 변경 후 정의")
    ap.add_argument("--out", default="out", help="제출 폴더 (기본: ./out)")
    ap.add_argument("--wafer", help="wafer_yield.csv 경로 (기본: OUT/wafer_yield.csv)")
    ap.add_argument("--eqp", help="eqp_summary.csv 경로 (기본: OUT/eqp_summary.csv)")
    ap.add_argument("--data", help="data 폴더 (기본: 과제 폴더의 data/)")
    ap.add_argument("--tol", type=float, default=0.01, help="yield_pct 허용 오차 (기본 0.01)")
    ap.add_argument("--show", action="store_true", help="기준 답 요약만 출력 (채점이 끝난 뒤에만)")
    args = ap.parse_args(argv)
    try:
        return show(args) if args.show else check(args)
    except FormatError as e:
        print("❌ %s" % e)
        return 2
    except (KeyError, ValueError) as e:
        print("❌ 데이터를 읽다가 멈췄다: %s — data/ 가 make_data.py 로 만든 원본인지 확인하라." % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
