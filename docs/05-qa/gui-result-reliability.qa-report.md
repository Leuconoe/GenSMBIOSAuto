# QA Report: GUI CAPTCHA 표시 및 결과 자동 저장

> **Date**: 2026-08-28  
> **Verdict**: PASS  
> **Pass Rate**: 100% (실행한 프로젝트 검사)  
> **Critical Issues**: 0

## Test Summary

| Level | Type | Status | Evidence |
|---|---|:---:|---|
| L1 | Unit/static/build | PASS | 56/56 unittest, compileall, wheel build |
| L2 | Checker contract | PASS | mock HTTP 계약 및 fail-closed 회귀 테스트 |
| L3 | Desktop journey | PASS | Tk JPEG image smoke, GUI/CLI wrapper tests |
| L4 | UX/resilience | PASS | 확대, 손상/과대 이미지, 저장 충돌·권한 오류 경로 |
| L5 | Data flow/release | PASS | 원자적 write/replace, wheel metadata, `results/` VCS 제외 |

## Commands and Actual Results

- `python -m unittest tests.test_gui -v` → 13 passed
- `python -m unittest discover -v` → 56 passed
- `python -m compileall -q gensmbios_auto tests` → passed
- `python -m gensmbios_auto.gui --smoke` → `gensmbios-auto-gui smoke ok`
- `python -m pip wheel . --no-deps --no-build-isolation --wheel-dir .bkit/runtime/dist` → passed
- wheel metadata → requests, Pillow, optional EasyOCR 명시 및 `gui.py` 포함

## Failed / Skipped / Environment Notes

- 프로젝트 테스트 실패: 없음
- 실제 Apple live 호출: SKIP — 공개 안정 API가 아니고 CAPTCHA/rate-limit을 소비하며,
  이번 결함은 이미지 디코딩/로컬 저장 경계에서 결정적으로 재현 가능함
- Ruff/Bandit: SKIP — 현재 Python 환경에 설치되지 않음
- `python -m build --wheel`: SKIP — `build.__main__` 미설치. 동등한 `pip wheel` 성공
- `python -m pip check`: 기존 환경의 `huggingface-hub 1.17.0`과 `typer 0.26.3`
  충돌을 보고함. 본 wheel의 requests/Pillow는 각각 2.34.2/12.3.0으로 요구 범위 충족
- Chrome MCP: 해당 없음 — 웹 UI가 아닌 Tk 데스크톱 앱

## Data Integrity and Security

- 성공 저장은 UI 완료 callback 예약 전에 실행된다.
- 같은 디렉터리 임시 파일을 flush/fsync한 뒤 `os.replace`하여 부분 결과 노출을 줄인다.
- 동일 타임스탬프가 이미 존재하면 순번을 붙여 기존 결과를 덮어쓰지 않는다.
- 저장 권한 오류는 성공 SMBIOS를 폐기하지 않고 화면/복사 상태와 경고로 전달한다.
- 결과 파일은 의도적으로 전체 SMBIOS를 포함하므로 공유·백업 시 사용자가 보호해야 한다.

