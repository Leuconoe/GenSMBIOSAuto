# 시리얼 생성·검증 자동화 PRD

> 프로젝트: GenSMBIOSAuto  
> 작성일: 2026-08-28  
> 상태: 완료

## 문제와 사용자

해킨토시 사용자는 GenSMBIOS로 후보 SMBIOS를 만든 뒤 Apple Coverage 서비스에서
시리얼 상태를 수동 확인하고, 원하는 상태가 아니면 전 과정을 반복해야 한다. 대상은
사용할 Mac 모델 식별자를 알고 있으며 명령줄 실행이 가능한 사용자다.

## 사용자 작업

- 한 번의 명령으로 지정 모델의 SMBIOS 후보를 생성한다.
- 각 후보의 시스템 시리얼을 Apple Coverage 서비스로 확인한다.
- 원하는 안전 정책을 만족할 때까지 자동 반복하고 최종 SMBIOS 전체 값을 받는다.
- 네트워크, CAPTCHA, 제한 초과 같은 검증 실패를 시리얼 탈락과 구분한다.

## 범위

### 포함

- 저장소의 GenSMBIOS/macserial 산출물 탐색 및 단일 후보 생성
- Apple-Serial-Checker의 토큰/CAPTCHA/coverage 흐름을 재사용 가능한 모듈로 분리
- `safe-unused`, `invalid-only`, `purchase-date` 수락 정책
- 기본 무제한 후보 반복, 선택적 후보 상한, 지수 백오프와 명확한 종료 코드
- 사람이 읽는 결과와 JSON 결과, Windows/macOS/Linux 실행 진입점
- 네트워크를 모의한 단위·통합 테스트 및 문서

### 제외

- Apple ID 로그인, Apple 서비스 보호 우회, CAPTCHA 우회 기법 개발
- 기존 등록·사용 중인 기기 시리얼을 의도적으로 탐색하거나 기본값으로 수락
- config.plist 자동 수정, GUI, 대량 병렬 조회
- Apple 비공개 API의 안정성 보장

## 정책 정의

`safe-unused`는 Apple이 형식을 인식하지만 구매일이 확정되지 않은
`PURCHASE_DATE_UNVALIDATED`만 수락한다. `INVALID`는 `invalid-only`를 명시한 경우에만
수락한다. 등록·보증 정보가 있는 `REGISTERED`는 항상 거부한다.

## 수락 기준

1. 모델을 입력하면 macserial 출력에서 모델, System Serial, MLB를 파싱하고 UUID와 ROM을 만든다.
2. 생성 직후 같은 후보의 System Serial을 Apple checker로 검증한다.
3. 정책 불일치 후보는 폐기하고 새 후보를 생성하며, 일치할 때까지 반복한다.
4. 기본 후보 상한은 없고 사용자가 `Ctrl+C`로 안전하게 중단할 수 있으며, 테스트/자동화를 위한 상한을 제공한다.
5. CAPTCHA·rate limit·네트워크 오류는 새 후보 생성의 근거가 되지 않으며 같은 후보를 백오프로 재시도한다.
6. 최종 출력에 ProductName, SystemSerialNumber, MLB, SystemUUID, ROM, 판정, 시도 횟수가 포함된다.
7. 외부 네트워크 없이 모든 결정 분기와 반복 제어를 자동 테스트할 수 있다.
8. 설치, 실행, 정책 의미, 제한 사항과 라이선스 출처가 README에 설명된다.

## 위험과 가정

- Apple의 비공개 웹 흐름과 문구는 예고 없이 바뀔 수 있다. 알 수 없는 응답은 fail-closed 처리한다.
- OCR은 오인식할 수 있다. 낮은 신뢰도 결과를 거부하고 CAPTCHA 재시도 횟수를 제한한다.
- 무제한 후보 반복은 요청 폭주가 될 수 있다. 순차 실행, 후보 간 지연, 서비스 오류 중단을 적용한다.
- `macserial`은 GenSMBIOS에서 설치되어 있거나 사용자가 경로를 제공한다고 가정한다.

## 열린 질문 처리

“유효”의 의미는 구현을 바꾸는 질문이므로 단일 해석 대신 명시적 정책으로 노출한다.
기본값은 기존 기기 시리얼 사용 위험을 줄이는 `safe-unused`이며 README에 의미를 경고한다.
