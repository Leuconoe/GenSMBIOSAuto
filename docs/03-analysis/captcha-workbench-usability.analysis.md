# CAPTCHA 작업대 가독성 및 입력 Gap 분석

> 날짜: 2026-08-28  
> 판정: PASS  
> Match Rate: **99.3%**

## Success Criteria Evidence

| 기준 | 결과 | 증거 |
|---|:---:|---|
| CAPTCHA 560×300 표시 | 충족 | 실제 Tk 캡처: 이미지 560×300, 라벨 606×312 |
| 상·하단 잘림 없음 | 충족 | 경계 샘플 캡처 `.bkit/runtime/gui-captcha-height-fixed.png` |
| 종횡비 보존 | 충족 | 300×900 입력이 100×300으로 변환되는 테스트 |
| ASCII 영숫자만 입력 | 충족 | 기호/공백/한글/전각 숫자 제거 테스트와 Tk smoke |
| 자동 대문자 | 충족 | `a-1한` → `A1` Tk StringVar smoke |
| 전체 시리얼/중복 표시 | 충족 | formatter 테스트 및 실행별 `_seen_serials` 추적 |
| 기존 기능 회귀 없음 | 충족 | 전체 59 tests, compileall, wheel build |

## Before / After Runtime Observation

| 측정 | 변경 전 | 변경 후 |
|---|---:|---:|
| 기본 창 높이 | 760px | 920px |
| CAPTCHA 최대 높이 | 220px | 300px |
| 300px 샘플의 실제 라벨 높이 | 252px(잘림) | 312px(전체 표시) |
| CAPTCHA 행 최소 높이 | 없음 | 470px |
| 로그 기본 줄 수 | 6 | 4 |

## Scores and Gaps

| Dimension | Score |
|---|---:|
| Structural | 100 |
| Functional | 99 |
| Contract | 100 |
| Runtime | 99 |

`0.15×100 + 0.25×99 + 0.25×100 + 0.35×99 = 99.3`.

- Critical/Important: 없음
- Minor: 최소 창 높이가 820px이므로 이보다 작은 화면에서는 OS가 창 전체를 표시하지 못할
  수 있음. CAPTCHA 300px 가독성을 우선한 명시적 trade-off임.
- CAPTCHA 자동 해독/제출은 제3자 봇 방지 장치 우회이므로 구현 범위에서 제외함.

