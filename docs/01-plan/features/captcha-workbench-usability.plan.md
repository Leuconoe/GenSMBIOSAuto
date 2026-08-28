# CAPTCHA 작업대 가독성 및 입력 정규화 계획

> **Summary**: CAPTCHA 표시 높이를 넓히고 입력을 영문·숫자 대문자로 즉시 정규화한다.
>
> **Project**: GenSMBIOSAuto 0.1.0  
> **Date**: 2026-08-28  
> **Status**: Implementation active

## Executive Summary

| Perspective | Content |
|---|---|
| Problem | CAPTCHA 영역이 압축되어 이미지가 잘리고 입력에 소문자·기호가 남는다. |
| Solution | 창/작업대의 세로 공간과 이미지 한도를 늘리고 StringVar 정규화를 연결한다. |
| Function/UX Effect | CAPTCHA 전체를 더 크게 보고 영문·숫자를 자동 대문자로 입력한다. |
| Core Value | 사람 확인 단계의 오독과 입력 실수를 줄인다. |

## Context Anchor

| Key | Value |
|---|---|
| WHY | CAPTCHA 이미지 잘림과 잘못된 문자 입력을 방지한다. |
| WHO | 단일 창 GUI에서 CAPTCHA를 직접 입력하는 사용자 |
| RISK | 작은 화면에서 다른 패널 압축, 입력 trace 재진입 |
| SUCCESS | 300px 이미지 높이, CAPTCHA 행 최소 높이, 종횡비 보존, ASCII 영숫자/대문자 정규화, 회귀 통과 |
| SCOPE | Tk layout/image constants/input binding → focused/full tests → QA |

## Scope and Requirements

- 기본 창 높이 920px, 최소 높이 800px로 조정한다.
- CAPTCHA 표시 최대 크기를 560×300px로 늘린다.
- CAPTCHA 행에 입력 행을 포함한 470px 최소 높이를 보장하고 공간 비율을 4:2로 조정한다.
- 입력 및 붙여넣기의 ASCII 영문·숫자만 유지하고 즉시 대문자로 바꾼다.
- 기존 제출 길이 검증, worker/bridge, 자동 저장, CLI 동작은 유지한다.
- GUI 로그는 후보 시리얼 전체를 표시하고 같은 실행의 중복 후보를 표시한다.
- 300px 세로 한도/종횡비 및 정규화 단위 테스트, Tk smoke, 전체 회귀를 통과한다.

### Out of Scope

- CAPTCHA AI/OCR 자동 해독 및 자동 제출(서비스의 봇 방지 보호 장치 우회)

PM은 관찰된 UI 결함과 원하는 동작이 명확하여 생략한다. 기존 Tk workbench 구조와
스레드 계약을 바꾸지 않는 상수·입력 바인딩 수정이므로 별도 Design 문서도 생략한다.
