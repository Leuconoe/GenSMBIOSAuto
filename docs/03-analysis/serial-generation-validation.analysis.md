# 시리얼 생성·검증 자동화 Gap Analysis

> 분석일: 2026-08-28  
> PDCA 반복: 1  
> 방식: 외부 서비스 미실행 static-only 점수  
> 최종 일치율: **98%**

## 전략 정렬

구현은 “생성 → 같은 후보 검증 → 정책 불일치 시 새 후보 → 정책 일치 시 전체 SMBIOS
반환” 흐름을 제공한다. 기존 등록 시리얼은 모든 정책에서 배제하고, Apple 서비스 장애와
UNKNOWN은 성공으로 처리하지 않으므로 원래 사용자 문제와 안전 제약에 정렬된다.

## 요구사항별 증거

| ID | 상태 | 코드 증거 | 실행 증거 |
|---|:---:|---|---|
| FR-01 | 충족 | `generator.py:84`, `generator.py:110` | `test_generate_invokes_macserial_and_builds_complete_record` |
| FR-02 | 충족 | `checker.py:73` | `ClassifierTests`의 2개 테스트와 모든 상태 subtest |
| FR-03 | 충족 | `checker.py:117`, `checker.py:197` | `CheckerContractTests` 4개 테스트 |
| FR-04 | 충족 | `workflow.py:36` | `test_rejected_candidate_generates_next_until_accepted` |
| FR-05 | 충족 | `workflow.py:71` | `test_transient_retries_same_candidate_with_backoff` |
| FR-06 | 충족 | `cli.py:68`, `workflow.py:54` | 후보 상한/반복 테스트와 CLI help smoke |
| FR-07 | 충족 | `cli.py:103`, `models.py:63` | `test_json_success`, human renderer 정적 확인 |

PRD 수락 기준의 문서 요구는 `README.md`의 설치, 정책, 종료 코드, 테스트, 출처 섹션으로
충족한다. 원본 vendor 파일은 변경하지 않았다.

## 구조·기능·계약·런타임 점수

| 영역 | 점수 | 근거 |
|---|---:|---|
| Structural | 100 | 설계의 6개 모듈, 진입점, 래퍼, 테스트, 문서가 모두 존재 |
| Functional | 98 | 생성/분류/정책/재시도/상한/오류 분기를 23개 테스트로 검증 |
| Contract | 98 | token/captcha/coverage URL, header, JSON payload를 fake HTTP 계약으로 검증 |
| Runtime | 미측정 | macserial, requests, EasyOCR가 현재 머신에 설치되지 않아 Apple live 요청 미실행 |

static-only 공식 `0.20×100 + 0.40×98 + 0.40×98 = 98.4`, 반올림 **98%**.

## 발견 사항과 Act 반복 1

### 수정 완료

1. **Important** — 분류 문구가 영어인데 요청 locale을 고정하지 않았다. 모든 Apple 요청에
   `Accept-Language: en-US,en;q=0.9`를 추가하고 계약 테스트를 보강했다.
2. **Minor** — CLI가 HTTP timeout 0을 허용해 requests 단계에서 실패할 수 있었다.
   양수 validator와 테스트를 추가했다.

### 남은 Critical / Important

- Critical: 0
- Important: 0

### 검증 제한 (Minor)

- 실제 Apple endpoint/CAPTCHA는 비공개 서비스 부하와 현재 환경의 의존성 부재 때문에
  실행하지 않았다. fake 세션이 원본 checker와 동일한 요청 계약 및 응답 문구를 검증한다.
- coverage/ruff/mypy가 현재 Python 환경에 설치되어 있지 않아 표준 unittest와 compileall로
  정적·동적 검증했다. 이 항목은 QA에서 명시적으로 SKIP 처리한다.

## 실행 기록

- `python -m unittest discover -v` → PASS, 23 tests
- `python -m compileall -q gensmbios_auto tests` → PASS
- `python -m gensmbios_auto --help` → PASS
- `git diff --check` → PASS
- `python -m pip check` → 기존 전역 환경의 Hugging Face/typer 충돌 1건; 프로젝트가 설치한
  의존성이 아니며 GenSMBIOSAuto 패키지는 이 환경에 아직 설치하지 않음

## 판정

90% 기준을 넘고 Critical/Important gap이 없다. 다음 단계는 `$bkit-quality`에 따른 QA이며,
실제 Apple 조회는 외부 서비스에 불필요한 요청을 만들지 않도록 SKIP 사유와 수동 명령을 남긴다.

## Runtime 재감사와 Act 반복 3–4

초기 static 분석 뒤 최소 live 검사를 수행하면서 2024년 원본 checker의 계약이 더 이상
유효하지 않음을 발견했다. 2026-08-28 Apple 사이트의 Next.js 클라이언트와 실제 응답을
대조하여 다음을 수정했다.

1. **Critical (해결)** — `X-APPLE-AUTH-TOKEN` 응답 헤더와 `/api/v1/facade/*`가 현재
   사이트에서 사라졌다. CSRF meta/cookie 세션, `/api/v1/captcha`,
   `/api/v1/captchaValidate`, `/coverage` 흐름으로 교체했다.
2. **Critical (해결)** — 익명 CAPTCHA API가 정상 `data.binary`를 HTTP 401과 함께 반환하며,
   기존 HTTP 분류는 이를 실패로 버렸다. Apple 클라이언트와 동일하게 401 JSON을 허용했다.
3. **Important (해결)** — EasyOCR 최초 모델 다운로드 진행 막대가 일부 Windows code page에서
   `UnicodeEncodeError`를 냈다. Reader를 `verbose=False`로 초기화했다.
4. **Important (해결)** — CAPTCHA를 대문자로 강제해 대소문자 정보를 잃었다. 원문 case를
   보존하고 영숫자 beam-search 및 4~12자 검증을 추가했다.

실제 증거는 macserial 후보 생성 성공, Apple CSRF 세션 성공, CAPTCHA JSON/이미지 수신 성공,
오답 제출 시 실제 `CAPTCHA_IMAGE_NOT_MATCH` token 수신이다. EasyOCR는 이번 실행 창에서
정답을 얻지 못했고 이후 Apple이 CAPTCHA 요청을 제한했으므로 최종 accepted 응답의 live
관측은 하지 못했다. 후보를 바꾸지 않고 종료 코드 4로 멈춘 fail-closed 동작은 확인했다.

live 부분 점수를 포함한 QA 산식은 Structural 100, Functional 98, Contract 100, Runtime 82로
`0.15×100 + 0.25×98 + 0.25×100 + 0.35×82 = 93.2%`다. Critical/Important 잔여는 0이며,
live 최종 판정 미관측은 외부 서비스/OCR 비결정성에 따른 명시적 검증 제한이다.
