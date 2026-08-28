# 통합 데스크톱 GUI 설계

> 날짜: 2026-08-28  
> 상태: 설계 완료

## Context Anchor

| Key | Value |
|---|---|
| WHY | 별도 이미지 창 반복을 제거한다. |
| WHO | Windows에서 현재 CLI를 사용하는 사용자 |
| RISK | GUI 스레드 정지, 종료 시 CAPTCHA 대기 deadlock, CLI 회귀 |
| SUCCESS | 단일 창 CAPTCHA, 반응형 작업 스레드, 중단 가능, 결과 복사, 테스트 통과 |
| SCOPE | GUI/bridge → launcher → tests → docs/QA |

## 선택

| Option | 판단 |
|---|---|
| Minimal: CAPTCHA modal만 추가 | 창은 하나지만 설정·결과·로그가 계속 CLI에 분리되어 기각 |
| Clean: 별도 웹 서버/UI | 배포와 보안 표면이 커져 단일 사용자 도구에 과도 |
| Pragmatic: Tkinter workbench + worker | 선택; 표준 라이브러리와 기존 workflow 재사용 |

## Hallmark UI 시스템

`# Hallmark · pre-emit critique: P4 H5 E4 S5 R5 V4`  
`# Hallmark · genre: modern-minimal · macrostructure: Workbench · theme: Cobalt`

- 왼쪽 280px 설정 rail, 오른쪽 유동 작업대, 아래 고정 로그의 비대칭 구조
- cool paper/ink/rule/accent/error/success를 이름 있는 Python token으로만 사용
- 제목은 Segoe UI Variable Display, 본문은 Segoe UI, 데이터는 Consolas
- 44px 수준 입력/버튼, 명시적 label, native focus/keyboard 순서 유지
- 파란색은 실행·포커스·활성 CAPTCHA에만 사용하고 장식 gradient/shadow는 사용하지 않음
- CAPTCHA가 없을 때 empty instruction, 처리 중 busy, 입력 오류, 성공 결과 상태를 같은 영역에서 표현

## 모듈·스레드 계약

```text
Tk main thread
  GenSmbiosAutoApp
    ├─ reads GuiSettings
    ├─ presents CAPTCHA bytes as PhotoImage
    ├─ submits answer to CaptchaBridge
    └─ receives progress/result via root.after

daemon worker
  MacSerialGenerator → AppleSerialChecker(CaptchaBridge) → workflow
                       └─ bridge waits on Event, never touches widgets
```

`CaptchaBridge.solve()`은 pending challenge를 하나만 허용한다. `present(image, submit)`은
UI thread에 예약되고 worker는 event를 기다린다. submit/cancel은 lock 아래 결과를 기록하고
event를 set한다. GUI 중단 예외는 checker가 재시도로 변환하지 않도록 `ConfigurationError`
계열로 전달한다.

## 상태

| State | Start | Stop | CAPTCHA submit | Settings |
|---|---:|---:|---:|---:|
| idle | enabled | disabled | disabled | enabled |
| running | disabled | enabled | challenge 때만 enabled | disabled |
| stopping | disabled | disabled | disabled | disabled |
| success/error/cancelled | enabled | disabled | disabled | enabled |

성공 시 결과 필드와 복사 버튼을 활성화한다. 오류는 status와 로그 양쪽에 구체적으로
표시한다. 창 닫기는 stop event와 bridge cancel을 먼저 호출한 뒤 Tk를 종료한다.

## 테스트

- GuiSettings 숫자/모델 검증
- CaptchaBridge 제출, 정규화, cancel, pending 중복 방지
- 결과 formatter의 전체 SMBIOS 필드
- safe-unused invalid→purchase-date 후보 전환
- Tk `--smoke` 생성/update/destroy
- 전체 CLI/checker/workflow 회귀 및 wheel build
