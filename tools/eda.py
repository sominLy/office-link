#!/usr/bin/env python3
"""eda.py — 데이터 파일 빠른 정찰 (표준 라이브러리만, 파일을 쓰지 않음).

사용:
  python3 ~/hynix-kit/tools/eda.py PATH [PATH ...] [--top 5] [--max-cols 60]
      [--sample 3] [--sep ,] [--encoding auto] [--brief] [--group COL] [--json]

PATH가 폴더면 데이터 파일 목록(크기)을 보여 주고 앞의 10개를 요약한다.
형식: csv/tsv/txt, json, jsonl/ndjson, xlsx(openpyxl 필요), parquet(pandas+pyarrow 필요).
종료 코드: 0 = 정상, 1 = 읽지 못한 파일 있음, 2 = 사용법 오류.
"""
import argparse
import codecs
import csv
import io
import json
import os
import random
import re
import sys
import time
from array import array
from collections import Counter
from itertools import combinations

DATA_EXT = {'.csv', '.tsv', '.txt', '.dat', '.json', '.jsonl', '.ndjson',
            '.xlsx', '.xlsm', '.xls', '.parquet', '.pq'}
SKIP_DIRS = {'.git', 'node_modules', '__pycache__', 'venv', '.venv', '.idea', '.vscode'}
MISSING = {'', 'na', 'n/a', 'nan', 'null', 'none', '-', '#n/a', 'nat'}
BOOLS = {'true', 'false', 't', 'f', 'yes', 'no', 'y', 'n'}
SENTINELS = (-1, -999, -9999, 999, 9999, 99999)
SENT_SET = set(SENTINELS)
ENCODINGS = ('utf-8-sig', 'cp949', 'euc-kr', 'latin-1')
UNIQUE_CAP = 50000      # 고유값 저장 상한
SAMPLE_CAP = 200000     # 분위수용 숫자 저장 상한(결정적 표본)
DUP_CAP = 2000000       # 완전 중복 행 검사 상한(행)
KEY_ROW_CAP = 2000000   # 키 탐색에 쓰는 행 상한
KEY_TIME = 5.0          # 복합 키 탐색 시간 제한(초)
KEY_COMBO_CAP = 200     # 복합 키 조합 상한
MAX_FILES = 10          # 폴더에서 요약할 파일 수
MAX_ID_COLS = 8

MISS, INT, FLOAT, BOOL, DTIME, DATE, STR = range(7)
TNAME = ('missing', 'int', 'float', 'bool', 'datetime', 'date', 'str')
DIGIT9 = str.maketrans('0123456789', '9999999999')

_TZ = r'\s*(Z|UTC|GMT|KST|[+-]\d{2}(?::?\d{2})?)?$'
_TIME = r'(?:[T ]+(\d{1,2}):(\d{2})(?::(\d{2})(?:[.,]\d+)?)?)?'
DT_YMD = re.compile(r'(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})' + _TIME + _TZ, re.I)
DT_DMY = re.compile(r'(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})' + _TIME + _TZ, re.I)


class EdaError(Exception):
    """사용자에게 그대로 보여 줄 오류."""


# ---------------------------------------------------------------- 값 분류

def classify(v):
    """값 하나 → (타입, 숫자, 날짜정보, 결측표기, 앞뒤공백, 앞자리0)."""
    if v is None:
        return (MISS, None, None, '(없음)', False, False)
    st = v.strip()
    ws = len(st) != len(v)
    if not st:
        return (MISS, None, None, '(빈칸)', False, False)
    if len(st) <= 5:
        low = st.lower()
        if low in MISSING:
            return (MISS, None, None, st, False, False)
        if low in BOOLS:
            return (BOOL, None, None, None, ws, False)
    c0 = st[0]
    if c0 in '+-.0123456789' and '_' not in st:
        try:
            iv = int(st)
            body = st.lstrip('+-')
            return (INT, iv, None, None, ws, len(body) > 1 and body[0] == '0')
        except ValueError:
            pass
        try:
            fv = float(st)
            if fv == fv and fv not in (float('inf'), float('-inf')):
                return (FLOAT, fv, None, None, ws, False)
            return (STR, None, None, None, ws, False)
        except ValueError:
            pass
        if '0' <= c0 <= '9':
            d = parse_dt(st)
            if d is not None:
                return (DTIME if d[0][3] >= 0 else DATE, None, d, None, ws, False)
    return (STR, None, None, None, ws, False)


def parse_dt(st):
    m = DT_YMD.match(st)
    amb = False
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = DT_DMY.match(st)
        if not m:
            return None
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if a > 12:
            d, mo = a, b
        else:
            mo, d = a, b
            amb = b <= 12 and a != b
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return None
    if m.group(4) is not None:
        H, M = int(m.group(4)), int(m.group(5))
        S = int(m.group(6)) if m.group(6) else 0
        if H > 23 or M > 59 or S > 60:
            return None
    else:
        H = M = S = -1
    tz = m.group(7)
    if tz is None:
        tzk = '없음'
        body = st
    else:
        body = st[:m.start(7)].rstrip()
        tu = tz.upper()
        if tu in ('Z', 'UTC', 'GMT'):
            tzk = 'Z/UTC'
        elif tu == 'KST':
            tzk = 'KST'
        else:
            s = tz.replace(':', '')
            if len(s) == 3:
                s += '00'
            tzk = '%s:%s' % (s[:3], s[3:5])
    return ((y, mo, d, H, M, S), body.translate(DIGIT9), tzk, st, amb)


def fmt_dt(t):
    if t[3] < 0:
        return '%04d-%02d-%02d' % t[:3]
    return '%04d-%02d-%02d %02d:%02d:%02d' % t


# ---------------------------------------------------------------- 열 누적기

