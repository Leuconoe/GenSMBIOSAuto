# 시리얼 생성·검증 자동화 완료 보고서

> **Status**: Complete  
> **Project**: GenSMBIOSAuto  
> **Version**: 0.1.0  
> **Author**: Codex  
> **Completion Date**: 2026-08-28  
> **PDCA Cycle**: #1, repair iterations 4

## Executive Summary

GenSMBIOS의 실제 macserial 후보 생성과 현재 Apple Coverage의 CSRF/CAPTCHA 검증을 하나의
CLI로 통합했다. 사용자는 모델과 안전 정책을 한 번 지정하면 정책 일치까지 후보 생성을
반복하며, Apple/OCR 오류는 새 후보 탈락으로 오판하지 않는다. 34개 테스트, 88% coverage,
정적·보안·패키지 검증을 통과했고 최종 설계 일치율은 93%다.

## 성공 기준 최종 상태

| # | 기준 | 상태 | 증거 |
|---|---|:---:|---|
| SC-1 | 지정 모델의 완전한 SMBIOS 생성 | 충족 | `generator.py`, generator tests, live macserial smoke |
| SC-2 | 생성 직후 같은 serial Apple 검증 | 충족 | `checker.py`, current API contract/live session evidence |
| SC-3 | 정책 불일치 시 새 후보 반복 | 충족 | workflow tests |
| SC-4 | 기본 무제한, Ctrl+C, 선택 상한 | 충족 | `workflow.py`, CLI args/tests |
| SC-5 | transient는 같은 후보 재시도 | 충족 | retry tests + live exit 4 observation |
| SC-6 | 전체 값/판정/횟수 출력 | 충족 | human/JSON CLI tests |
| SC-7 | 외부 네트워크 없는 분기 테스트 | 충족 | 34/34 unittest |
| SC-8 | 설치/정책/제한/출처 문서 | 충족 | `README.md`, `LICENSE`, PDCA docs |

**Success Rate: 8/8 (100%)**

## 제공 산출물

| 구분 | 위치 |
|---|---|
| 통합 라이브러리/CLI | `gensmbios_auto/` |
| Windows/macOS 진입점 | `GenSMBIOSAuto.bat`, `GenSMBIOSAuto.command` |
| 패키징 | `pyproject.toml`, `requirements.txt`, `dist/gensmbios_auto-0.1.0-py3-none-any.whl` |
| 자동 테스트 | `tests/` |
| 사용자 문서/라이선스 | `README.md`, `LICENSE` |
| PDCA 증거 | `docs/00-pm` → `01-plan` → `02-design` → `03-analysis` → `05-qa` → `04-report` |

원본 `GenSMBIOS/`와 `Apple-Serial-Checker/` tracked source는 변경하지 않았다. GenSMBIOS의
정식 설치 기능으로 내려받은 macserial 바이너리는 해당 프로젝트의 ignore 규칙 안에 있다.

## 핵심 결정과 편차

| 결정 | 결과 |
|---|---|
| `safe-unused` 기본 + 엄격 정책 2개 | “유효” 의미를 명시적으로 선택 가능, registered는 항상 거부 |
| vendor 직접 수정 금지 | 원본 업데이트 가능성과 라이선스 경계 유지 |
| 오류는 같은 후보 재시도 | 서비스 장애가 새 후보 생성/탈락을 유발하지 않음 |
| UNKNOWN fail-closed | Apple 변경 시 거짓 성공 방지 |
| 현재 Apple API로 설계 갱신 | 구형 facade 대신 CSRF/captchaValidate/coverage 사용 |

초기 설계의 `X-APPLE-AUTH-TOKEN`은 live 검사에서 폐기된 계약으로 확인되어 current Next.js
흐름으로 변경했다. 이는 원래 가치와 범위를 유지하는 필수 호환성 수정이다.

## 품질 결과와 반복 이력

| 반복 | 발견 | 조치 |
|---:|---|---|
| 1 | locale/timeout 경계 | en-US header, 양수 timeout |
| 2 | lint/format, 75% coverage, license 경고 | Ruff 수정, 실패 경로 테스트, PEP 639 metadata |
| 3 | Apple API와 anonymous 401 변경 | CSRF/cookie/current endpoints 및 token classifier |
| 4 | Windows OCR 출력/case/짧은 결과 | quiet Reader, case 보존, allowlist/beam/길이 검증 |

최종: match 93%, coverage 88%, tests 34/34, Critical 0, Major 0, Bandit 0 findings,
wheel build/install PASS.

## 알려진 제한

- Apple Coverage는 비공개 웹 계약이므로 향후 변경될 수 있다.
- EasyOCR는 확률적이다. 실제 QA 창에서는 정책 일치 응답 전에 CAPTCHA 불일치와 Apple 세션
  제한이 발생했다. 구현은 같은 후보를 유지하고 종료 코드 4로 fail-closed 했으며 README에
  재시도 지침이 있다.
- live 정책 일치 결과를 재현 가능한 테스트로 만들 수 없으므로 현재 API 성공 응답 fixture와
  hermetic end-to-end로 성공 분기를 검증한다.

## 실행 방법

```powershell
python -m pip install -e ".[ocr]"
python GenSMBIOS\GenSMBIOS.py   # 1번 메뉴로 macserial 설치
python -m gensmbios_auto iMac19,1
```

권장 다음 행동은 README의 정책 의미를 읽고 실제 하드웨어에 맞는 SMBIOS 모델로 실행하는
것이다. PDCA 문서 archive는 파일 이동이므로 사용자 승인 전에는 수행하지 않았다.
