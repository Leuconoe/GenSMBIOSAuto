# 요청 간격·OCR 경고 Gap Analysis

> 날짜: 2026-08-28  
> 기준: `request-pacing-and-ocr-warnings.plan.md` → 구현 → 테스트

## 요구사항 대조

| ID | 결과 | 증거 |
|---|---|---|
| FR-01 | 충족 | CLI/workflow 기본 5/5초, checker 기본 3초; `test_pacing_defaults_and_overrides` |
| FR-02 | 충족 | `_wait_for_next_captcha`; sleep 목록 `[3, 3]`, `[3]` 테스트 |
| FR-03 | 충족 | `--captcha-delay`; parser 기본/override 테스트 |
| FR-04 | 충족 | CPU·비양자화 Reader 인자 및 특정 `pin_memory` 경고 캡처 테스트 |
| FR-05 | 충족 | `ManualCaptchaSolver`; 열기·입력·정규화·임시 파일 삭제·EOF 테스트 |
| NFR-01 | 충족 | 41개 테스트 0.026초, 외부 HTTP와 실제 sleep 없음 |

## 점수

| Dimension | Score | 근거 |
|---|---:|---|
| Structural | 100 | 기존 checker/workflow/CLI 경계를 유지하고 optional 인자만 추가 |
| Functional | 98 | 기본·override·오류·마지막 시도 분기 검증 |
| Contract | 100 | 기존 Apple 요청 payload/분류 테스트 전부 유지 |
| Runtime | 94 | CLI help/compile/unit 통과; 실제 Apple 요청은 의도적으로 생략 |

가중 일치율: `0.15×100 + 0.25×98 + 0.25×100 + 0.35×94 = 97.4%`

## Gap

- Critical: 없음
- Important: 없음
- Minor: Ruff/Bandit가 현재 Python 및 QA venv에 설치되지 않아 이번 변경에서 재실행하지 못함
- Minor: Apple 실서비스 검증은 요청 제한을 악화시키지 않기 위해 생략

## 판정

97.4%로 기본 90% 기준을 충족하고 Critical 이슈가 없다. repair iteration 없이 QA로 진행한다.