class Col(object):
    __slots__ = ('name', 'cache', 'missing', 'miss_tok', 'tc', 'ws', 'counts', 'uover',
                 'rep', 'uniq', 'nn', 'nsum', 'nmin', 'nmax', 'neg', 'zero', 'sent',
                 'sample', 'rnd', 'lead0', 'dmin', 'dmax', 'shapes', 'tzs', 'amb')

    def __init__(self, name):
        self.name = name
        self.cache = {}
        self.missing = 0
        self.miss_tok = {}
        self.tc = [0] * 7
        self.ws = 0
        self.counts = {}
        self.uover = False
        self.rep = False
        self.uniq = None
        self.nn = 0
        self.nsum = 0
        self.nmin = None
        self.nmax = None
        self.neg = 0
        self.zero = 0
        self.sent = {}
        self.sample = []
        self.rnd = random.Random(12345)
        self.lead0 = 0
        self.dmin = None
        self.dmax = None
        self.shapes = {}
        self.tzs = {}
        self.amb = 0

    def add(self, v):
        cache = self.cache
        info = cache.get(v)
        if info is None:
            info = classify(v)
            if len(cache) < UNIQUE_CAP:
                cache[v] = info
        t = info[0]
        if t == MISS:
            mt = self.miss_tok
            k = info[3]
            mt[k] = mt.get(k, 0) + 1
            self.missing += 1
            return
        self.tc[t] += 1
        if info[4]:
            self.ws += 1
        cnt = self.counts
        c = cnt.get(v)
        if c is not None:
            cnt[v] = c + 1
            self.rep = True
        elif self.uover:
            if not self.rep:
                u = self.uniq
                if v in u:
                    self.rep = True
                    self.uniq = None
                elif len(u) < KEY_ROW_CAP:
                    u.add(v)
                else:
                    self.rep = True  # 확인 불가 → 키로 보지 않음
                    self.uniq = None
        elif len(cnt) >= UNIQUE_CAP:
            self.uover = True
            if not self.rep:
                self.uniq = {v}
        else:
            cnt[v] = 1
        num = info[1]
        if num is not None:
            self.nn += 1
            self.nsum += num
            if self.nmin is None or num < self.nmin:
                self.nmin = num
            if self.nmax is None or num > self.nmax:
                self.nmax = num
            if num < 0:
                self.neg += 1
            elif num == 0:
                self.zero += 1
            if num in SENT_SET:
                self.sent[num] = self.sent.get(num, 0) + 1
            if info[5]:
                self.lead0 += 1
            s = self.sample
            if len(s) < SAMPLE_CAP:
                s.append(num)
            else:
                j = self.rnd.randrange(self.nn)
                if j < SAMPLE_CAP:
                    s[j] = num
        elif info[2] is not None:
            d = info[2]
            tup = d[0]
            if self.dmin is None or tup < self.dmin:
                self.dmin = tup
            if self.dmax is None or tup > self.dmax:
                self.dmax = tup
            sh = self.shapes.get(d[1])
            if sh is None:
                self.shapes[d[1]] = [1, d[3]]
            else:
                sh[0] += 1
            if t == DTIME:
                self.tzs[d[2]] = self.tzs.get(d[2], 0) + 1
            if d[4]:
                self.amb += 1

    # -- 끝난 뒤 요약
    def summary(self, rows, top):
        n = sum(self.tc)
        tc = self.tc
        fams = [('int', tc[INT]), ('float', tc[FLOAT]), ('bool', tc[BOOL]),
                ('datetime', tc[DTIME]), ('date', tc[DATE]), ('str', tc[STR])]
        present = [(k, c) for k, c in fams if c]
        famset = set()
        for k, _ in present:
            famset.add({'int': 'num', 'float': 'num', 'datetime': 'dt', 'date': 'dt'}.get(k, k))
        if n == 0:
            typ = 'empty'
        elif famset == {'bool', 'str'}:
            typ = 'str'  # 'y'/'n' 같은 짧은 글자가 섞인 문자열 열
        elif len(famset) == 1:
            f = famset.pop()
            if f == 'num':
                typ = 'float' if tc[FLOAT] else 'int'
            elif f == 'dt':
                typ = 'datetime' if tc[DTIME] else 'date'
            else:
                typ = f
        else:
            typ = 'mixed'
        uniq = len(self.counts)
        uniq_s = ('>%d' % UNIQUE_CAP) if self.uover else uniq
        is_key = (rows > 1 and self.missing == 0 and n == rows and not self.rep)
        out = {
            'name': self.name, 'type': typ, 'missing': self.missing,
            'missing_pct': round(100.0 * self.missing / rows, 2) if rows else 0.0,
            'unique': uniq_s, 'unique_all': is_key,
        }
        if typ == 'mixed':
            out['type_mix'] = {k: round(100.0 * c / n, 1) for k, c in present}
        notes = []
        # 상위 값
        if n:
            mc = Counter(self.counts).most_common(top) if self.counts else []
            out['top'] = [[k, c, round(100.0 * c / rows, 1)] for k, c in mc]
        # 숫자
        if self.nn:
            s = sorted(self.sample)
            ln = len(s)

            def q(p):
                return s[min(ln - 1, max(0, int(round(p * (ln - 1)))))]
            out['num'] = {'min': self.nmin, 'p1': q(0.01), 'p50': q(0.5), 'p99': q(0.99),
                          'max': self.nmax, 'mean': self.nsum / float(self.nn),
                          'neg': self.neg, 'zero': self.zero, 'count': self.nn,
                          'sampled': self.nn > SAMPLE_CAP}
            p1, p99 = out['num']['p1'], out['num']['p99']
            sus = []
            for v in SENTINELS:
                c = self.sent.get(v)
                if v == -1 and c != self.neg:
                    continue  # 다른 음수도 있으면 -1은 정상 값일 수 있음
                if not c or is_key:
                    continue
                if (v < 0 and (v <= p1 or v == self.nmin)) or (v > 0 and (v >= p99 or v == self.nmax)):
                    sus.append([v, c])
            if sus:
                out['sentinels'] = sus
                notes.append('센티넬 의심: ' + ', '.join('%s ×%d' % (v, c) for v, c in sus))
            if self.lead0:
                notes.append('앞자리 0 숫자 %d개 → 문자열 ID로 읽어야 할 수 있음' % self.lead0)
            if typ == 'int' and not self.uover and \
                    set(k.strip() for k in self.counts) == {'0', '1'}:
                notes.append('0/1 값뿐 → 플래그(불리언)일 수 있음')
        # 날짜
        if self.dmin is not None:
            out['date'] = {'min': fmt_dt(self.dmin), 'max': fmt_dt(self.dmax)}
            if len(self.shapes) > 1:
                tot = sum(c for c, _ in self.shapes.values())
                sh = sorted(self.shapes.values(), key=lambda x: -x[0])
                out['date']['formats'] = [[ex, c] for c, ex in sh[:5]]
                notes.append('날짜 형식 섞임: ' + ', '.join(
                    "'%s'형 %s" % (ex, pct(c, tot)) for c, ex in sh[:3]))
            if len(self.tzs) > 1:
                tot = sum(self.tzs.values())
                tz = sorted(self.tzs.items(), key=lambda x: -x[1])
                out['date']['tz'] = dict(tz)
                notes.append('시간대 표기 섞임: ' + ', '.join('%s %s' % (k, pct(c, tot)) for k, c in tz)
                             + ' → 기준 시간대 확인')
            elif len(self.tzs) == 1:
                out['date']['tz'] = dict(self.tzs)
            if self.amb:
                notes.append('일/월 순서 모호한 값 %d개(예: 03/04/2024)' % self.amb)
        # 결측 표기
        if self.missing:
            out['missing_tokens'] = dict(self.miss_tok)
            odd = [k for k in self.miss_tok if k not in ('(빈칸)', '(없음)')]
            if odd or len(self.miss_tok) > 1:
                notes.append('결측 표기: ' + ', '.join(
                    "'%s' %d" % (k, c) for k, c in sorted(self.miss_tok.items(), key=lambda x: -x[1])))
        if n == 0:
            notes.append('전부 결측')
        elif uniq == 1 and not self.uover:
            notes.append('값이 하나뿐(상수)')
        if typ == 'mixed':
            dom = max(present, key=lambda x: x[1])[0]
            dom_f = {'int': 'num', 'float': 'num', 'datetime': 'dt', 'date': 'dt'}.get(dom, dom)
            ex = []
            for k, info in self.cache.items():
                if info[0] == MISS:
                    continue
                f = {INT: 'num', FLOAT: 'num', DTIME: 'dt', DATE: 'dt', BOOL: 'bool', STR: 'str'}[info[0]]
                if f != dom_f:
                    ex.append(k)
                    if len(ex) >= 3:
                        break
            out['mixed_examples'] = ex
            notes.append('타입 섞임: ' + ', '.join('%s %s%%' % (k, v) for k, v in out['type_mix'].items())
                         + ' (예외 예: ' + ', '.join(repr(short(e, 15)) for e in ex) + ')')
        if self.ws:
            out['whitespace'] = self.ws
            notes.append('앞뒤 공백 %d개' % self.ws)
        # 대소문자/공백 변형
        if self.counts and typ in ('str', 'mixed', 'bool'):
            groups = {}
            for k in self.counts:
                groups.setdefault(' '.join(k.split()).lower(), []).append(k)
            conf = [g for g in groups.values() if len(g) > 1]
            if conf:
                conf.sort(key=lambda g: -sum(self.counts[k] for k in g))
                out['variants'] = [g[:4] for g in conf[:5]]
                notes.append('대소문자·공백 변형 %d묶음: %s' % (
                    len(conf), ' / '.join(repr(k) for k in conf[0][:3])))
        out['notes'] = notes
        return out


