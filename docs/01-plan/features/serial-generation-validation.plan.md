# 시리얼 생성·검증 자동화 계획

> **Summary**: GenSMBIOS 후보 생성과 Apple 상태 확인을 안전한 반복 워크플로로 통합한다.
>
> **Project**: GenSMBIOSAuto
> **Version**: 0.1.0
> **Author**: Codex
> **Date**: 2026-08-28
> **Status**: 완료

## Executive Summary

| Perspective | Content |
|---|---|
| **Problem** | 생성, 복사, 웹 검증, 재생성을 사용자가 수동 반복해야 한다. |
| **Solution** | macserial 어댑터, Apple 검사기, 정책 기반 반복기를 독립 모듈로 구성한 CLI를 제공한다. |
| **Function/UX Effect** | 모델과 정책을 한 번 입력하면 성공 후보의 전체 SMBIOS가 출력된다. |
| **Core Value** | 실수와 반복 작업을 줄이면서 서비스 오류를 잘못된 유효 판정으로 취급하지 않는다. |

## Context Anchor

| Key | Value |
|---|---|
| **WHY** | GenSMBIOS 생성과 Apple 확인의 수동 반복을 제거한다. |
| **WHO** | 사용할 Mac 모델 식별자를 아는 해킨토시 CLI 사용자 |
| **RISK** | 비공개 Apple 흐름·OCR 변경이 거짓 판정을 만들 수 있다. |
| **SUCCESS** | 정책 일치까지 반복, 오류 fail-closed, 전 분기 자동 테스트, 사용 문서 완비 |
| **SCOPE** | 생성 어댑터 → 검사기 → 정책 반복기 → CLI/문서 → QA |

## 1. 개요

두 원본 프로젝트는 각각 대화형 생성기와 Excel 일괄 검사기다. 직접 결합하면 import 시
프롬프트와 EasyOCR 초기화가 발생하므로, 핵심 동작을 작은 라이브러리 경계로 재구성한다.

관련 문서: `docs/00-pm/serial-generation-validation.prd.md`, `GenSMBIOS/README.md`,
`GenSMBIOS/GenSMBIOS.py`, `Apple-Serial-Checker/PyAppleSerialChecker.py`.

## 2. 범위

### 포함

- [x] macserial 경로 탐색·실행·출력 파싱
- [x] Apple 인증 토큰, 이미지 CAPTCHA OCR, 응답 분류
- [x] 정책 기반 순차 반복과 오류 재시도
- [x] argparse CLI, JSON 출력, 실행 래퍼
- [x] 테스트, README, PDCA 증거

### 제외

- GUI, plist 수정, 병렬/대량 조회, Apple ID 로그인, 보호장치 우회

## 3. 요구사항

| ID | 요구사항 | 우선순위 | 검증 |
|---|---|---:|---|
| FR-01 | 지정 모델의 단일 SMBIOS 후보 생성 | 높음 | 가짜 macserial 프로세스 테스트 |
| FR-02 | Apple 응답을 enum 상태로 분류 | 높음 | 응답 fixture 단위 테스트 |
| FR-03 | CAPTCHA를 OCR하고 coverage 요청 수행 | 높음 | HTTP/OCR fake 계약 테스트 |
| FR-04 | 수락 정책 일치까지 후보 생성 반복 | 높음 | scripted generator/checker 통합 테스트 |
| FR-05 | transient 실패는 동일 후보 재시도 | 높음 | 호출 순서·횟수 검증 |
| FR-06 | 무제한 기본과 선택적 후보 상한 | 높음 | CLI/워크플로 테스트 |
| FR-07 | 성공 값과 판정/횟수 출력 | 중간 | CLI 캡처 테스트 |

### 비기능 요구사항

| 범주 | 기준 | 측정 |
|---|---|---|
| 안전성 | 알 수 없는/서비스 오류를 수락하지 않음 | 분류·워크플로 테스트 |
| 부하 | 순차 요청, 후보 간 기본 5초 지연, CAPTCHA 3초 지연, 지수 백오프 | 설정 및 fake clock 테스트 |
| 이식성 | Python 3.10+, Windows/macOS/Linux 경로 탐색 | 정적 검사 및 경로 테스트 |
| 테스트성 | 네트워크/OCR/subprocess/시간 의존성 주입 | unittest 전체 실행 |
| 유지보수 | vendor 코드를 직접 수정하지 않음 | 변경 파일 감사 |

## 4. 성공 기준

- [x] FR-01~07 구현 및 테스트 통과
- [x] `python -m unittest discover -v` 통과
- [x] `python -m compileall` 통과
- [x] `--help` 및 모의 end-to-end 실행 확인
- [x] README와 라이선스 고지 완료
- [x] 정적/기능/계약/런타임 일치율 90% 이상, Critical 0건

## 5. 위험과 완화

| 위험 | 영향 | 가능성 | 완화 |
|---|---:|---:|---|
| Apple HTML/API 변경 | 높음 | 높음 | 중앙 분류기, unknown fail-closed, 진단 메시지 |
| OCR 오인식 | 높음 | 중간 | 신뢰도 임계값, 정규화, 제한 재시도 |
| rate limit | 중간 | 높음 | 직렬화, 지수 백오프, Retry-After 지원 |
| 기존 기기 시리얼 수락 | 높음 | 낮음 | REGISTERED 영구 거부, 안전 정책만 제공 |
| 무한 반복 | 중간 | 중간 | Ctrl+C, `--max-candidates`, 진행 로그 |

## 6. 영향 분석

| 리소스 | 현재 소비자 | 변경 영향 |
|---|---|---|
| `GenSMBIOS/Scripts/macserial*` | GenSMBIOS UI | 읽기/실행만 하므로 기존 동작 무변경 |
| `GenSMBIOS/Scripts/prefix.json` | GenSMBIOS ROM 생성 | 읽기만 하며 기존 동작 무변경 |
| Apple checker 알고리즘 | 독립 Excel 스크립트 | 원본은 보존하고 새 모듈에서 재구성 |

## 7. 아키텍처 고려사항

Starter 수준 Python 패키지로 선택한다. CLI와 외부 시스템 어댑터 사이에 도메인 타입과
워크플로를 두며, 모든 외부 효과는 주입 가능하게 한다. 테스트는 표준 `unittest`를 사용한다.

## 8. 구현 순서와 검증

1. 모델/상태/정책 타입과 예외
2. macserial 생성 어댑터 및 parser
3. Apple checker, OCR lazy loader, 응답 classifier
4. 동일 후보 transient 재시도와 정책 반복기
5. CLI, 진입점, 패키징, README
6. 단위/통합 테스트와 정적 검사
7. gap analysis → 결함 수정 → QA/report

## 9. 의존성과 결정

- 런타임: `requests`, `easyocr`; EasyOCR는 실제 검사 시에만 import/모델 로드한다.
- macserial은 `--macserial` 또는 GenSMBIOS 표준 경로에서 찾는다.
- OCR/Apple 웹 접근 없이도 설치 확인과 테스트가 가능해야 한다.
- 원본 두 프로젝트의 MIT 저작권 고지를 루트 LICENSE에 유지한다.

## Version History

| Version | Date | Changes | Author |
|---|---|---|---|
| 0.1 | 2026-08-28 | 최초 계획 | Codex |
