# QA Report: 시리얼 생성·검증 자동화

> **Date**: 2026-08-28  
> **Verdict**: PASS (live 최종 판정 미관측 제한 포함)  
> **Pass Rate**: 100% (34/34 automated tests)  
> **Critical Issues**: 0  
> **Feature**: serial-generation-validation

## 1. Test Summary

| Level | Type | Status | Evidence | Failed |
|---|---|:---:|---|---:|
| L1 | Unit/static/build | PASS | unittest 34/34, coverage 88%, Ruff, compileall, wheel | 0 |
| L2 | API/contract | PASS | fake HTTP 전체 계약 + live CSRF/session/captcha + 실제 error token | 0 |
| L3 | CLI E2E | PASS* | hermetic 성공 journey, live journey는 OCR/Apple 제한에서 안전 종료 | 0 |
| L4 | UX/operations | PASS | masking, backoff, candidate cap, Ctrl+C/종료 코드, JSON/human 출력 | 0 |
| L5 | Security/data flow | PASS | Bandit 0건, shell 미사용, 임시 CAPTCHA 삭제, 7-layer 100% | 0 |

`PASS*`: 정책 일치 Apple 응답의 live 관측은 CAPTCHA 비결정성과 세션 제한 때문에 SKIP했다.
성공 경로는 현재 API fixture와 완전한 CLI/workflow 통합 테스트로 검증했다.

## 2. Acceptance Tests

| ID | 사전 조건 | 동작 | 기대/실제 | 상태 |
|---|---|---|---|:---:|
| QA-01 | fake macserial 정상 출력 | iMac19,1 생성 | 5개 SMBIOS 필드 생성 / 일치 | PASS |
| QA-02 | registered 뒤 purchase-date fixture | safe-unused 반복 | 두 번째 후보 반환 / 일치 | PASS |
| QA-03 | rate/service fixture | 검사 실행 | 같은 serial 재시도+백오프 / 일치 | PASS |
| QA-04 | unknown fixture | 검사 실행 | 즉시 fail-closed / 일치 | PASS |
| QA-05 | 현재 Apple JSON fixture | 401 captcha + validation token | 정상 data/상태 분류 / 일치 | PASS |
| QA-06 | 격리 wheel 환경 | install, `--version` | 0.1.0 실행 / 일치 | PASS |
| QA-07 | 실제 GenSMBIOS macserial | iMac19,1 1개 생성 | model/12자 serial/17자 MLB/UUID/ROM / 일치 | PASS |
| QA-08 | 실제 Apple 사이트 | session/captcha 요청 | CSRF와 image captcha 수신 / 일치 | PASS |
| QA-09 | 실제 오답 CAPTCHA | captchaValidate POST | `CAPTCHA_IMAGE_NOT_MATCH` / 일치 | PASS |
| QA-10 | 실제 OCR 불일치/제한 | 후보 1개 CLI 실행 | 후보 교체 없이 종료 4 / 일치 | PASS |

## 3. Findings

Critical/Major/Minor 미해결 finding은 없다. 이번 QA에서 발견한 다음 항목은 Act 반복으로
해결하고 전체 회귀를 재실행했다.

1. [CRITICAL, 해결] `checker.py`의 2024년 facade/auth-header 계약이 현재 Apple API와 불일치.
2. [CRITICAL, 해결] 정상 CAPTCHA JSON의 익명 HTTP 401을 오류로 처리.
3. [MAJOR, 해결] Windows 비대화형 콘솔에서 EasyOCR 모델 진행 막대 Unicode 오류.
4. [MAJOR, 해결] CAPTCHA case 손실과 길이 미검증.
5. [MINOR, 해결] Ruff 형식/정적 위반, 패키지 license deprecation, 75% 초기 coverage.

## 4. Seven-layer Data-flow Trace

| Layer | Happy path | Failure path | 증거 |
|---|---|---|---|
| 1. UI input | argparse model/policy/options | 음수/0 경계 거부 | `cli.py`, CLI validator tests |
| 2. Handler | generator/checker/workflow 구성 | 예외별 exit code | `cli.run`, `test_expected_failures_*` |
| 3. Transport | argv subprocess + HTTPS Session | timeout/HTTP/JSON 오류 | generator/checker contract tests |
| 4. Validation | macserial parser, OCR 4~12자, enum/policy | UNKNOWN 성공 금지 | classifier/policy tests |
| 5. External state | Apple read-only 조회, cookie session | CAPTCHA/rate limit 재시도 | live observation, retry tests |
| 6. Response | `CheckResult` → `WorkflowResult` | typed actionable error | model serialization tests/CLI tests |
| 7. UI render | 성공 시 전체 SMBIOS/JSON | 진행 serial masking, 안정 exit | human/JSON/masking tests |

S1 data-flow integrity는 **100%**다. 영속 DB나 외부 write는 없으며 CAPTCHA 임시 파일은
`finally`에서 삭제된다.

## 5. Security and Operations

- `subprocess`는 argv list, `shell=False` 기본, 명시 binary 경로와 timeout을 사용한다.
- Apple ID/secret을 요구하거나 저장하지 않는다. CSRF token은 메모리 Session 범위에만 있다.
- 성공 전 진행 로그에는 시리얼을 마스킹한다. 성공 출력은 사용자가 요청한 최종 산출물이다.
- 순차 실행, 후보 간 지연, 동일 후보 지수 백오프, 최대 checker retry로 과도 요청을 제한한다.
- UNKNOWN/서비스 오류/CAPTCHA 실패를 후보 불합격이나 성공으로 오인하지 않는다.
- Bandit 결과: High 0, Medium 0, Low 0 (두 inline 예외는 API token 문자열과 안전한 subprocess 경계).

## 6. Metrics

| Metric | Value |
|---|---:|
| QA automated pass rate | 100% (34/34) |
| Line coverage | 88% (478 statements, 58 missed) |
| Final weighted match rate | 93% |
| Critical/Major unresolved | 0 / 0 |
| Runtime error count in hermetic suite | 0 |
| Data-flow integrity | 100% |
| Wheel SHA-256 | `2A07F1DDB4E59F9BC3C6DE07A9B07B2FCF461820A98100E2E222BDC967F41F23` |

## 7. Commands and Results

- `uvx ruff check gensmbios_auto tests` → PASS
- `uvx ruff format --check gensmbios_auto tests` → PASS
- `uvx bandit -q -r gensmbios_auto` → PASS, 0 findings
- `coverage run --source=gensmbios_auto -m unittest discover -v` → PASS, 34 tests
- `coverage report --fail-under=80` → PASS, 88%
- `python -m compileall -q gensmbios_auto tests` → PASS
- `uv build --wheel` → PASS
- isolated wheel install + `gensmbios-auto --version` → PASS, 0.1.0
- live policy-match journey → SKIP after fail-closed OCR/Apple rate-limit evidence; 재시도 명령은 README 참조

## 8. Release Decision

릴리스 가능하다. 외부 CAPTCHA 성공률은 보장할 수 없지만 실패 시 잘못된 시리얼을 반환하지
않으며 같은 후보로 제한 재시도 후 명확히 중단한다. Apple UI 계약이 다시 바뀌면 UNKNOWN 또는
service-error로 닫히므로 classifier/API adapter를 갱신해야 한다.

## Version History

| Version | Date | Changes |
|---|---|---|
| 1.0 | 2026-08-28 | L1–L5 QA 및 live 최소 계약 감사 |
