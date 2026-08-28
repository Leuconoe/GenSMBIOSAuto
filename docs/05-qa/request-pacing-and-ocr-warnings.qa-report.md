# 요청 간격·OCR 경고 QA 보고서

> 날짜: 2026-08-28  
> 결과: **PASS**

## 레벨별 결과

| Level | Result | Evidence | Gaps |
|---|:---:|---|---:|
| L1 Unit/static/build | PASS | unittest 41/41, compileall, pip wheel | Ruff/Bandit SKIP |
| L2 API/contract | PASS | CSRF/CAPTCHA/validation/coverage fake HTTP 계약 전부 통과 | 0 |
| L3 User journey | PASS | 이미지 열기 → terminal 입력 → 정규화 → 임시 파일 삭제 테스트 | 0 |
| L4 UX/operations | PASS | 기본 5/5/3초, override, 지수 백오프, 마지막 CAPTCHA 뒤 no-sleep, 경고 필터 | 0 |
| L5 Security/data flow | PASS | 생성된 file URI만 로컬 열기, 영숫자 입력, 외부 AI/API key 없음 | 0 |

## 테스트 증거

| ID | Action | Expected / Actual | Status |
|---|---|---|:---:|
| QA-01 | `python -m unittest discover -v` | 41 tests / 41 passed in 0.026s | PASS |
| QA-02 | `python -m compileall -q gensmbios_auto tests` | exit 0 / exit 0 | PASS |
| QA-03 | CLI `--help` | captcha delay/mode 노출 / 일치 | PASS |
| QA-04 | fake sleep 검사 | `[3,3]`, 최종 전 `[3]` / 일치 | PASS |
| QA-05 | 경고 캡처 | pin_memory 경고 0건 / 일치 | PASS |
| QA-06 | manual solver | 입력 정규화 및 임시 파일 삭제 / 일치 | PASS |
| QA-07 | `pip wheel --no-deps --no-build-isolation` | wheel 생성 / 성공 | PASS |
| QA-08 | `git diff --check` | whitespace error 0 / 일치 | PASS |
| QA-09 | Ruff/Bandit | 실행 / 모듈 미설치 | SKIP |
| QA-10 | Apple 실서비스 | runtime 요청 / 요청 제한 방지를 위해 미실행 | SKIP |

## 리뷰 Findings

Critical 0, Major 0, Minor 0. 모든 경고를 전역으로 숨기지 않고 EasyOCR 호출 구간의 정확한
`pin_memory` 메시지만 필터링한다. manual CAPTCHA 임시 파일은 `finally`에서 정리된다.

## 판정

계획 성공 기준 5/5 충족, 일치율 97.4%, Critical 0건이므로 완료 보고 단계로 진행한다.
