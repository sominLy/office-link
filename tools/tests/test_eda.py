"""tools/eda.py 테스트. 실행: cd ~/hynix-kit && python3 -m unittest discover -s tools/tests"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import eda  # noqa: E402


def run_eda(*argv):
    """eda.main 실행 → (종료 코드, 표준 출력)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = eda.main(list(argv))
    return code, buf.getvalue()


def run_json(*argv):
    code, out = run_eda(*(list(argv) + ['--json']))
    return code, json.loads(out)


class EdaTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='eda_test_')

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, name, data, encoding='utf-8'):
        p = os.path.join(self.dir, name)
        mode = 'wb' if isinstance(data, bytes) else 'w'
        kw = {} if isinstance(data, bytes) else {'encoding': encoding, 'newline': ''}
        with open(p, mode, **kw) as f:
            f.write(data)
        return p

    def col(self, res, name):
        for s in res['col_stats']:
            if s['name'] == name:
                return s
        self.fail('열 없음: %s' % name)

    def test_cp949_csv(self):
        p = self.write('k.csv', '이름,도시,값\n홍길동,서울,10\n김철수,부산,20\n이영희,서울,30\n', 'cp949')
        code, d = run_json(p)
        self.assertEqual(code, 0)
        r = d['results'][0]
        self.assertEqual(r['encoding'], 'cp949')
        self.assertEqual(r['rows'], 3)
        self.assertEqual(r['columns'], ['이름', '도시', '값'])
        self.assertEqual(self.col(r, '값')['type'], 'int')
        self.assertEqual(self.col(r, '도시')['top'][0][:2], ['서울', 2])

    def test_semicolon_sep(self):
        p = self.write('s.csv', 'a;b;c\n1;2,5;x\n3;4,5;y\n5;6,1;z\n')
        code, d = run_json(p)
        r = d['results'][0]
        self.assertEqual(code, 0)
        self.assertEqual(r['sep'], ';')
        self.assertEqual(r['cols'], 3)
        self.assertEqual(r['rows'], 3)

    def test_jsonl_with_bad_line(self):
        lines = [json.dumps({'id': i, 'lot': 'L%d' % (i % 2), 'ok': i % 2 == 0}) for i in range(20)]
        lines.insert(5, '{broken')
        p = self.write('x.jsonl', '\n'.join(lines) + '\n')
        code, d = run_json(p)
        r = d['results'][0]
        self.assertEqual(code, 0)
        self.assertEqual(r['format'], 'jsonl')
        self.assertEqual(r['rows'], 20)
        self.assertEqual(self.col(r, 'ok')['type'], 'bool')
        self.assertTrue(any('JSON으로 읽지 못한 줄 1개' in x for x in r['issues']))
        self.assertIn('id', r['keys']['single'])

    def test_json_object_with_array(self):
        p = self.write('o.json', json.dumps({'meta': 1, 'items': [{'k': 1}, {'k': 2}]}))
        code, d = run_json(p)
        self.assertEqual(code, 0)
        self.assertEqual(d['results'][0]['rows'], 2)

    def test_empty_file(self):
        p = self.write('e.csv', '')
        code, out = run_eda(p)
        self.assertEqual(code, 1)
        self.assertIn('빈 파일', out)

    def test_header_only(self):
        p = self.write('h.csv', 'a,b,c\n')
        code, out = run_eda(p)
        self.assertEqual(code, 0)
        self.assertIn('헤더만 있음', out)

    def test_missing_path(self):
        code, out = run_eda(os.path.join(self.dir, 'nope.csv'))
        self.assertEqual(code, 1)
        self.assertIn('없음', out)

    def test_ragged_rows(self):
        p = self.write('r.csv', 'a,b,c\n1,2,3\n4,5\n6,7,8,9\n10,11,12\n')
        code, d = run_json(p)
        r = d['results'][0]
        self.assertEqual(code, 0)
        self.assertEqual(r['rows'], 4)
        msg = [x for x in r['issues'] if '열 수가 헤더' in x]
        self.assertTrue(msg, r['issues'])
        self.assertIn('2개', msg[0])
        self.assertIn('줄: 3, 4', msg[0])
        self.assertEqual(self.col(r, 'c')['missing'], 1)

    def test_broken_quote(self):
        p = self.write('q.csv', 'a,b,c\n1,"hello,3\n4,5,6\n7,8,9\n')
        code, d = run_json(p)
        self.assertEqual(code, 0)
        self.assertTrue(any('따옴표' in x for x in d['results'][0]['issues']))

    def test_retest_duplicate(self):
        rows = ['lot_id,wafer,x,y,bin,test_time']
        for x in range(5):
            for y in range(5):
                rows.append('L1,1,%d,%d,1,2026-01-01 10:00:00' % (x, y))
        rows.append('L1,1,0,0,2,2026-01-01 11:00:00')
        rows.append('L1,1,1,1,1,2026-01-01 11:00:00')
        p = self.write('eds.csv', '\n'.join(rows) + '\n')
        code, d = run_json(p)
        r = d['results'][0]
        self.assertEqual(code, 0)
        self.assertEqual(r['semi']['retest']['dup_rows'], 2)
        self.assertEqual(r['semi']['retest']['positions'], 2)
        code, out = run_eda(p)
        self.assertIn('재검사', out)
        self.assertIn('최초/최종', out)

    def test_sentinel(self):
        vals = ['%.2f' % (20 + (i % 10) * 0.1) for i in range(200)] + ['-999', '-999', '9999']
        p = self.write('t.csv', 'temp\n' + '\n'.join(vals) + '\n')
        code, d = run_json(p)
        c = self.col(d['results'][0], 'temp')
        found = {v for v, n in c['sentinels']}
        self.assertEqual(found, {-999, 9999})
        self.assertEqual(c['num']['neg'], 2)

    def test_no_false_sentinel_on_id(self):
        p = self.write('id.csv', 'row_id\n' + '\n'.join(str(i) for i in range(2000)) + '\n')
        code, d = run_json(p)
        self.assertNotIn('sentinels', self.col(d['results'][0], 'row_id'))

    def test_timezone_mix(self):
        p = self.write('tz.csv', 'ts,v\n2024-01-01 09:00:00,1\n2024-01-01T00:00:00Z,2\n'
                                 '2024-01-01T09:00:00+09:00,3\n2024/01/02 10:00:00,4\n')
        code, d = run_json(p)
        c = self.col(d['results'][0], 'ts')
        self.assertEqual(c['type'], 'datetime')
        self.assertEqual(set(c['date']['tz']), {'없음', 'Z/UTC', '+09:00'})
        self.assertTrue(any('시간대 표기 섞임' in n for n in c['notes']))
        self.assertTrue(any('날짜 형식 섞임' in n for n in c['notes']))

    def test_missing_tokens_and_variants(self):
        p = self.write('m.csv', 'lot,v\nLOT1,1\nlot1,NA\n LOT1 ,N/A\nLOT2,\nLOT2,null\n')
        code, d = run_json(p)
        r = d['results'][0]
        self.assertEqual(self.col(r, 'v')['missing'], 4)
        lot = self.col(r, 'lot')
        self.assertEqual(lot['whitespace'], 1)
        self.assertTrue(lot.get('variants'))

    def test_group_and_brief(self):
        p = self.write('g.csv', 'eqp,v\nA,1\nA,2\nB,3\n')
        code, out = run_eda(p, '--group', 'eqp', '--brief')
        self.assertEqual(code, 0)
        self.assertIn('그룹: `eqp`', out)
        self.assertIn('- A: 2행', out)
        code, out = run_eda(p, '--group', 'zzz')
        self.assertEqual(code, 1)

    def test_folder(self):
        self.write('a.csv', 'x\n1\n')
        self.write('b.jsonl', '{"x": 1}\n')
        self.write('readme.md', '# not data\n')
        code, out = run_eda(self.dir)
        self.assertEqual(code, 0)
        self.assertIn('데이터 파일 2개', out)

    def test_composite_key(self):
        rows = ['lot,wafer,val'] + ['L%d,%d,%d' % (l, w, l * w) for l in range(3) for w in range(4)]
        p = self.write('k.csv', '\n'.join(rows) + '\n')
        code, d = run_json(p)
        self.assertIn(['lot', 'wafer'], d['results'][0]['keys']['composite'])

    def test_mixed_type(self):
        p = self.write('mx.csv', 'v\n' + '\n'.join(['1.5'] * 50 + ['err', '?']) + '\n')
        code, d = run_json(p)
        c = self.col(d['results'][0], 'v')
        self.assertEqual(c['type'], 'mixed')
        self.assertIn('err', c['mixed_examples'])


if __name__ == '__main__':
    unittest.main()
