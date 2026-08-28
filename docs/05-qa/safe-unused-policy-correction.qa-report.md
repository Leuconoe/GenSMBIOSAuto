# safe-unused 정책 교정 QA

> 결과: **PASS** · 2026-08-28

| Level | Result | Evidence |
|---|:---:|---|
| L1 policy unit | PASS | invalid=False, purchase-date=True, registered=False |
| L2 workflow contract | PASS | invalid 후보 뒤 두 번째 purchase-date 후보 반환 |
| L3 CLI regression | PASS | 전체 49 tests 통과 |
| L4 UX semantics | PASS | README/GUI status에 엄격 의미 표시 |
| L5 safety | PASS | registered 및 unknown은 계속 거부 |

Ruff/Bandit는 현재 환경에 설치되지 않아 SKIP했다. 정책 핵심 계약과 전체 회귀는 PASS다.