def pct(c, tot):
    return ('%.1f%%' % (100.0 * c / tot)) if tot else '-'


def short(s, n=20):
    s = str(s).replace('\n', ' ').replace('\r', ' ')
    return s if len(s) <= n else s[:n - 1] + '…'


def fmtn(x):
    if isinstance(x, float):
        if x.is_integer() and abs(x) < 1e15:
            return str(int(x))
        return '%.6g' % x
    return str(x)


def human(n):
    for u in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or u == 'GB':
            return ('%d%s' % (n, u)) if u == 'B' else ('%.1f%s' % (n, u))
        n /= 1024.0


# ---------------------------------------------------------------- 이름·역할

ROLE_ORDER = ('time', 'lot', 'wafer', 'x', 'y', 'die', 'bin', 'passfail', 'test', 'eqp')
ROLE_TOK = {
    'time': {'time', 'timestamp', 'ts', 'datetime', 'date', 'dt', 'dttm', 'start', 'end'},
    'lot': {'lot', 'lotid', 'lotno'},
    'wafer': {'wafer', 'waferid', 'waferno', 'wf', 'wfr', 'wfid', 'slot'},
    'x': {'x', 'diex', 'xcoord', 'xpos', 'coordx', 'xaddr', 'xadr', 'dx'},
    'y': {'y', 'diey', 'ycoord', 'ypos', 'coordy', 'yaddr', 'yadr', 'dy'},
    'die': {'die', 'dieid', 'chip', 'chipid'},
    'bin': {'bin', 'hbin', 'sbin', 'hardbin', 'softbin', 'bincode', 'binno'},
    'passfail': {'pass', 'fail', 'pf', 'passfail', 'result', 'judge', 'judgement', 'judgment', 'ok', 'ng'},
    'test': {'test', 'retest', 'insertion', 'ins', 'step', 'stage', 'touchdown', 'td', 'attempt', 'seq', 'try'},
    'eqp': {'eqp', 'eqpid', 'equip', 'equipment', 'tool', 'toolid', 'chamber', 'ch', 'chm', 'tester',
            'prober', 'probecard', 'machine', 'line'},
}
ID_EXTRA = {'id', 'key', 'no', 'seq', 'code', 'sn', 'serial', 'site', 'unit', 'num', 'idx', 'index'}


def name_tokens(name):
    parts = re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+', str(name))
    toks = [p.lower() for p in parts]
    joined = re.sub(r'[^0-9a-z]', '', str(name).lower())
    if joined:
        toks.append(joined)
    return toks


KO_ROLE = (('time', ('시간', '시각', '일시', '날짜', '일자')), ('lot', ('로트', '랏')),
           ('wafer', ('웨이퍼',)), ('passfail', ('판정', '양불', '합불')),
           ('test', ('재검사', '검사차수', '공정단계')), ('eqp', ('장비', '설비', '챔버', '테스터')))


def role_of(name, typ):
    for r, kws in KO_ROLE:
        if any(k in str(name) for k in kws):
            return r
    toks = name_tokens(name)
    for r in ROLE_ORDER:
        rt = ROLE_TOK[r]
        for t in toks:
            if t in rt:
                return r
            if r == 'lot' and t.startswith('lot'):
                return r
            if r == 'wafer' and t.startswith('wafer'):
                return r
            if r == 'bin' and t.startswith('bin'):
                return r
    if typ in ('datetime', 'date'):
        return 'time'
    return None


def is_id_like(name, role):
    if role and role not in ('bin', 'passfail'):
        return True
    toks = name_tokens(name)
    return any(t in ID_EXTRA for t in toks) or str(name).lower().endswith('id')


# ---------------------------------------------------------------- 읽기

def detect_encoding(path):
    for enc in ENCODINGS:
        dec = codecs.getincrementaldecoder(enc)()
        try:
            with open(path, 'rb') as f:
                while True:
                    b = f.read(1 << 20)
                    if not b:
                        dec.decode(b'', True)
                        break
                    dec.decode(b)
            return enc
        except UnicodeDecodeError:
            continue
    return 'latin-1'


def enc_label(path, enc):
    if enc == 'utf-8-sig':
        with open(path, 'rb') as f:
            return 'utf-8 (BOM)' if f.read(3) == codecs.BOM_UTF8 else 'utf-8'
    return enc


def _score(text, sep):
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=sep) if r]
    if not rows:
        return (0, 0)
    cnt = Counter(len(r) for r in rows)
    m, c = cnt.most_common(1)[0]
    if m <= 1:
        return (0, 0)
    return (round(c / float(len(rows)), 2), m)


def sniff_sep(path, enc, ext):
    with open(path, 'r', encoding=enc, newline='') as f:
        text = f.read(65536)
        more = f.read(1)
    lines = text.splitlines()
    if more and len(lines) > 1:
        lines = lines[:-1]
    lines = [l for l in lines if l.strip()][:60]
    text = '\n'.join(lines)
    if not text:
        return ','
    if ext == '.tsv' and _score(text, '\t')[0] >= 0.8:
        return '\t'
    try:
        d = csv.Sniffer().sniff(text, delimiters=',;\t|')
        sc = _score(text, d.delimiter)
        if sc[1] > 1 and sc[0] >= 0.8:
            return d.delimiter
    except csv.Error:
        pass
    best, bs = ',', (0, 0)
    for sep in (',', ';', '\t', '|'):
        sc = _score(text, sep)
        if sc > bs:
            best, bs = sep, sc
    return best


