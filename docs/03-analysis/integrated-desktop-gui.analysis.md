# 통합 데스크톱 GUI Gap Analysis

## 성공 기준 대조

| ID | Result | Evidence |
|---|:---:|---|
| GUI-01 단일 창 CAPTCHA/Enter | PASS | `CaptchaBridge`, Tk 작업대, smoke + screenshot |
| GUI-02 반응형 worker | PASS | queue 기반 UI marshal, daemon worker, interruptible sleep |
| GUI-03 시작/중단/오류/성공 | PASS | 명시적 widget state와 bridge cancel/fail 테스트 |
| GUI-04 전체 결과·복사 | PASS | formatter test, persistent result view |
| GUI-05 CLI/패키징 유지 | PASS | 49 tests, compileall, wheel, 외부 경로 wrapper smoke |

## 점수

| Dimension | Score | Evidence |
|---|---:|---|
| Structural | 100 | plan/design의 app/bridge/worker/launcher 구조 일치 |
| Functional | 97 | 설정 검증, 제출, 중단, 이미지 실패, 결과 흐름 검증 |
| Contract | 99 | 기존 checker/workflow를 직접 재사용해 Apple 계약 분기 없음 |
| Runtime | 94 | 실제 Tk 캡처·최소 크기·smoke·wheel; live Apple은 생략 |

가중 일치율: `0.15×100 + 0.25×97 + 0.25×99 + 0.35×94 = 96.9%`.

## Review findings

- 수정 완료: 설정 하단 실행 버튼 및 대기 입력 잘림 — 실행 제어 상단 고정과 간격 압축
- 수정 완료: CAPTCHA 이미지 표시 실패 시 worker 대기 — `CaptchaBridge.fail()` 추가
- Critical 0, Major 0, Minor 0
- 미검증 위험: Apple 실서비스 전체 GUI 여정은 추가 rate limit 방지를 위해 실행하지 않음

Hallmark self-critique는 P4/H5/E4/S5/R5/V4이고 적용 가능한 slop gate는 모두 통과했다.
본문/버튼/로그/오류/성공 색상 대비는 4.81:1–15.42:1이다.
