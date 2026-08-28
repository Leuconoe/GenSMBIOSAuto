# 통합 데스크톱 GUI 계획

> **Summary**: 반복 이미지 창 대신 한 Tkinter 창에서 생성·CAPTCHA·결과를 처리한다.
>
> **Project**: GenSMBIOSAuto
> **Version**: 0.1.0
> **Author**: Codex
> **Date**: 2026-08-28
> **Status**: 계획 완료

## Executive Summary

| Perspective | Content |
|---|---|
| Problem | manual CAPTCHA마다 별도 이미지 뷰어가 열려 반복 작업이 번거롭다. |
| Solution | Tkinter 단일 창에 설정, CAPTCHA 이미지/입력, 진행 로그, 최종 결과를 통합한다. |
| UX Effect | 창 전환 없이 Enter로 CAPTCHA를 제출하고 결과를 한 번에 복사한다. |
| Core Value | 사람 확인을 유지하면서 반복 검증의 조작 비용을 줄인다. |

## Context Anchor

| Key | Value |
|---|---|
| WHY | 별도 이미지 창 반복을 제거한다. |
| WHO | Windows에서 현재 CLI를 사용하는 사용자 |
| RISK | GUI 스레드 정지, 종료 시 CAPTCHA 대기 deadlock, CLI 회귀 |
| SUCCESS | 단일 창 CAPTCHA, 반응형 작업 스레드, 중단 가능, 결과 복사, 테스트 통과 |
| SCOPE | GUI/bridge → launcher → tests → docs/QA |

## 범위

- Tkinter 기반 설정·CAPTCHA·로그·결과 통합 창
- 검증은 worker thread, UI 변경은 Tk main thread에서 수행
- CAPTCHA challenge/answer를 연결하는 thread-safe bridge
- 중단 이벤트로 CAPTCHA 대기와 backoff sleep 해제
- 전용 `GenSMBIOSAutoGUI.bat` 및 packaging entrypoint
- 기존 CLI 유지 및 safe-unused 정책 교정 공유

제외: 외부 AI CAPTCHA 해독, 다중 병렬 조회, 웹 UI, 실행 기록 영구 저장.

## 성공 기준과 검증

| ID | Requirement | Verification |
|---|---|---|
| GUI-01 | 같은 창에서 CAPTCHA 이미지를 갱신하고 Enter로 제출 | bridge/unit + Tk smoke |
| GUI-02 | 네트워크/대기가 main loop를 막지 않음 | worker 구조 review + smoke |
| GUI-03 | 시작 중 설정 잠금, 중단, 오류, 성공 상태 제공 | controller/unit/static review |
| GUI-04 | 최종 SMBIOS 전체를 표시하고 복사 | formatter/unit test |
| GUI-05 | CLI 동작과 패키징 유지 | 전체 unittest/compile/wheel |

## 영향

신규 `gensmbios_auto/gui.py`, `GenSMBIOSAutoGUI.bat`, `tests/test_gui.py`를 추가한다.
`pyproject.toml`, README와 정책 코드는 최소 수정한다. 삭제 파일은 없다. Tkinter는 Python
표준 배포판을 사용하며 CAPTCHA PNG는 메모리에서 `PhotoImage`로 표시한다.

## 구현 순서

1. safe-unused 정책 교정과 회귀 테스트
2. GUI settings/formatter/CAPTCHA bridge
3. Tk workbench view와 worker lifecycle
4. launcher/packaging/docs
5. focused tests → full QA → completion report

## Version History

| Version | Date | Changes | Author |
|---|---|---|---|
| 0.1 | 2026-08-28 | 최초 계획 | Codex |
