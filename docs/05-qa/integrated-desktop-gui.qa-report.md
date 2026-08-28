# 통합 데스크톱 GUI QA

> 결과: **PASS** · 2026-08-28

| Level | Result | Evidence |
|---|:---:|---|
| L1 unit/build | PASS | 49 tests, compileall, wheel build |
| L2 contracts | PASS | checker/workflow 전체 fixture와 bridge submit/cancel/fail |
| L3 desktop journey | PASS | module smoke, 외부 폴더 GUI wrapper smoke, real Tk capture |
| L4 UX/operations | PASS | 876×699 최소 창 캡처, keyboard Enter, status/log/result, contrast 4.81–15.42 |
| L5 security/data flow | PASS | 외부 AI 전송 없음, worker UI 직접 접근 없음, cancel/fail deadlock 해제 |

## 데이터 흐름

1. 설정 input → `GuiSettings.parse` 검증
2. Start handler → daemon worker
3. 기존 generator/checker/workflow 계약 호출
4. CAPTCHA bytes → queue → Tk `PhotoImage`
5. 사람 입력 → bridge event → checker validation
6. `AttemptEvent`/`WorkflowResult` → queue
7. log/status/result 렌더링 및 clipboard 복사

Happy path와 cancel/image-error failure path 모두 테스트됐다. Apple live 전체 여정은 요청 제한
방지를 위해 SKIP했다. Ruff/Bandit는 모듈 부재로 SKIP했다. Critical/Major finding은 0건이다.
