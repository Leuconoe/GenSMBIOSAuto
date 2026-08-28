# GUI CAPTCHA 표시 및 결과 자동 저장 완료 보고서

> **Status**: Complete  
> **Project**: GenSMBIOSAuto 0.1.0  
> **Completion Date**: 2026-08-28  
> **Final Match Rate**: 98.8%

## Executive Summary

| Perspective | Result |
|---|---|
| Problem | Tk의 제한된 이미지 인식 때문에 CAPTCHA가 표시되지 않고 성공 결과도 수동 복사에 의존했다. |
| Solution | Pillow 디코딩/크기 제한과 worker 단계 원자적 결과 저장을 추가했다. |
| UX Effect | CAPTCHA를 같은 창에서 표시하며 성공 즉시 `results/` 파일과 정확한 경로를 제공한다. |
| Core Value | 검증에 성공한 SMBIOS가 창 종료나 저장 실수로 사라지지 않는다. |

## Success Criteria

| # | Criteria | Status | Evidence |
|---:|---|:---:|---|
| 1 | PNG/JPEG CAPTCHA를 Tk에 표시 | Met | 포맷 테스트, Tk JPEG smoke |
| 2 | 손상·과대 이미지를 fail-closed 처리 | Met | 오류/4096/bomb 테스트 |
| 3 | 성공 즉시 고유 파일 원자 저장 | Met | worker 순서 및 충돌 테스트 |
| 4 | 저장 실패에도 성공 결과 유지 | Met | PermissionError callback 테스트 |
| 5 | 회귀·smoke·package build | Met | 56 tests, compile, smoke, wheel |

Success rate: **5/5 (100%)**. PDCA repair iteration은 대형 이미지 예외 경계 보완 1회이며
Critical/Important 잔여 이슈는 없다.

## Changed Files

- `gensmbios_auto/gui.py`: Pillow 디코더, 제한/확대, 원자적 저장, 성공/저장 오류 UI
- `tests/test_gui.py`: 이미지·저장·worker 순서·실패 복구 테스트
- `pyproject.toml`, `requirements.txt`: Pillow 기본 의존성
- `README.md`, `.gitignore`: 자동 저장 위치 안내와 결과 파일 VCS 제외
- Plan/Analysis/QA/Report 문서 및 PDCA 상태

## Verification

- GUI focused: 13/13 passed
- Full regression: 56/56 passed
- Compileall: passed
- Tk smoke with generated JPEG: passed
- Wheel build and metadata inspection: passed
- Live Apple request: skipped to avoid unnecessary CAPTCHA/rate-limit use
- Ruff/Bandit: unavailable; skipped
- Global `pip check`: unrelated Hugging Face/Typer conflict remains in the user's environment

## Decisions and Limitations

자동 저장은 CLI 동작을 바꾸지 않고 GUI 성공에만 적용했다. Windows launcher가 프로젝트
폴더로 이동하므로 기본 실행에서는 프로젝트의 `results/`에 저장된다. 저장 폴더 선택 UI,
암호화, 외부 AI CAPTCHA 풀이는 이번 범위에 포함하지 않았다. 저장 파일에는 전체 SMBIOS가
들어 있으므로 일반 민감 구성 파일처럼 취급해야 한다.

권장 다음 동작은 `GenSMBIOSAutoGUI.bat`로 실제 검사를 한 번 실행하고 완료 상태의 저장
경로와 생성된 UTF-8 파일을 확인하는 것이다.

