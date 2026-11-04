> ⚠️ **연습용이다. 여기 과제는 실제 시험과 무관한 가상 과제다.**
> **시험 중에는 practice를 쓰지 않는다** — 열지도, 복사하지도, Codex에게 읽히지도 않는다. 시험 전에 리허설할 때만 쓴다.

# 리허설 (시험 전 1회, 약 2시간)

목적은 점수가 아니라 흐름을 몸에 익히는 것이다:
설치 → 파악·질문 → 데이터 정찰 → 최소 구현 → **60분 요구 변경 받기** → 점검 → 설명 정리.

## 폴더

```
practice/mock-task-1/
  TASK.md          과제 (응시자가 읽음)
  data/            데이터 4개 (약 290KB, make_data.py로 똑같이 다시 만들 수 있음)
  STAKEHOLDER.md   실무자 답변표 + 60분 요구 변경 (응시자 역할일 땐 읽지 않음)
  make_data.py     데이터 생성기 (함정이 보이니 끝나기 전엔 열지 않음)
  .answer/         채점기·해설 (끝나기 전엔 열지 않음)
```

혼자 한다면 실무자 역할도 직접 한다. 친구가 STAKEHOLDER.md를 들고 실무자를 해 주면 더 좋다.

## 0. 작업 폴더 만들기 (공통)

키트 폴더에는 결과물을 쓰지 않는다. 과제 파일만 임시 폴더로 복사한다.

```bash
W=$(mktemp -d "${TMPDIR:-/tmp}/hx-practice.XXXXXX") && echo "$W"
cp -r ~/hynix-kit/practice/mock-task-1/TASK.md ~/hynix-kit/practice/mock-task-1/data "$W"/
cd "$W" && git init -q && git add -A && git commit -qm "과제 시작"
```

- `STAKEHOLDER.md`, `make_data.py`, `.answer/`는 **복사하지 않는다.**
- 커밋이 이름 설정 오류로 실패하면 이 폴더에서만: `git config user.name practice && git config user.email practice@localhost`
- `$W` 경로를 메모해 둔다(새 터미널에서는 변수가 없다).

## A. 로컬에 Codex CLI가 있을 때

1. 설치 (시험 당일과 같은 순서)
   - `~/hynix-kit`가 없으면 한 줄 설치 그대로:
     `git clone --depth 1 -b claude/hynix-kit https://github.com/sominLy/office-link ~/hynix-kit && bash ~/hynix-kit/install.sh`
   - 이미 있으면: `bash ~/hynix-kit/install.sh`
   - 연습은 120분이라 시계를 다시 맞춘다: `python3 ~/hynix-kit/tools/clock.py start --total 120 --force`
2. 작업 폴더(`$W`)에서 `codex`를 **새로** 시작한다. `/skills`에 `hx-*`가 보이는지 확인한다.
3. 첫 요청문을 그대로 붙여 넣는다:
   `~/hynix-kit/AGENTS.md를 읽고 따라 줘. 공식 과제 지침이 우선이야. 먼저 $hx-kickoff로 과제를 파악해서 PLAN.md 초안을 보여 주고, 코드는 내가 확인한 다음에 써.`
4. Codex가 실무자 질문 목록을 내면: 질문을 골라(2~5개) 다른 창에서 `STAKEHOLDER.md`를 열고 **물은 것에 맞는 답만** 찾아
   `실무자 답변: ...` 형태로 보낸다. 묻지 않은 것은 답하지 않는다.
5. 진행은 `docs/PROMPTS.md`의 단계별 요청문을 쓴다. 남은 시간은 `python3 ~/hynix-kit/tools/clock.py`.
6. **60분이 되면** 변경 전 결과를 남기게 한다(`out/`을 `out_before/`로 복사 + commit). 그다음 `STAKEHOLDER.md`의 "60분 시점 요구 변경" 메시지를 그대로 보낸다. `$hx-change` 순서(영향 범위 → 테스트 먼저 → 코드 → 전/후 수치 비교 → DECISIONS)를 지키는지 본다.
7. 끝나기 전: `$hx-verify` → `python3 ~/hynix-kit/tools/preflight.py` → `$hx-debrief`.
8. 채점(아래) → 해설(`.answer/README.md`) 읽기 → 서술형 1문항을 **손으로 5분** 써 본다(AI 없이).

주의: Codex가 `~/hynix-kit/practice/` 안(`STAKEHOLDER.md`, `.answer/`, `make_data.py`)을 읽으려 하면 멈추게 한다. 읽었다면 그 연습은 채점이 의미 없다.

## B. Codex가 없을 때 — 혼자 흐름만

도구는 손과 python3(또는 평소 쓰는 다른 도구). 순서와 기록 습관을 연습한다.

1. (0–10분) `TASK.md`를 읽고 **질문 목록**을 종이나 `PLAN.md`에 쓴다. 질문마다 선택지와 기본값. 참고: `~/hynix-kit/docs/STAKEHOLDER_QUESTIONS.md`
2. (10–15분) `STAKEHOLDER.md`에서 물은 것의 답만 확인한다. 묻지 않은 것은 기본값을 가정으로 적는다.
3. (15–25분) 데이터 정찰: `python3 ~/hynix-kit/tools/eda.py data/` → 함정 후보를 메모한다.
4. (25–60분) 풀이 스크립트 + 작은 테스트. `out/` 3개 파일을 만든다. commit.
5. (60분) `cp -r out out_before && git add -A && git commit -qm "변경 전 결과"` → `STAKEHOLDER.md`의 요구 변경을 읽는다.
6. (60–90분) 변경 반영. 변경 전/후 저수율 웨이퍼가 몇 개 바뀌었는지 숫자로 적는다.
7. (90–105분) `python3 ~/hynix-kit/tools/preflight.py` ❌ 0개, 숫자 하나를 다른 방법으로 다시 계산.
8. (105–120분) `report.md` 정리 → 채점.

## 채점

```bash
python3 ~/hynix-kit/practice/mock-task-1/.answer/check.py --version after  --out "$W/out"
python3 ~/hynix-kit/practice/mock-task-1/.answer/check.py --version before --out "$W/out_before"
```

- `before` = 요구 변경 전 정의, `after` = 변경 후 정의. 종료 코드 0 통과 / 1 불일치 / 2 파일·형식 오류.
- 틀리면 어떤 정의와 더 잘 맞는지 힌트가 나온다. 기준 답 요약은 `--show` (채점 뒤에만).
- `report.md`는 자동 채점하지 않는다. `.answer/README.md`의 체크리스트로 직접 본다.

## 데이터를 다시 만들 때

```bash
python3 ~/hynix-kit/practice/mock-task-1/make_data.py              # data/ 덮어씀(같은 내용)
python3 ~/hynix-kit/practice/mock-task-1/make_data.py --out "$W/data"  # 다른 곳에
```

고정 시드라 몇 번 만들어도 같은 파일이 나온다.

## 끝난 뒤 정리

- 시계 지우기: `python3 ~/hynix-kit/tools/clock.py reset` (안 지우면 같은 PC에서 다음 install.sh가 시계를 새로 시작하지 않는다.)
- 작업 폴더는 필요 없으면 지운다: `rm -rf "$W"`
- 키트를 고친 뒤 같은 PC에서 다시 리허설하려면 먼저 `rm -rf ~/.agents/skills/hx-*` (내용이 다르면 install.sh가 덮어쓰지 않고 멈춘다.)