def fix_header(raw, issues):
    names, seen, fixed = [], {}, 0
    for i, h in enumerate(raw):
        h = '' if h is None else str(h)
        nm = h if h.strip() else 'col_%d' % (i + 1)
        if not h.strip():
            fixed += 1
        if nm in seen:
            seen[nm] += 1
            nm = '%s.%d' % (nm, seen[nm])
            fixed += 1
        else:
            seen[nm] = 1
        names.append(nm)
    if fixed:
        issues.append('헤더 이름이 비었거나 중복 %d개 → 자동 이름(col_N, 이름.2)' % fixed)
    sp = [h for h in raw if h is not None and str(h) != str(h).strip() and str(h).strip()]
    if sp:
        issues.append('열 이름 앞뒤 공백: ' + ', '.join(repr(str(h)) for h in sp[:5]))
    if raw and all(classify(None if h is None else str(h))[0] in (INT, FLOAT) for h in raw):
        issues.append('첫 줄이 숫자뿐 → 헤더가 없는 파일일 수 있음')
    return names


def read_csv(path, enc, sep, issues, stats):
    """(열 이름, 행 반복자). 행은 열 수에 맞춰 자르거나 None으로 채움."""
    f = open(path, 'r', encoding=enc, newline='')
    reader = csv.reader(f, delimiter=sep)
    header = None
    while header is None:
        try:
            r = next(reader)
        except StopIteration:
            f.close()
            raise EdaError('빈 파일(내용 없음)')
        except csv.Error as e:
            f.close()
            raise EdaError('첫 줄을 CSV로 읽지 못함: %s' % e)
        if r and any(x.strip() for x in r):
            header = r
    cols = fix_header(header, issues)
    H = len(cols)

    def gen():
        short_n = long_n = multi = blank = 0
        bad_lines, multi_lines, err = [], [], []
        prev = reader.line_num
        try:
            while True:
                try:
                    r = next(reader)
                except StopIteration:
                    break
                except csv.Error as e:
                    err.append('줄 %d: %s' % (reader.line_num, e))
                    prev = reader.line_num
                    if len(err) > 1000:
                        break
                    continue
                ln = reader.line_num
                if ln - prev > 1:
                    multi += 1
                    if len(multi_lines) < 5:
                        multi_lines.append(prev + 1)
                prev = ln
                L = len(r)
                if L != H:
                    if L == 0 or (L == 1 and not r[0].strip()):
                        blank += 1
                        continue
                    if L < H:
                        short_n += 1
                        r = r + [None] * (H - L)
                    else:
                        long_n += 1
                        r = r[:H]
                    if len(bad_lines) < 5:
                        bad_lines.append(ln)
                yield r
        finally:
            f.close()
            if short_n or long_n:
                issues.append('열 수가 헤더(%d)와 다른 행 %d개(짧음 %d, 김 %d — 긴 행의 초과분은 무시, 짧은 행은 결측 처리), 줄: %s'
                              % (H, short_n + long_n, short_n, long_n, ', '.join(map(str, bad_lines))))
            if multi:
                issues.append('여러 줄에 걸친 행 %d개(따옴표 안 줄바꿈 또는 깨진 따옴표), 시작 줄: %s'
                              % (multi, ', '.join(map(str, multi_lines))))
            if err:
                issues.append('CSV 파싱 오류 %d건(해당 행 건너뜀): %s' % (len(err), '; '.join(err[:3])))
            if blank:
                stats['blank_lines'] = blank
            stats['ragged'] = short_n + long_n
    return cols, gen()


def tostr(v):
    if v is None:
        return None
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, (int, float)):
        return repr(v) if isinstance(v, float) else str(v)
    if isinstance(v, (dict, list)):
        return short(json.dumps(v, ensure_ascii=False, sort_keys=True), 200)
    if hasattr(v, 'isoformat'):
        try:
            return v.isoformat(' ')
        except TypeError:
            return v.isoformat()
    return str(v)


def records_to_table(recs, issues):
    if not recs:
        return [], iter(())
    if all(isinstance(r, dict) for r in recs):
        cols, seen = [], set()
        for r in recs:
            for k in r:
                if k not in seen:
                    seen.add(k)
                    cols.append(k)
        absent = sum(1 for r in recs if len(r) != len(cols))
        if absent:
            issues.append('일부 키가 없는 레코드 %d개(없는 키는 결측 처리)' % absent)
        nested = [k for k in cols if any(isinstance(r.get(k), (dict, list)) for r in recs[:200])]
        if nested:
            issues.append('중첩(객체/배열) 값 열: %s → 문자열로 요약함, 필요하면 펼칠 것' % ', '.join(map(str, nested[:5])))
        names = fix_header([str(c) for c in cols], issues)
        return names, ([tostr(r.get(k)) for k in cols] for r in recs)
    if all(isinstance(r, list) for r in recs):
        issues.append('배열의 배열 → 첫 배열을 헤더로 봄')
        names = fix_header([tostr(x) for x in recs[0]], issues)
        H = len(names)
        return names, ([tostr(x) for x in (r + [None] * H)[:H]] for r in recs[1:])
    return ['value'], ([tostr(r)] for r in recs)


def read_json(path, enc, issues):
    with open(path, 'r', encoding=enc) as f:
        txt = f.read()
    if not txt.strip():
        raise EdaError('빈 파일(내용 없음)')
    try:
        obj = json.loads(txt)
    except ValueError as e:
        if 'Extra data' in str(e):
            issues.append('JSON 하나가 아니라 줄마다 JSON → jsonl로 읽음')
            return None
        raise EdaError('JSON 파싱 실패: %s' % e)
    if isinstance(obj, list):
        recs = obj
    elif isinstance(obj, dict):
        lists = [(k, v) for k, v in obj.items() if isinstance(v, list)]
        if lists:
            k, recs = max(lists, key=lambda kv: len(kv[1]))
            others = [str(x) for x in obj if x != k]
            issues.append("키 '%s'의 배열(%d개)을 표로 읽음%s" % (
                k, len(recs), (' · 다른 키: ' + ', '.join(others[:8])) if others else ''))
        else:
            recs = [obj]
            issues.append('배열이 없는 객체 → 한 행으로 읽음')
    else:
        raise EdaError('JSON 최상위가 배열/객체가 아님(%s)' % type(obj).__name__)
    return records_to_table(recs, issues)


