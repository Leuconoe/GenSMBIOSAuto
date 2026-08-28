# CAPTCHA 작업대 가독성 및 입력 완료 보고서

> **Status**: Complete  
> **Project**: GenSMBIOSAuto 0.1.0  
> **Completion Date**: 2026-08-28  
> **Final Match Rate**: 99.3%

## Executive Summary

CAPTCHA 작업대의 기본 창 높이를 920px로, 이미지 한도를 560×300px로 늘리고 행에
470px을 보장했다. 실제 캡처에서 기존 252px 라벨 때문에 잘리던 300px 샘플이 312px
라벨 안에 완전히 표시됐다. 입력은 영문·숫자만 남기고 즉시 대문자로 바뀐다. GUI 후보
로그에는 전체 시리얼을 표시하며 같은 실행에서 반복되면 `중복 후보`를 덧붙인다.

## Success Criteria

| Criteria | Status | Evidence |
|---|:---:|---|
| 300px CAPTCHA 전체 표시 | Met | 실제 Tk 캡처/실측 |
| 종횡비 보존 | Met | tall image unit test |
| 영숫자 전용·자동 대문자 | Met | unit + Tk smoke |
| 전체 시리얼 및 중복 식별 | Met | formatter test |
| 기존 자동 저장/CLI/검증 유지 | Met | 59/59 regression |

## Changed Files

- `gensmbios_auto/gui.py`: viewport/창/로그 높이, 입력 정규화, 전체 시리얼·중복 로그
- `tests/test_gui.py`: 세로 이미지, 입력 정규화, 전체 시리얼 테스트
- Plan/Analysis/QA/Report 및 PDCA 상태

## Verification and Limitations

- 전체 59 tests, compileall, Tk smoke, wheel build 통과
- 시각 증거: `.bkit/runtime/gui-captcha-height-fixed.png`
- 820px 미만 화면에서는 창이 화면보다 높을 수 있음
- CAPTCHA AI/OCR 자동 해독 및 자동 제출은 Apple의 봇 방지 보호 장치 우회이므로 제외
- GUI 로그는 전체 시리얼을 포함하므로 화면 공유 시 주의; CLI 마스킹은 유지

