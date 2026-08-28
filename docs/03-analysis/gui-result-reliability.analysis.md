# GUI 결과 신뢰성 Gap 분석

> 날짜: 2026-08-28  
> 판정: PASS  
> 최종 Match Rate: **98.8%**

## 전략·구조 일치

| 기준 | 결과 | 증거 |
|---|:---:|---|
| PNG/JPEG CAPTCHA 디코딩 | 충족 | `prepare_captcha_image`, 포맷별 단위 테스트 |
| 손상·과대 이미지 fail-closed | 충족 | 4096 한계, Pillow bomb 변환 테스트 |
| 성공 즉시 원자적 저장 | 충족 | worker가 UI callback 게시 전에 `save_gui_result` 호출 |
| 덮어쓰기 방지 | 충족 | 마이크로초 파일명 및 충돌 순번, 중복 저장 테스트 |
| 저장 실패 시 결과 유지 | 충족 | 성공 UI callback에 결과와 `save_error`를 함께 전달하는 테스트 |
| 패키지/문서 계약 | 충족 | wheel에 `pillow<13,>=10`, README와 `.gitignore` 반영 |

기존 Tk main-thread/worker/UI queue 경계와 CLI 계약은 유지되었다. 외부 AI CAPTCHA
우회, CLI 자동 저장, 저장 폴더 UI는 계획대로 범위 밖이다.

## Data-flow 추적

```text
Apple CAPTCHA bytes → prepare_captcha_image → ImageTk.PhotoImage → GUI viewport
workflow success → save_gui_result → temp write + flush/fsync → os.replace → results/*.txt
                                               └ failure → success result + save warning UI
```

파일명 모델 부분은 허용 문자만 남기며 출력 디렉터리는 앱이 정한 현재 작업 폴더의
`results/`이다. 외부 입력이 임의 경로를 선택하지 않으므로 path traversal 경계가 없다.
결과 파일은 SMBIOS 식별자를 평문으로 포함하므로 사용자가 일반 파일과 동일하게 보호해야
하지만, 이는 로컬 저장이라는 명시적 기능의 필수 데이터이며 저장소에서는 제외된다.

## 점수

| Dimension | Score | 근거 |
|---|---:|---|
| Structural | 100 | 계획한 GUI helper/dependency/test/docs가 모두 존재 |
| Functional | 98 | 성공·실패·손상·대형·충돌 경로 구현 및 테스트 |
| Contract | 100 | worker→filesystem→UI 및 wheel dependency 일치 |
| Runtime | 98 | 56 tests, compile, Tk smoke, wheel 성공; live Apple은 미실행 |

Runtime 공식: `0.15×100 + 0.25×98 + 0.25×100 + 0.35×98 = 98.8`.

## Gaps

- Critical: 없음
- Important: 없음
- Minor: 실제 Apple CAPTCHA의 현시점 샘플을 이용한 live 시각 검증은 rate-limit 보호를
  위해 수행하지 않음. Pillow의 일반 포맷 디코딩과 Tk JPEG smoke로 문제 경계를 검증함.

