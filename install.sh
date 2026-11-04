#!/usr/bin/env bash
# hynix-kit 설치: 스킬 복사 (+선택: 노트 템플릿, 시험 시계 시작).
# 네트워크·패키지 설치·설정 변경 없음. 여러 번 실행해도 안전(멱등).
if [ -z "${BASH_VERSION:-}" ]; then exec bash "$0" "$@"; fi
set -euo pipefail

KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SRC_SKILLS="$KIT_DIR/.agents/skills"
FIRST_PROMPT='~/hynix-kit/AGENTS.md를 읽고 따라 줘. 공식 과제 지침이 우선이야. 먼저 $hx-kickoff로 과제를 파악해서 PLAN.md 초안을 보여 주고, 코드는 내가 확인한 다음에 써.'

usage() {
  cat <<'EOF'
사용법: bash ~/hynix-kit/install.sh [--repo] [--notes] [--no-clock] [--dry-run] [-h]

  (옵션 없음)  키트 스킬을 ~/.agents/skills/ 로 복사. 과제 폴더는 건드리지 않음.
  --repo       스킬을 현재 폴더의 ./.agents/skills/ 로 복사 (기본 위치에서 스킬이 안 보일 때).
  --notes      templates/PLAN.md, templates/DECISIONS.md 를 현재 폴더에 복사 (없을 때만).
  --no-clock   시험 시계(tools/clock.py start)를 시작하지 않음.
  --dry-run    아무것도 바꾸지 않고 할 일만 출력.
  -h, --help   이 도움말.

종료 코드: 0 성공 / 1 키트 문제 / 2 잘못된 사용 / 3 같은 이름의 다른 스킬이 이미 있음(덮어쓰지 않음)
EOF
}

say()  { printf '%s\n' "$*"; }
warn() { printf '⚠️  %s\n' "$*" >&2; }
die()  { local code="$1"; shift; printf '❌ %s\n' "$*" >&2; exit "$code"; }

MODE=user
NOTES=0
CLOCK=1
DRY=0
for arg in "$@"; do
  case "$arg" in
    --repo) MODE=repo ;;
    --notes) NOTES=1 ;;
    --no-clock) CLOCK=0 ;;
    --dry-run) DRY=1 ;;
    -h|--help) usage; exit 0 ;;
    *) printf '❌ 알 수 없는 옵션: %s\n\n' "$arg" >&2; usage >&2; exit 2 ;;
  esac
done

HOME_DIR="${HOME:-}"
[ -n "$HOME_DIR" ] || die 1 "HOME 환경 변수가 비어 있습니다."
CWD="$(pwd -P)"
case "$CWD/" in
  "$KIT_DIR/"*) IN_KIT=1 ;;
  *) IN_KIT=0 ;;
esac

[ "$DRY" = 1 ] && say "[dry-run] 아무것도 바꾸지 않습니다. 할 일만 보여 줍니다."

