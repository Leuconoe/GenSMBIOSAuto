# 요청 간격·OCR 경고 정리 계획

> **Summary**: Apple 요청 기본 간격을 완화하고 CPU EasyOCR의 불필요한 PyTorch 경고를 제거한다.
>
> **Project**: GenSMBIOSAuto
> **Version**: 0.1.0
> **Author**: Codex
> **Date**: 2026-08-28
> **Status**: 계획 완료

## Executive Summary

| Perspective | Content |
|---|---|
| **Problem** | CAPTCHA 재시도가 즉시 연속 실행되고 CPU 환경에 불필요한 PyTorch 경고가 반복된다. |
| **Solution** | 요청 간격을 완화하고 사람 입력 CAPTCHA를 기본으로 제공하며 CPU OCR의 특정 경고를 정리한다. |
| **Function/UX Effect** | Apple 요청 제한과 OCR 오답이 줄며 간격·해결 모드는 CLI에서 조절할 수 있다. |
| **Core Value** | 더 안정적이고 읽기 쉬운 장시간 자동 실행 |

## Context Anchor

| Key | Value |
|---|---|
| **WHY** | 연속 요청과 CPU 전용 PyTorch 경고를 줄인다. |
| **WHO** | Windows CPU 환경에서 GenSMBIOSAuto를 실행하는 사용자 |
| **RISK** | 실제 테스트가 지연되거나 유용한 경고까지 숨길 수 있다. |
| **SUCCESS** | 기본 5/5/3초 간격, manual 기본, CLI 재정의, 특정 경고만 제거, 자동 테스트 통과 |
| **SCOPE** | CLI → checker/workflow → 테스트 → README/QA |

## 1. 범위

### 포함

- 후보 간 기본 2초를 5초로 변경
- 동일 후보 재검사 백오프를 2/4/8초에서 5/10/20초로 변경
- CAPTCHA 실패 간 기본 3초 대기와 `--captcha-delay` 추가
- `--captcha-mode manual|easyocr` 추가, 사람 입력을 기본값으로 설정
- EasyOCR CPU·비양자화 실행 및 `pin_memory` 특정 경고 필터
- 회귀 테스트와 사용자 문서 갱신

### 제외

- 재시도 횟수(동일 후보 3회, CAPTCHA 6회) 변경
- Apple 응답 분류와 수락 정책 변경
- 외부 AI/OpenRouter를 이용한 CAPTCHA 자동 해독
- 모든 Python/PyTorch 경고의 전역 숨김

## 2. 요구사항과 성공 기준

| ID | Requirement | Verification |
|---|---|---|
| FR-01 | 기본 요청 간격을 5/5/3초로 완화 | parser/signature 및 fake sleep 테스트 |
| FR-02 | CAPTCHA 대기는 마지막 실패 뒤에는 실행하지 않음 | fake sleep 호출 목록 |
| FR-03 | `--captcha-delay`로 0 이상 값을 재정의 | CLI 테스트 |
| FR-04 | CPU 경고 두 종류를 해소 | Reader 인자 및 경고 캡처 테스트 |
| FR-05 | manual 모드에서 이미지 표시 후 사람 답을 사용하고 임시 파일을 정리 | solver 테스트 |
| NFR-01 | 테스트가 실제 sleep이나 외부 HTTP를 수행하지 않음 | 전체 unittest 실행 시간/fixture |

## 3. 영향과 위험

| Resource | Consumer | Impact |
|---|---|---|
| `AppleSerialChecker` 생성자 | CLI, checker 테스트 | optional 인자 추가로 호환 유지 |
| `find_acceptable_serial` 기본값 | CLI, 라이브러리 호출자 | 기본 실행만 더 느려짐 |
| EasyOCR 초기화/호출 | 실제 OCR, mock 테스트 | CPU 사용 명시, 양자화 성능 이점 감소 가능 |

특정 `pin_memory` 메시지만 `warnings.catch_warnings()` 안에서 무시하여 다른 경고는 보존한다.
sleep 함수는 주입 가능하게 유지해 테스트 지연을 막는다.

## 4. 구현·검증 순서

1. checker에 CAPTCHA 간격, manual solver, CPU OCR 설정 추가
2. CLI/workflow 기본값과 옵션 연결
3. fake sleep·경고 회귀 테스트 추가
4. README 및 기존 설계/QA 문서 갱신
5. unittest, compileall, CLI help 실행

별도 설계 문서는 생략한다. 기존 모듈 경계를 바꾸지 않는 기본값·optional 인자 변경이기 때문이다.

## Version History

| Version | Date | Changes | Author |
|---|---|---|---|
| 0.1 | 2026-08-28 | 최초 계획 | Codex |
