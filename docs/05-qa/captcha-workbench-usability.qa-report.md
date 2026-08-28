# QA Report: CAPTCHA 작업대 가독성 및 입력

> **Date**: 2026-08-28  
> **Verdict**: PASS  
> **Pass Rate**: 100% (실행한 검사)  
> **Critical Issues**: 0

## Test Summary

| Level | Type | Status | Evidence |
|---|---|:---:|---|
| L1 | Unit/static/build | PASS | GUI 16/16, 전체 59/59, compileall, wheel |
| L2 | 기존 checker 계약 | PASS | checker 회귀 테스트 |
| L3 | Tk desktop smoke | PASS | 560×300 이미지와 `a-1한` → `A1` |
| L4 | 실제 UX 캡처 | PASS | 이미지 560×300 ≤ 라벨 606×312, 상·하단 확인 |
| L5 | 데이터 노출/회귀 | PASS | GUI만 전체 시리얼, CLI 마스킹/자동 저장 유지 |

## Commands

- `python -m unittest tests.test_gui -v` → 16 passed
- `python -m unittest discover -v` → 59 passed
- `python -m compileall -q gensmbios_auto tests` → passed
- `python -m gensmbios_auto.gui --smoke` → passed
- `python -m pip wheel . --no-deps --no-build-isolation --wheel-dir .bkit/runtime/dist` → passed
- 실제 Tk 경계 샘플 캡처 → 1040×920 window, 560×300 image, 606×312 label

## Review Notes

- 전체 시리얼은 사용자의 명시적 요청에 따라 로컬 GUI 로그에만 표시한다.
- CLI 진행 출력의 기존 마스킹은 유지한다.
- 입력 trace는 재진입 guard를 사용하며 입력/붙여넣기에 동일한 정규화를 적용한다.
- Ruff/Bandit은 환경에 설치되지 않아 SKIP. 실제 Apple 요청은 CAPTCHA/rate-limit을
  불필요하게 소비하므로 SKIP.
- 웹 UI가 아니므로 Chrome MCP는 해당 없음.

