# safe-unused 정책 교정 계획

> **Summary**: `safe-unused`가 `invalid`를 잘못 수락하는 정책 매트릭스를 교정한다.
>
> **Project**: GenSMBIOSAuto
> **Version**: 0.1.0
> **Author**: Codex
> **Date**: 2026-08-28
> **Status**: 계획 완료

## Executive Summary

| Perspective | Content |
|---|---|
| **Problem** | `safe-unused`가 Apple이 인식하지 않는 `invalid` 시리얼도 성공으로 반환한다. |
| **Solution** | `safe-unused`를 `purchase-date-unvalidated` 전용으로 좁힌다. |
| **Function/UX Effect** | invalid 후보는 로그에 남고 다음 후보 생성으로 넘어간다. |
| **Core Value** | 정책명과 사용자의 기대 판정이 일치한다. |

## Context Anchor

| Key | Value |
|---|---|
| **WHY** | invalid 후보의 잘못된 성공 반환을 방지한다. |
| **WHO** | 기본 `safe-unused` 정책 사용자 |
| **RISK** | 기존 넓은 의미에 의존한 호출의 결과 수가 줄어든다. |
| **SUCCESS** | invalid 거부, purchase-date-unvalidated 수락, registered 거부, 전체 회귀 통과 |
| **SCOPE** | 정책 매트릭스 → workflow 테스트 → README/기존 문서 → QA |

## 범위와 요구사항

- `AcceptancePolicy.SAFE_UNUSED.accepts(INVALID)`은 `False`여야 한다.
- `AcceptancePolicy.SAFE_UNUSED.accepts(PURCHASE_DATE_UNVALIDATED)`은 `True`여야 한다.
- 기본 workflow는 invalid 후보를 버리고 다음 purchase-date 후보를 선택해야 한다.
- `invalid-only`는 invalid만, `purchase-date`는 purchase-date-unvalidated만 수락하는 기존 계약을 유지한다.
- Apple checker, CAPTCHA, 생성기 및 요청 간격은 변경하지 않는다.

## 영향·위험·검증

| Resource | Consumers | Verification |
|---|---|---|
| `AcceptancePolicy.accepts` | workflow와 라이브러리 호출자 | 전체 상태 매트릭스 단위 테스트 |
| 기본 `safe-unused` | CLI | invalid → purchase-date scripted workflow 테스트 |
| 정책 설명 | README/PRD/design/report | 문구와 표 동기화 검사 |

기존 PRD/design의 “두 미등록 계열 허용”은 실제 사용자 기대와 충돌하는 오래된 가정으로
판정한다. 별도 설계 문서는 생략한다. enum/API는 유지하고 한 분기의 수락 조건만 좁히는
소규모 교정이기 때문이다.

## 완료 기준

- 정책 및 workflow 회귀 테스트 통과
- 전체 unittest와 compileall 통과
- 모든 정책 설명에서 invalid가 safe-unused 수락으로 남지 않음

## Version History

| Version | Date | Changes | Author |
|---|---|---|---|
| 0.1 | 2026-08-28 | 최초 계획 | Codex |
