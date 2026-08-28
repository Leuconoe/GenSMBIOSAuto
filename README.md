# GenSMBIOSAuto

GenSMBIOS의 `macserial` 생성 결과를 Apple-Serial-Checker 방식으로 확인하고, 선택한
안전 정책을 만족할 때까지 **한 번에 하나씩** 새 SMBIOS 후보를 만드는 CLI입니다.

> Apple Coverage는 공개·안정 API가 아니며 CAPTCHA와 rate limit이 있습니다. 이 도구는
> 이를 우회하지 않습니다. Apple 응답이 바뀌거나 확인할 수 없으면 성공으로 오판하지 않고
> 중단합니다. 생성된 값의 사용 책임은 사용자에게 있습니다.

## 설치

Python 3.10 이상이 필요합니다.

```powershell
python -m pip install -e .
python GenSMBIOS\GenSMBIOS.py
```

두 번째 명령에서 `1. Install/Update MacSerial`을 한 번 실행하세요. 이미 macserial이
있다면 이 단계 대신 실행 시 `--macserial`로 경로를 지정할 수 있습니다.

## 사용

### GUI (권장)

```powershell
.\GenSMBIOSAutoGUI.bat
```

모델과 정책을 선택하고 `검사 시작`을 누르세요. CAPTCHA 이미지는 별도 뷰어가 아니라
같은 창의 작업대에 표시되며 답을 입력한 뒤 Enter로 제출할 수 있습니다. 진행 로그와
최종 SMBIOS도 같은 창에 남고 `전체 결과 복사`로 복사할 수 있습니다. 정책을 만족한
결과는 성공 판정 직후 현재 작업 폴더의 `results/`에 UTF-8 텍스트 파일로 자동 저장되며,
정확한 경로가 상태와 진행 로그에 표시됩니다.

### CLI

```powershell
python -m gensmbios_auto iMac19,1
```

기본 `manual` CAPTCHA 모드에서는 이미지가 로컬 기본 뷰어로 열립니다. 표시된 문자를
터미널에 직접 입력하세요. 임시 이미지는 입력 직후 삭제되며 외부 AI 서비스로 전송되지
않습니다.

기존 로컬 EasyOCR를 명시적으로 사용하려면 추가 의존성을 설치하고 모드를 지정합니다.

```powershell
python -m pip install -e ".[ocr]"
python -m gensmbios_auto iMac19,1 --captcha-mode easyocr
```

EasyOCR는 첫 검사 때 모델을 내려받을 수 있습니다. CPU 모드로 실행하며 관련 PyTorch
양자화 및 `pin_memory` 경고가 콘솔에 반복되지 않도록 제한적으로 처리합니다.

Windows 래퍼도 같습니다.

```powershell
.\GenSMBIOSAuto.bat iMac19,1 --policy invalid-only
```

래퍼는 먼저 자신이 있는 프로젝트 폴더로 이동하므로 다른 현재 경로에서도 절대경로나
상대경로로 호출할 수 있습니다.

기본 후보 수는 무제한이며 정책을 만족할 때까지 반복합니다. `Ctrl+C`로 중단하거나
자동화 환경에서는 상한을 두세요.

```powershell
python -m gensmbios_auto MacPro7,1 --max-candidates 20 --json
python -m gensmbios_auto iMacPro1,1 --macserial C:\tools\macserial.exe
```

모든 옵션은 `python -m gensmbios_auto --help`에서 확인할 수 있습니다.

기본 요청 간격은 다음과 같습니다.

- 탈락한 후보에서 새 후보로 이동: 5초
- 동일 후보의 일시 오류 재검사: 5초 → 10초 → 20초
- OCR/입력 오류 또는 CAPTCHA 불일치 후 다음 CAPTCHA: 3초

`--candidate-delay`, `--retry-delay`, `--captcha-delay`로 각각 변경할 수 있습니다.

## 수락 정책

| 정책 | 수락하는 Apple 응답 | 용도 |
|---|---|---|
| `safe-unused` (기본) | 구매일 미확정 | Apple이 인식하지만 아직 구매일이 확정되지 않은 번호만 허용 |
| `invalid-only` | “valid serial number를 입력” 응답 | Apple이 인식하지 않는 번호만 허용 |
| `purchase-date` | “Sign in to update purchase date” 응답 | `safe-unused`와 같은 엄격 판정의 명시적 별칭 |

등록 또는 보증 정보가 있는 시리얼은 어떤 정책에서도 수락하지 않습니다. 서비스 오류,
rate limit, CAPTCHA 실패는 **같은 후보**로 지수 백오프 재시도합니다. 알려지지 않은 응답은
Apple 페이지 변경 가능성이 있으므로 즉시 fail-closed 중단합니다.

한 검사에서 CAPTCHA 6개를 해결하지 못하면 동일 후보로 검사를 최대
`--checker-retries`회 다시 시작하며, 모두 실패하면 종료 코드 4로 멈춥니다.
이 경우 새 시리얼을 탈락시킨 것이 아니므로 같은 명령을 나중에 다시 실행하세요. 반복 실패
중에는 Apple의 요청 제한이 해제될 시간을 두는 것이 좋습니다.

## 종료 코드

| 코드 | 의미 |
|---:|---|
| 0 | 정책 일치 후보 발견 |
| 2 | 의존성/macserial 설정 오류 |
| 3 | macserial 생성 오류 |
| 4 | Apple 검증을 신뢰할 수 없어 중단 |
| 5 | `--max-candidates` 상한 내 결과 없음 |
| 130 | 사용자 중단 |

## 테스트

테스트는 실제 Apple 서비스에 요청하지 않습니다.

```powershell
python -m unittest discover -v
python -m compileall -q gensmbios_auto tests
```

## 구성과 출처

- `GenSMBIOS/`: CorpNewt의 GenSMBIOS (MIT), macserial 설치 위치와 ROM prefix 사용
- `Apple-Serial-Checker/`: flush의 PyAppleSerialChecker (MIT), Apple token/CAPTCHA/coverage 흐름 기반
- `gensmbios_auto/`: import 가능한 통합 구현
- `docs/`: PRD → Plan → Design → Analysis → QA → Report PDCA 증거

루트 `LICENSE`는 두 원본 저작권 고지를 포함합니다. 원본 디렉터리의 라이선스도 그대로
보존됩니다.

현재 Apple 호환 흐름은 2026-08-28에 확인한 CSRF 세션, `/api/v1/captcha`,
`/api/v1/captchaValidate`, `/coverage` 순서입니다. 과거 checker의
`X-APPLE-AUTH-TOKEN`/`facade` 경로는 현재 사이트와 맞지 않아 새 흐름으로 대체했습니다.