# ---- 1. 설치할 스킬 찾기 ----
[ -d "$SRC_SKILLS" ] || die 1 "스킬 폴더가 없습니다: $SRC_SKILLS (키트를 다시 clone 하세요)"
SKILLS=()
N_SKILLS=0
for d in "$SRC_SKILLS"/*; do
  [ -d "$d" ] || continue
  name="$(basename "$d")"
  if [ -f "$d/SKILL.md" ]; then
    SKILLS+=("$name")
    N_SKILLS=$((N_SKILLS + 1))
  else
    warn "SKILL.md 가 없어 건너뜀: $name"
  fi
done
[ "$N_SKILLS" -gt 0 ] || die 1 "설치할 스킬이 없습니다: $SRC_SKILLS 가 비어 있음 (키트를 다시 clone 하세요)"

# ---- 2. 설치 위치 ----
if [ "$MODE" = repo ]; then
  [ "$CWD" != "$KIT_DIR" ] || die 2 "--repo 는 과제 폴더에서 실행하세요. 지금은 키트 폴더입니다: $CWD"
  DEST="$CWD/.agents/skills"
else
  DEST="$HOME_DIR/.agents/skills"
fi
if [ "$IN_KIT" = 1 ] && [ "$CWD" != "$KIT_DIR" ]; then
  warn "지금 위치가 키트 폴더 안입니다($CWD). 연습이 아니라면 과제 폴더에서 실행하세요."
fi
say "스킬 ${N_SKILLS}개 → $DEST"

# 두 폴더 내용이 같은가? (diff 가 없으면 cksum 목록 비교)
same_tree() {
  if command -v diff >/dev/null 2>&1; then
    diff -rq "$1" "$2" >/dev/null 2>&1
  else
    [ "$(cd "$1" && find . -type f -exec cksum {} + | sort)" = "$(cd "$2" && find . -type f -exec cksum {} + | sort)" ]
  fi
}

# ---- 3. 충돌 먼저 전부 확인 (하나라도 충돌이면 아무것도 복사하지 않음) ----
TO_COPY=()
N_COPY=0
N_SAME=0
N_CONFLICT=0
for name in "${SKILLS[@]}"; do
  src="$SRC_SKILLS/$name"
  dst="$DEST/$name"
  if [ -e "$dst" ] || [ -L "$dst" ]; then
    if [ -d "$dst" ] && same_tree "$src" "$dst"; then
      say "  = $name: 이미 설치됨 (내용 같음) — 건너뜀"
      N_SAME=$((N_SAME + 1))
    else
      N_CONFLICT=$((N_CONFLICT + 1))
      printf '❌ %s: 같은 이름인데 내용이 다른 스킬이 이미 있음 — 덮어쓰지 않음\n' "$name" >&2
      printf '   위치: %s\n' "$dst" >&2
      if [ -d "$dst" ] && command -v diff >/dev/null 2>&1; then
        { diff -rq "$src" "$dst" 2>&1 || true; } | head -n 5 | sed 's/^/   차이: /' >&2
      elif [ ! -d "$dst" ]; then
        printf '   차이: 폴더가 아니라 파일입니다\n' >&2
      fi
    fi
  else
    TO_COPY+=("$name")
    N_COPY=$((N_COPY + 1))
  fi
done

if [ "$N_CONFLICT" -gt 0 ]; then
  cat >&2 <<EOF

중단(종료 코드 3): 위 스킬은 키트 것과 내용이 다릅니다. 아무것도 복사하지 않았습니다.
  - 예전 키트 버전이면: 직접 확인한 뒤 그 폴더를 지우거나 옮기고 다시 실행하세요.
  - 키트와 무관한 스킬이면: 지우지 말고, Codex에게 키트 SKILL.md를 직접 읽게 하세요.
    예) ~/hynix-kit/.agents/skills/<이름>/SKILL.md 를 읽고 그대로 따라 줘.
EOF
  exit 3
fi

# ---- 4. 복사 ----
if [ "$N_COPY" -gt 0 ]; then
  if [ "$DRY" = 1 ]; then
    say "  [dry-run] mkdir -p $DEST"
  else
    mkdir -p "$DEST"
  fi
  for name in "${TO_COPY[@]}"; do
    if [ "$DRY" = 1 ]; then
      say "  [dry-run] 복사 예정: $name → $DEST/$name"
    else
      cp -R "$SRC_SKILLS/$name" "$DEST/$name"
      say "  + $name: 설치함"
    fi
  done
fi
say "스킬: 새로 ${N_COPY}개, 이미 있음 ${N_SAME}개"
if [ "$MODE" = repo ]; then
  warn "--repo: 과제 폴더에 .agents/ 가 생겼습니다. 제출물에 섞이지 않게 주의하세요."
fi

# ---- 5. 노트 템플릿 (--notes) ----
if [ "$NOTES" = 1 ]; then
  if [ "$CWD" = "$KIT_DIR" ]; then
    warn "--notes: 키트 폴더에는 노트를 만들지 않습니다. 과제 폴더에서 다시 실행하세요."
  else
    for f in PLAN.md DECISIONS.md; do
      t="$KIT_DIR/templates/$f"
      if [ ! -f "$t" ]; then
        warn "템플릿 없음: $t"
      elif [ -e "$CWD/$f" ]; then
        say "  = $f: 이미 있음 — 그대로 둠"
      elif [ "$DRY" = 1 ]; then
        say "  [dry-run] 복사 예정: $t → $CWD/$f"
      else
        cp "$t" "$CWD/$f"
        say "  + $f: 만듦 ($CWD/$f)"
      fi
    done
  fi
fi

# ---- 6. 시험 시계 (이미 시작돼 있으면 리셋하지 않음) ----
CLOCK_PY="$KIT_DIR/tools/clock.py"
CLOCK_FILE="${HYNIX_CLOCK_FILE:-$HOME_DIR/.hynix-clock.json}"
if [ "$CLOCK" = 0 ]; then
  say "시계: --no-clock — 시작하지 않음"
elif ! command -v python3 >/dev/null 2>&1; then
  warn "python3 가 없어 시계를 건너뜁니다. 플랫폼 타이머를 보세요. (스킬 설치는 끝남)"
elif [ ! -f "$CLOCK_PY" ]; then
  warn "tools/clock.py 가 없어 시계를 건너뜁니다. 플랫폼 타이머를 보세요."
elif [ -e "$CLOCK_FILE" ]; then
  say "시계: 이미 시작됨 — 리셋하지 않음 ($CLOCK_FILE)"
  if [ "$DRY" = 0 ]; then
    python3 "$CLOCK_PY" status || warn "clock.py status 실패 — 무시하고 계속"
  fi
elif [ "$DRY" = 1 ]; then
  say "  [dry-run] 실행 예정: python3 $CLOCK_PY start"
else
  python3 "$CLOCK_PY" start || warn "clock.py start 실패 — 무시하고 계속 (플랫폼 타이머를 보세요)"
fi

# ---- 7. 다음 할 일 ----
cat <<EOF

다음 할 일
 ① codex 를 새로 시작하세요 (이미 켜져 있으면 종료 후 다시). 스킬은 시작할 때만 읽힙니다. /skills 로 hx-* 확인.
EOF
if [ "$MODE" = repo ]; then
  say "    (--repo 설치: codex 를 이 폴더에서 시작하세요: $CWD)"
fi
cat <<EOF
 ② 첫 요청문 (그대로 붙여 넣기):

$FIRST_PROMPT

 ③ 스킬이 안 보이면 이렇게 요청: ~/hynix-kit/.agents/skills/<이름>/SKILL.md 를 직접 읽고 그대로 따라 줘.
EOF
if [ "$KIT_DIR" != "$(cd "$HOME_DIR" 2>/dev/null && pwd -P)/hynix-kit" ]; then
  warn "키트 위치가 ~/hynix-kit 이 아닙니다: $KIT_DIR — 요청문의 ~/hynix-kit 을 이 경로로 바꿔 쓰세요."
fi
exit 0