def read_jsonl(path, enc, issues):
    cols, seen, bad, bad_lines, n = [], set(), 0, [], 0
    with open(path, 'r', encoding=enc) as f:
        for i, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                o = json.loads(line)
            except ValueError:
                bad += 1
                if len(bad_lines) < 5:
                    bad_lines.append(i)
                continue
            n += 1
            if isinstance(o, dict):
                for k in o:
                    if k not in seen:
                        seen.add(k)
                        cols.append(k)
            elif 'value' not in seen:
                seen.add('value')
                cols.append('value')
    if n == 0 and bad == 0:
        raise EdaError('빈 파일(내용 없음)')
    if n == 0:
        raise EdaError('JSON 줄을 하나도 읽지 못함(깨진 줄 %d개, 줄: %s)' % (bad, ', '.join(map(str, bad_lines))))
    if bad:
        issues.append('JSON으로 읽지 못한 줄 %d개(건너뜀), 줄: %s' % (bad, ', '.join(map(str, bad_lines))))
    names = fix_header([str(c) for c in cols], issues)

    def gen():
        with open(path, 'r', encoding=enc) as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if isinstance(o, dict):
                    yield [tostr(o.get(k)) for k in cols]
                else:
                    yield [tostr(o) if k == 'value' else None for k in cols]
    return names, gen()


def read_xlsx(path, issues):
    try:
        import openpyxl
    except ImportError:
        raise EdaError('openpyxl 없음 — CSV로 변환 필요(엑셀에서 "다른 이름으로 저장 → CSV"). '
                       '패키지 설치는 사용자 확인 후에만.')
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001 - 손상 파일 등
        raise EdaError('xlsx를 열지 못함: %s' % e)
    sheets = []
    for ws in wb.worksheets[:5]:
        sheets.append(ws)
    if len(wb.worksheets) > 5:
        issues.append('시트 %d개 중 앞 5개만 요약' % len(wb.worksheets))
    out = []
    for ws in sheets:
        it = ws.iter_rows(values_only=True)
        header = None
        for r in it:
            if r and any(x is not None and str(x).strip() for x in r):
                header = list(r)
                break
        if header is None:
            out.append((ws.title, None, None))
            continue
        while header and (header[-1] is None or not str(header[-1]).strip()):
            header.pop()
        sub = []
        names = fix_header([tostr(h) for h in header], sub)
        H = len(names)

        def gen(it=it, H=H):
            for r in it:
                if r is None or all(x is None for x in r):
                    continue
                r = list(r[:H])
                if len(r) < H:
                    r += [None] * (H - len(r))
                yield [tostr(x) for x in r]
        out.append((ws.title, names, gen(), sub))
    return wb, out


def read_parquet(path, issues):
    try:
        import pandas as pd
        df = pd.read_parquet(path)
    except ImportError:
        raise EdaError('parquet 읽기에는 pandas+pyarrow가 필요 — 없음. 설치는 사용자 확인 후에만, '
                       '또는 다른 곳에서 CSV로 변환해 다시 실행.')
    except Exception as e:  # noqa: BLE001
        raise EdaError('parquet를 열지 못함: %s' % e)
    names = fix_header([str(c) for c in df.columns], issues)
    return names, ([tostr(x) for x in t] for t in df.itertuples(index=False, name=None))


# ---------------------------------------------------------------- 프로파일

def profile(cols, rows, args, meta):
    """행을 한 번 훑어 표 요약 dict를 만든다(끝나면 열린 파일을 닫음)."""
    try:
        return _profile(cols, rows, args, meta)
    finally:
        if hasattr(rows, 'close'):
            rows.close()


def _profile(cols, rows, args, meta):
    t0 = time.time()
    H = len(cols)
    nc = min(H, args.max_cols)
    accs = [Col(c) for c in cols[:nc]]
    adds = [a.add for a in accs]
    # id같은 열(이름 기준) — 타입은 아직 모르므로 이름만으로 먼저 고름
    pre_roles = [role_of(c, None) for c in cols[:nc]]
    id_idx = [i for i in range(nc) if is_id_like(cols[i], pre_roles[i])]
    id_idx.sort(key=lambda i: (ROLE_ORDER.index(pre_roles[i]) if pre_roles[i] in ROLE_ORDER else 99, i))
    sem_idx = [i for i in range(nc) if pre_roles[i] in ('lot', 'wafer', 'x', 'y', 'die')]
    key_idx = []
    for i in id_idx[:MAX_ID_COLS] + sem_idx:
        if i not in key_idx:
            key_idx.append(i)
    group_i = None
    if args.group:
        group_i = find_col(cols, args.group)
    arrs = [array('q') for _ in key_idx]
    pairs = list(zip(key_idx, [a.append for a in arrs]))
    dupset = set()
    dup_on = True
    dups = 0
    n = 0
    samples = []
    nsample = args.sample
    gcount = Counter() if (group_i is not None and group_i >= nc) else None
    for row in rows:
        n += 1
        if dup_on:
            h = hash(tuple(row))
            if h in dupset:
                dups += 1
            else:
                dupset.add(h)
                if len(dupset) >= DUP_CAP:
                    dup_on = False
        for a, v in zip(adds, row):
            a(v)
        if n <= KEY_ROW_CAP:
            for i, ap in pairs:
                ap(hash(row[i]))
        if gcount is not None:
            gcount[row[group_i]] += 1
        if n <= nsample:
            samples.append(row[:])
    dupset = None
    scan_s = time.time() - t0
    res = dict(meta)
    res.update({'rows': n, 'cols': H, 'profiled_cols': nc, 'columns': cols,
                'dup_rows': dups, 'dup_partial': not dup_on, 'scan_sec': round(scan_s, 2)})
    if n == 0:
        res['issues'].append('헤더만 있음(데이터 0행)')
    summ = [a.summary(n, args.top) for a in accs]
    for s in summ:
        s['role'] = role_of(s['name'], s['type'])
    res['col_stats'] = summ
    res['sample_rows'] = [[short(v, 20) if v is not None else '' for v in r[:12]] for r in samples]
    # 그룹
    if args.group:
        res['group'] = group_summary(cols, group_i, accs, gcount, n, args.top)
    # 키
    res['keys'] = key_search(cols, summ, key_idx, arrs, min(n, KEY_ROW_CAP))
    # 반도체
    res['semi'] = semi_hints(summ, key_idx, arrs, min(n, KEY_ROW_CAP), args.top)
    res['sec'] = round(time.time() - t0, 2)
    return res


def find_col(cols, name):
    if name in cols:
        return cols.index(name)
    low = [str(c).strip().lower() for c in cols]
    k = name.strip().lower()
    if k in low:
        return low.index(k)
    raise EdaError("--group 열 '%s' 없음. 열: %s" % (name, ', '.join(map(str, cols[:40]))))


def group_summary(cols, gi, accs, gcount, n, top):
    if gcount is None:
        a = accs[gi]
        cnt = Counter(a.counts)
        if a.missing:
            cnt['(결측)'] = a.missing
        approx = a.uover
    else:
        cnt = Counter({('(결측)' if k is None else k): v for k, v in gcount.items()})
        approx = False
    return {'col': cols[gi], 'groups': ('>%d' % UNIQUE_CAP) if approx else len(cnt),
            'top': [[k, c, round(100.0 * c / n, 1) if n else 0] for k, c in cnt.most_common(top)],
            'approx': approx}


