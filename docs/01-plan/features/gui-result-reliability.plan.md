# GUI CAPTCHA 표시 및 결과 자동 저장 계획

> **Summary**: CAPTCHA 이미지 형식 차이를 흡수하고 성공 결과를 즉시 영구 저장한다.
>
> **Project**: GenSMBIOSAuto 0.1.0  
> **Date**: 2026-08-28  
> **Status**: Implementation active

## Executive Summary

| Perspective | Content |
|---|---|
| Problem | Tk가 Apple CAPTCHA 바이트를 직접 인식하지 못하며 성공 결과가 GUI 종료 전에 보존되지 않는다. |
| Solution | Pillow 디코딩 어댑터와 원자적 UTF-8 결과 저장 함수를 GUI 경계에 추가한다. |
| Function/UX Effect | CAPTCHA가 같은 창에 안정적으로 표시되고 성공 즉시 저장 경로가 안내된다. |
| Core Value | 수동 복사나 재실행으로 결과를 잃지 않는 신뢰 가능한 단일 창 작업 흐름 |

## Context Anchor

| Key | Value |
|---|---|
| WHY | CAPTCHA 표시 실패와 성공 결과 유실 가능성을 제거한다. |
| WHO | Windows GUI로 SMBIOS를 생성·검증하는 사용자 |
| RISK | 손상/과대 이미지 메모리 사용, 저장 충돌 또는 권한 오류 |
| SUCCESS | PNG/JPEG 디코딩, 잘못된 이미지 fail-closed, 성공 즉시 고유 파일 저장, GUI/CLI 회귀 없음 |
| SCOPE | GUI helper/worker → dependencies → tests → docs/QA |

## Scope

### In Scope

- Pillow로 CAPTCHA 형식을 자동 판별하고 안전한 크기의 Tk 이미지로 변환
- 성공 결과를 현재 작업 폴더의 `results/` 아래 고유한 UTF-8 텍스트 파일로 원자적 저장
- 저장 성공 경로와 저장 실패를 GUI 상태·로그에 표시
- 단위 테스트, 전체 회귀, Tk smoke, wheel build

### Out of Scope

- CAPTCHA 우회 또는 외부 AI 자동 풀이
- 결과 암호화, 클라우드 동기화, 저장 폴더 설정 UI
- CLI 출력의 자동 저장 동작 변경

## Requirements and Success Criteria

| ID | Requirement | Verification |
|---|---|---|
| FR-01 | PNG와 JPEG CAPTCHA를 디코딩하여 최대 560×220 범위로 준비한다. | 포맷별 단위 테스트 |
| FR-02 | 식별 불가능한 이미지에는 사용자용 오류를 반환한다. | 손상 바이트 단위 테스트 |
| FR-03 | 성공 반환 직후 결과 전문을 고유 파일에 저장한다. | 임시 폴더 저장/내용/중복 테스트 |
| FR-04 | 저장 실패가 성공 SMBIOS 화면 표시와 복사를 막지 않는다. | GUI 완료 경계 코드 검토와 테스트 |
| NFR-01 | 4096×4096을 넘는 외부 이미지는 디코딩 전에 거부한다. | 크기 제한 테스트 |
| NFR-02 | 기존 CLI와 GUI 스레드 계약을 변경하지 않는다. | 전체 테스트와 smoke |

## Risks and Mitigation

| Risk | Mitigation |
|---|---|
| Pillow 미설치 | GUI 기본 런타임 의존성으로 명시 |
| 프로세스 종료 중 부분 파일 | 같은 디렉터리 임시 파일을 flush/fsync 후 `os.replace` |
| 파일명 충돌 | 마이크로초 타임스탬프와 충돌 시 순번 추가 |
| 저장 권한 오류 | 화면 결과를 유지하고 상태·로그에 오류 표시 |

## Architecture Decision

기존 `GenSmbiosAutoApp` 및 worker/UI queue 경계를 유지하는 최소 변경을 선택한다. 별도
저장 서비스나 설정 화면은 이 단일 사용자 도구에 비해 범위가 크므로 제외한다. 이미지와
저장 로직은 GUI와 독립적으로 단위 테스트 가능한 모듈 함수로 둔다. PM은 관찰된 결함과
원하는 결과가 명확하여 생략하며, 기존 GUI 설계의 경계를 그대로 사용하므로 별도 Design
문서도 생략한다.

