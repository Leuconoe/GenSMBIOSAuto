# 요청 간격·OCR 경고 완료 보고서

> **Status**: Complete  
> **Project**: GenSMBIOSAuto  
> **Version**: 0.1.0  
> **Author**: Codex  
> **Completion Date**: 2026-08-28  
> **PDCA Cycle**: #1

## Executive Summary

| Perspective | Result |
|---|---|
| Problem | CAPTCHA가 연속 요청되고 EasyOCR CPU 경고와 오답이 실행을 방해했다. |
| Solution | 5/5/3초 pacing, manual 기본 모드, 선택적 정리된 EasyOCR 모드를 추가했다. |
| UX Effect | CAPTCHA를 로컬에서 사람이 확인하며 모든 간격을 CLI로 조절할 수 있다. |
| Core Value | 요청 제한 위험과 콘솔 잡음을 줄이고 검증 신뢰성을 높였다. |

완료율 100% (성공 기준 5/5), 최종 일치율 97.4%, repair iteration 0회다.

## 성공 기준

| # | Criteria | Status | Evidence |
|---|---|:---:|---|
| SC-1 | 기본 5/5/3초 pacing | Met | parser/workflow/checker fake sleep 테스트 |
| SC-2 | CAPTCHA delay CLI override | Met | `test_pacing_defaults_and_overrides` |
| SC-3 | manual CAPTCHA 기본값 | Met | CLI 및 solver journey 테스트 |
| SC-4 | 관측된 EasyOCR CPU 경고 해소 | Met | Reader 인자 및 경고 캡처 테스트 |
| SC-5 | 자동 회귀 검증 | Met | unittest 41/41, compile, wheel PASS |

## 주요 결정

- 외부 AI/OpenRouter로 CAPTCHA를 자동 해독하거나 이미지를 전송하지 않는다.
- 사람 입력 `manual`을 기본값으로 하고 기존 로컬 EasyOCR는 `--captcha-mode easyocr`로 유지한다.
- EasyOCR는 CPU·비양자화로 초기화하고, 라이브러리의 정확한 `pin_memory` 경고만 호출 범위에서 필터링한다.
- 재시도 횟수와 Apple 상태 수락 정책은 변경하지 않는다.

## 변경 파일

| Area | Files |
|---|---|
| Runtime | `gensmbios_auto/checker.py`, `workflow.py`, `cli.py` |
| Tests | `tests/test_checker.py`, `tests/test_cli.py` |
| User docs | `README.md` |
| PDCA | plan, analysis, QA, report 및 기존 plan/design 보정 |

## QA와 제한

- PASS: 41 tests, compileall, CLI help, wheel build, diff whitespace check
- SKIP: Ruff/Bandit—현재 환경에 모듈 없음
- SKIP: Apple 실서비스—추가 요청 제한을 만들지 않도록 실행하지 않음
- 로컬 EasyOCR는 여전히 확률적이며 권장 기본값은 manual이다.

## 다음 권장 동작

기본 명령으로 실행해 열린 이미지를 보고 CAPTCHA를 터미널에 입력한다. 더 긴 간격이 필요하면
`--candidate-delay`, `--retry-delay`, `--captcha-delay`를 늘린다.