def key_search(cols, summ, key_idx, arrs, nrows):
    out = {'single': [], 'composite': [], 'repeats': [], 'tested': 0, 'partial': False}
    if nrows < 2:
        return out
    single = [s['name'] for s in summ if s['unique_all'] and s['type'] not in ('float', 'mixed', 'empty')]
    single.sort(key=lambda nm: (0 if is_id_like(nm, role_of(nm, None)) else 1))
    out['single'] = single[:5]
    single_set = set(single)
    pos = {i: k for k, i in enumerate(key_idx)}
    cand = []
    for i in key_idx[:MAX_ID_COLS]:
        s = summ[i]
        if s['name'] in single_set or s['unique'] == 1 or s['type'] in ('float', 'empty'):
            continue
        cand.append(i)
    t0 = time.time()
    found, tested, near = [], 0, []
    for size in (2, 3, 4):
        for combo in combinations(cand, size):
            if any(set(f) <= set(combo) for f in found):
                continue
            if tested >= KEY_COMBO_CAP or time.time() - t0 > KEY_TIME:
                out['partial'] = True
                break
            tested += 1
            d = len(set(zip(*[arrs[pos[i]] for i in combo])))
            if d == nrows:
                found.append(combo)
            else:
                near.append((nrows - d, combo))
        if out['partial']:
            break
    out['tested'] = tested
    out['sec'] = round(time.time() - t0, 2)
    out['composite'] = [[cols[i] for i in c] for c in found[:5]]
    near = [x for x in near if 0 < x[0] <= 0.05 * nrows]
    near.sort(key=lambda x: (x[0], len(x[1])))
    out['repeats'] = [[[cols[i] for i in c], dup] for dup, c in near[:3]]
    return out


