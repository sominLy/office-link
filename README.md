# hynix-kit

SK하이닉스 AI 해커톤 2026 2차 예선(Cofa-Probe + Codex)을 위한 **응시자 개인 준비 키트**.
**SK하이닉스·크래프톤·OpenAI의 공식 자료가 아니다.** 공식 과제 지침이 항상 우선한다.

## 설치 (한 줄)

```bash
git clone --depth 1 -b claude/hynix-kit https://github.com/sominLy/office-link ~/hynix-kit && bash ~/hynix-kit/install.sh
```

> 🧹 **10/31 후기: 작업 폴더가 홈(`~`)이고 홈이 곧 제출 폴더였다.** `pwd`가 홈이면 키트가 제출물에 섞인다. 설치 직후 git에서 빼 두고(`printf 'hynix-kit/\n.agents/\n.hynix-clock.json\n' >> ~/.git/info/exclude`), **"제출물 확정" 전에 터미널에서 지운다: `rm -rf ~/hynix-kit ~/.agents/skills/hx-* ~/.hynix-clock.json`** (지우기 전에 Codex에게 키트 파일을 참조하는 코드가 없는지 확인).

> ⚠️ **Codex 입력창이 아니라 일반 터미널**에, 저장소 이름이 아니라 **전체 https 주소 그대로** 붙여 넣는다. (10/31 시험에서 Codex에게 "깃허브 이름"만 주고 가져오라고 했다가 못 읽은 사례가 있었다. Codex 샌드박스는 네트워크가 막혀 있을 수 있다.)

그다음 `codex`를 **새로** 시작하고(스킬은 시작할 때만 읽힘) 첫 요청문을 그대로 붙여 넣는다.

```text
~/hynix-kit/AGENTS.md를 읽고 따라 줘. 공식 과제 지침이 우선이야. 먼저 $hx-kickoff로 과제를 파악해서 PLAN.md 초안을 보여 주고, 코드는 내가 확인한 다음에 써.
```

- 스킬이 `/skills`에 안 보이면: `~/hynix-kit/.agents/skills/<이름>/SKILL.md를 직접 읽고 따라 줘.`
- 설치 옵션: `--repo`(과제 폴더 `./.agents/skills/`에 설치) · `--notes`(PLAN.md·DECISIONS.md 템플릿을 현재 폴더에, 없을 때만) · `--no-clock` · `--dry-run` · `-h`
- 설치는 `~/.agents/skills/`에 스킬만 복사한다. 과제 폴더는 건드리지 않는다. 다시 실행해도 안전하다. 같은 이름의 다른 스킬이 있으면 덮어쓰지 않고 멈춘다(종료 코드 3).

## 규정 준수 요약

자세한 근거와 "확인 못 한 것"은 [docs/RULES.md](docs/RULES.md). 상세 가이드 원문 기준이 아니다.

- 공개 저장소 `git clone`(읽기)만 쓴다. `git push`·업로드·외부 전송 없음.
- 지침·스킬·템플릿·점검 도구만 담았다. 과제 답이나 결과물을 대신하는 코드는 없다.
- 네트워크 사용·패키지 설치·Codex 설정 변경 없음. Python 표준 라이브러리 + bash.
- 과제 폴더에 AGENTS.md를 넣지 않는다(공식 지침과 충돌 방지).
- 서술형(AI·복사-붙여넣기 금지) 단계에서는 이 키트도 AI도 쓰지 않는다.
- **이 저장소는 2차 예선 결과 통지 전까지 공개 상태를 유지한다.** 삭제·비공개 전환 금지.

## 파일 지도

| 경로 | 내용 |
|---|---|
| `AGENTS.md` | Codex 작업 지침 (첫 요청문에서 읽게 함) |
| `install.sh` | 스킬 설치 + 시험 시계 시작 |
| `.agents/skills/hx-*/` | 스킬: kickoff · data · decide · build · change · verify · debrief |
| `tools/eda.py` | 데이터 파일 요약 (전체 출력 없음) |
| `tools/preflight.py` | 제출 전 점검 (PLAN 제출물·완료 기준·테스트·문법·git) |
| `tools/clock.py` | 180분 시험 시계 (보조, 플랫폼 타이머가 기준) |
| `templates/` | `PLAN.md`, `DECISIONS.md` 양식 |
| `docs/` | 당일 운영·요청문·질문·서술형·규정 문서 |
| `practice/` | 시험 전 리허설용 가상 과제 (시험 중에는 안 씀) |

## 당일 흐름

1. 시작: `pwd; ls -a` → 한 줄 설치 → `codex` 새로 시작 → `/status` → 첫 요청문
2. 0–15분 파악·질문: `$hx-kickoff` → PLAN.md 확인, 실무자 질문(선택지+기본값)
3. 데이터가 있으면 `$hx-data` (`python3 ~/hynix-kit/tools/eda.py <파일>`)
   - 노선·배치·일정처럼 정답이 하나가 아닌 과제면 `$hx-decide` (목표·제약·조절값 → 현행 대비 대안 비교)
4. 15–125분 구현: `$hx-build` (짧은 끝-끝 경로 → 테스트 → 확장, 로컬 커밋)
5. 요구 변경·실무자 답: `$hx-change` → DECISIONS.md 기록
6. 125–150분 점검: `$hx-verify` (`python3 ~/hynix-kit/tools/preflight.py` ❌ 0개)
7. 150–165분 설명 정리: `$hx-debrief` (제출 전에만) / 165–180분 제출 확인
8. 서술형 30분: AI 없이 자기 말로. 남은 시간 40분 이하면 새 기능 중단.

## 문서

- [docs/RUNBOOK.md](docs/RUNBOOK.md) — 오늘 밤 체크리스트, 첫 5분 명령, 막혔을 때
- [docs/PROMPTS.md](docs/PROMPTS.md) — 단계별 복붙 요청문
- [docs/STAKEHOLDER_QUESTIONS.md](docs/STAKEHOLDER_QUESTIONS.md) — 실무자 질문 은행
- [docs/ESSAY_PREP.md](docs/ESSAY_PREP.md) — 서술형 6문항 대비
- [docs/RULES.md](docs/RULES.md) — 공개 자료·규정 정리, 이 키트가 지키는 것
- [practice/README.md](practice/README.md) — 리허설 방법

키트 자체 점검(시험 전, 로컬): `cd ~/hynix-kit && python3 -m unittest discover -s tools/tests`

## 라이선스

MIT — [LICENSE](LICENSE)