def semi_hints(summ, key_idx, arrs, nrows, top):
    roles = {}
    for i, s in enumerate(summ):
        r = s['role']
        if r:
            roles.setdefault(r, []).append(i)
    core = [r for r in ('lot', 'wafer', 'x', 'y', 'die', 'bin') if r in roles]
    if len(core) < 2:
        return None
    out = {'mapping': {r: [summ[i]['name'] for i in roles[r]] for r in ROLE_ORDER if r in roles},
           'questions': []}
    pos = {i: k for k, i in enumerate(key_idx)}

    def arr(r):
        if r in roles and roles[r][0] in pos:
            return arrs[pos[roles[r][0]]]
        return None
    for r in ('bin', 'passfail'):
        if r in roles:
            s = summ[roles[r][0]]
            out[r + '_dist'] = {'col': s['name'], 'top': s.get('top', [])[:max(top, 8)],
                                'missing': s['missing']}
    lot, waf = arr('lot'), arr('wafer')
    if nrows and (waf is not None):
        keyz = list(zip(lot, waf)) if lot is not None else list(waf)
        c = Counter(keyz)
        v = sorted(c.values())
        med = v[len(v) // 2]
        out['per_wafer'] = {'wafers': len(v), 'min': v[0], 'median': med, 'max': v[-1],
                            'low_wafers': sum(1 for x in v if x < 0.5 * med),
                            'by': [summ[roles['lot'][0]]['name']] * (lot is not None) + [summ[roles['wafer'][0]]['name']]}
    x, y, die = arr('x'), arr('y'), arr('die')
    parts, names = [], []
    for r in ('lot', 'wafer'):
        a = arr(r)
        if a is not None:
            parts.append(a)
            names.append(summ[roles[r][0]]['name'])
    if parts and ((x is not None and y is not None) or die is not None):
        if x is not None and y is not None:
            parts += [x, y]
            names += [summ[roles['x'][0]]['name'], summ[roles['y'][0]]['name']]
        else:
            parts.append(die)
            names.append(summ[roles['die'][0]]['name'])
        c = Counter(zip(*parts))
        rep_pos = sum(1 for v in c.values() if v > 1)
        out['retest'] = {'key': names, 'dup_rows': nrows - len(c), 'positions': rep_pos}
    q = out['questions']
    if 'bin' in roles:
        q.append('bin 몇 번이 양품인가(관례 1=양품, 과제 정의 우선)')
    q.append('수율 분모: 전체 다이 / 테스트된 다이 / 엣지 제외 중 무엇')
    if out.get('retest', {}).get('dup_rows'):
        q.append('재검사 다이: 최초 결과 기준인가, 최종 결과 기준인가')
    if 'time' in roles:
        q.append('시각의 시간대(KST/UTC)와 집계 기간 경계(교대·일자)')
    if 'eqp' in roles:
        q.append('설비·챔버 비교 단위와 기간(PM 전후 등)')
    return out


# ---------------------------------------------------------------- 출력

def md_cell(s):
    return str(s).replace('|', '\\|').replace('\n', ' ').replace('\r', ' ')


def col_brief(s):
    t = s['type']
    if t == 'mixed':
        t = 'mixed'
    if 'num' in s:
        u = s['num']
        txt = 'min %s · p1 %s · p50 %s · p99 %s · max %s · mean %s' % (
            fmtn(u['min']), fmtn(u['p1']), fmtn(u['p50']), fmtn(u['p99']), fmtn(u['max']), fmtn(u['mean']))
        extra = []
        if u['neg']:
            extra.append('음수 %d' % u['neg'])
        if u['zero']:
            extra.append('0값 %d' % u['zero'])
        if extra:
            txt += ' · ' + ' · '.join(extra)
        if isinstance(s['unique'], int) and s['unique'] <= 20 and s.get('top'):
            txt += ' · 값: ' + ' '.join('%s(%s%%)' % (short(k, 12), p) for k, c, p in s['top'])
        return txt
    if 'date' in s:
        return '%s ~ %s' % (s['date']['min'], s['date']['max'])
    if s.get('top'):
        if s['unique_all']:
            return '전부 고유 · 예: ' + ', '.join(short(k, 15) for k, c, p in s['top'][:2])
        return ' · '.join('%s %s%%' % (short(k, 18), p) for k, c, p in s['top'])
    return ''


def miss_txt(s):
    return '0' if not s['missing'] else '%d (%s%%)' % (s['missing'], s['missing_pct'])


def render_md(res, args):
    L = []
    title = res['name'] + (' [%s]' % res['sheet'] if res.get('sheet') else '')
    L.append('## %s' % title)
    fmt = res['format']
    bits = [fmt]
    if res.get('sep'):
        bits.append('구분자 %r' % res['sep'])
    if res.get('encoding'):
        bits.append('인코딩 %s' % res['encoding'])
    L.append('- 형식: %s · 크기 %s · 행 %s · 열 %d · %.1f초' % (
        ', '.join(bits), human(res['size']), '{:,}'.format(res['rows']), res['cols'], res['sec']))
    if res['dup_rows']:
        L.append('- ⚠ 완전 중복 행: %s%s' % ('{:,}'.format(res['dup_rows']),
                                         ' (앞 %d행 기준)' % DUP_CAP if res['dup_partial'] else ''))
    else:
        L.append('- 완전 중복 행: 0')
    for it in res['issues']:
        L.append('- ⚠ ' + it)
    if res['profiled_cols'] < res['cols']:
        L.append('- 열 %d개 중 앞 %d개만 요약(--max-cols). 나머지: %s' % (
            res['cols'], res['profiled_cols'],
            ', '.join(map(str, res['columns'][res['profiled_cols']:res['profiled_cols'] + 15]))
            + (' …' if res['cols'] - res['profiled_cols'] > 15 else '')))
    if res['rows'] == 0:
        L.append('- 열: ' + ', '.join(map(str, res['columns'][:60])))
        return '\n'.join(L)
    stats = res['col_stats']
    if args.brief:
        L.append('')
        L.append('### 열')
        for s in stats:
            line = '- `%s` %s · 결측 %s · 고유 %s · %s' % (
                s['name'], s['type'], miss_txt(s), s['unique'], col_brief(s))
            if s['notes']:
                line += ' ⚠ ' + '; '.join(s['notes'])
            L.append(line)
    else:
        L.append('')
        L.append('### 열')
        L.append('| 열 | 타입 | 결측 | 고유 | 요약 |')
        L.append('|---|---|---|---|---|')
        for s in stats:
            L.append('| %s | %s | %s | %s | %s |' % (md_cell(s['name']), s['type'], miss_txt(s),
                                                    s['unique'], md_cell(col_brief(s))))
        notes = [(s['name'], s['notes']) for s in stats if s['notes']]
        if notes:
            L.append('')
            L.append('### 주의')
            for nm, ns in notes:
                for x in ns:
                    L.append('- `%s`: %s' % (nm, x))
    # 키
    k = res['keys']
    L.append('')
    L.append('### 키')
    L.append('- 단일 키 후보: %s' % (', '.join('`%s`' % x for x in k['single']) or '없음'))
    if k['tested']:
        L.append('- 복합 키 후보: %s (id같은 열 조합 %d개 검사%s)' % (
            ' / '.join('(' + ', '.join(c) + ')' for c in k['composite']) or '없음',
            k['tested'], ', 시간·개수 제한으로 일부만' if k['partial'] else ''))
    rt_key = ((res.get('semi') or {}).get('retest') or {}).get('key')
    for c, dup in k['repeats']:
        if c == rt_key or (rt_key and sorted(c) == sorted(rt_key)):
            continue
        L.append('- ⚠ (%s) 반복 %s행 → 같은 키 반복: 재검사·이력·중복 입력 가능성' % (
            ', '.join(c), '{:,}'.format(dup)))
    # 그룹
    g = res.get('group')
    if g:
        L.append('')
        L.append('### 그룹: `%s` (그룹 %s개%s)' % (g['col'], g['groups'], ', 상위는 근사' if g['approx'] else ''))
        for key, c, p in g['top']:
            L.append('- %s: %s행 (%s%%)' % (md_cell(short(key, 40)), '{:,}'.format(c), p))
    # 반도체
    sm = res.get('semi')
    if sm:
        L.append('')
        L.append('### 반도체 힌트 (열 이름으로 추정 — 과제 정의가 우선)')
        L.append('- 열 매핑 제안: ' + ', '.join('%s=%s' % (r, '/'.join('`%s`' % x for x in v))
                                           for r, v in sm['mapping'].items()))
        for r, lab in (('bin_dist', 'bin 분포'), ('passfail_dist', 'pass/fail 분포')):
            if r in sm:
                d = sm[r]
                L.append('- %s(`%s`): %s%s' % (lab, d['col'], ' · '.join(
                    '%s %s%%' % (short(k2, 12), p) for k2, c, p in d['top']),
                    (' · 결측 %d' % d['missing']) if d['missing'] else ''))
        pw = sm.get('per_wafer')
        if pw:
            L.append('- 웨이퍼별 행 수(%s 기준, 재검사 행 포함): 웨이퍼 %d개 · min %d / 중앙 %d / max %d%s' % (
                ', '.join(pw['by']), pw['wafers'], pw['min'], pw['median'], pw['max'],
                (' · 중앙값의 절반 미만 웨이퍼 %d개' % pw['low_wafers']) if pw['low_wafers'] else ''))
            vv = [x for x in pw['by'] if any(s['name'] == x and (s.get('variants') or s.get('whitespace'))
                                             for s in res['col_stats'])]
            if vv:
                L.append('  - ⚠ %s에 대소문자·공백 변형이 있어 그룹이 쪼개졌을 수 있음 → 정규화 후 다시 셀 것' % ', '.join(vv))
        rt = sm.get('retest')
        if rt:
            if rt['dup_rows']:
                L.append('- ⚠ (%s) 반복 %s행(%s개 위치가 2회 이상) → 재검사로 보임: 최초/최종 기준 확인 필요' % (
                    ', '.join(rt['key']), '{:,}'.format(rt['dup_rows']), '{:,}'.format(rt['positions'])))
            else:
                L.append('- (%s) 반복 없음 → 위치당 1행' % ', '.join(rt['key']))
        if sm['questions']:
            L.append('- 확인할 질문: ' + ' / '.join(sm['questions']))
    if res['sample_rows']:
        L.append('')
        L.append('### 앞 %d행 (값 20자·열 12개까지)' % len(res['sample_rows']))
        hdr = [md_cell(short(c, 20)) for c in res['columns'][:12]]
        L.append('| ' + ' | '.join(hdr) + ' |')
        L.append('|' + '---|' * len(hdr))
        for r in res['sample_rows']:
            L.append('| ' + ' | '.join(md_cell(v) for v in r) + ' |')
    return '\n'.join(L)


# ---------------------------------------------------------------- 파일 단위

def analyze_file(path, args):
    """파일 하나 → 결과 dict 목록(xlsx는 시트마다 하나)."""
    ext = os.path.splitext(path)[1].lower()
    size = os.path.getsize(path)
    base = {'name': path, 'size': size, 'issues': []}
    if size == 0:
        raise EdaError('빈 파일(0바이트)')
    if ext in ('.xlsx', '.xlsm'):
        wb, sheets = read_xlsx(path, base['issues'])
        out = []
        try:
            for item in sheets:
                meta = dict(base, format='xlsx', sheet=item[0], issues=list(base['issues']))
                if item[1] is None:
                    meta['issues'].append('빈 시트')
                    meta.update({'rows': 0, 'cols': 0, 'profiled_cols': 0, 'columns': [], 'dup_rows': 0,
                                 'dup_partial': False, 'sec': 0.0, 'col_stats': [], 'sample_rows': [],
                                 'keys': {'single': [], 'composite': [], 'repeats': [], 'tested': 0,
                                          'partial': False}, 'semi': None})
                    out.append(meta)
                    continue
                meta['issues'].extend(item[3])
                if args.group:
                    try:
                        find_col(item[1], args.group)
                    except EdaError as e:
                        meta['issues'].append(str(e))
                        a2 = argparse.Namespace(**vars(args))
                        a2.group = None
                        out.append(profile(item[1], item[2], a2, meta))
                        continue
                out.append(profile(item[1], item[2], args, meta))
        finally:
            try:
                wb.close()
            except Exception:  # noqa: BLE001
                pass
        return out
    if ext == '.xls':
        raise EdaError('.xls(옛 엑셀)은 읽지 못함 — CSV나 xlsx로 변환 필요')
    if ext in ('.parquet', '.pq'):
        meta = dict(base, format='parquet')
        cols, rows = read_parquet(path, meta['issues'])
        return [profile(cols, rows, args, meta)]
    with open(path, 'rb') as f:
        head = f.read(4096)
    if b'\x00' in head and not head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        raise EdaError('텍스트 데이터 파일로 보이지 않음(바이너리). 형식을 확인할 것')
    if args.encoding == 'auto':
        if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            enc = 'utf-16'
        else:
            enc = detect_encoding(path)
    else:
        enc = args.encoding
        try:
            codecs.lookup(enc)
        except LookupError:
            raise EdaError("알 수 없는 인코딩 '%s'" % enc)
    elabel = enc_label(path, enc)
    try:
        if ext in ('.json', '.jsonl', '.ndjson'):
            meta = dict(base, encoding=elabel)
            got = None
            if ext == '.json':
                got = read_json(path, enc, meta['issues'])
                meta['format'] = 'json'
            if got is None:
                meta['format'] = 'jsonl'
                got = read_jsonl(path, enc, meta['issues'])
            return [profile(got[0], got[1], args, meta)]
        with open(path, 'r', encoding=enc) as f:
            first = f.read(2048).lstrip()
        if ext in ('.txt', '.dat', '') and first[:1] in ('{', '['):
            meta = dict(base, encoding=elabel)
            try:
                got = read_json(path, enc, meta['issues'])
                meta['format'] = 'json'
            except EdaError:
                got = None
            if got is None:
                meta['format'] = 'jsonl'
                got = read_jsonl(path, enc, meta['issues'])
            return [profile(got[0], got[1], args, meta)]
        if not first.strip():
            raise EdaError('빈 파일(공백뿐)')
        sep = args.sep if args.sep else sniff_sep(path, enc, ext)
        if sep in ('\\t', 'tab', 'TAB'):
            sep = '\t'
        meta = dict(base, format='tsv' if sep == '\t' else 'csv', sep=sep, encoding=elabel)
        stats = {}
        cols, rows = read_csv(path, enc, sep, meta['issues'], stats)
        res = profile(cols, rows, args, meta)
        if len(cols) == 1 and res['rows'] > 0:
            res['issues'].append('열이 1개 → 구분자를 못 찾았을 수 있음. --sep 로 지정해 볼 것')
        return [res]
    except UnicodeDecodeError as e:
        raise EdaError('인코딩 %s로 읽다가 실패: %s. --encoding 으로 지정해 볼 것' % (enc, e))


def list_dir(path):
    found = []
    for root, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith('.'))
        depth = os.path.relpath(root, path).count(os.sep)
        if depth >= 3:
            dirs[:] = []
        for fn in sorted(files):
            if os.path.splitext(fn)[1].lower() in DATA_EXT and not fn.startswith('.'):
                fp = os.path.join(root, fn)
                try:
                    found.append((fp, os.path.getsize(fp)))
                except OSError:
                    pass
    return found


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(errors='replace')
        except (AttributeError, ValueError):
            pass
    csv.field_size_limit(1 << 20)
    ap = argparse.ArgumentParser(
        prog='eda.py', description='데이터 파일 빠른 정찰(요약만 출력, 파일을 쓰지 않음)')
    ap.add_argument('paths', nargs='+', metavar='PATH', help='파일 또는 폴더')
    ap.add_argument('--top', type=int, default=5, help='상위 값 개수(기본 5)')
    ap.add_argument('--max-cols', type=int, default=60, help='요약할 최대 열 수(기본 60)')
    ap.add_argument('--sample', type=int, default=3, help='앞에서 보여 줄 행 수(기본 3, 0=안 보임)')
    ap.add_argument('--sep', default=None, help="구분자 지정(예: ',' ';' '\\t' '|'). 기본: 자동")
    ap.add_argument('--encoding', default='auto', help='인코딩(기본 auto: utf-8-sig→cp949→euc-kr→latin-1)')
    ap.add_argument('--brief', action='store_true', help='열당 한 줄')
    ap.add_argument('--group', metavar='COL', help='이 열 기준 행 수 상위 그룹')
    ap.add_argument('--json', action='store_true', help='기계용 JSON 출력')
    args = ap.parse_args(argv)
    if args.top < 1 or args.max_cols < 1 or args.sample < 0:
        ap.error('--top, --max-cols는 1 이상, --sample은 0 이상이어야 함')

    results, errors, blocks = [], [], []
    for p in args.paths:
        if os.path.isdir(p):
            files = list_dir(p)
            lst = ['## 폴더 %s — 데이터 파일 %d개' % (p, len(files))]
            if not files:
                lst.append('- 데이터 파일(csv/tsv/txt/json/jsonl/xlsx/parquet) 없음')
            for fp, sz in files[:30]:
                lst.append('- %s (%s)' % (os.path.relpath(fp, p), human(sz)))
            if len(files) > 30:
                lst.append('- … 목록 %d개 더' % (len(files) - 30))
            if len(files) > MAX_FILES:
                lst.append('- 요약은 앞 %d개만, %d개 생략 → 필요한 파일을 직접 지정' % (MAX_FILES, len(files) - MAX_FILES))
            blocks.append('\n'.join(lst))
            results.append({'folder': p, 'files': [[fp, sz] for fp, sz in files],
                            'summarized': min(len(files), MAX_FILES)})
            targets = [fp for fp, _ in files[:MAX_FILES]]
        elif os.path.isfile(p):
            targets = [p]
        else:
            errors.append({'path': p, 'error': '파일이나 폴더가 없음'})
            blocks.append('## %s\n- ❌ 파일이나 폴더가 없음. 경로 확인(`ls`)' % p)
            continue
        for fp in targets:
            try:
                for r in analyze_file(fp, args):
                    results.append(r)
                    blocks.append(render_md(r, args))
            except EdaError as e:
                errors.append({'path': fp, 'error': str(e)})
                blocks.append('## %s\n- ❌ %s' % (fp, e))
            except (OSError, MemoryError) as e:
                errors.append({'path': fp, 'error': '읽기 실패: %s' % e})
                blocks.append('## %s\n- ❌ 읽기 실패: %s' % (fp, e))
    try:
        if args.json:
            print(json.dumps({'results': results, 'errors': errors}, ensure_ascii=False, default=str))
        else:
            print('\n\n'.join(blocks))
        sys.stdout.flush()
    except BrokenPipeError:
        try:
            sys.stdout = None
        except Exception:  # noqa: BLE001
            pass
        return 1 if errors else 0
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
