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
정확한 경로가 상태와 진행 로그에 표시됩니다. 각 설정 항목의 설명은 마우스를 올리면 툴팁으로
표시됩니다(수락 정책은 선택한 값에 맞는 설명).

### CLI

```powershell
python -m gensmbios_auto iMac19,1
```

기본 `manual` CAPTCHA 모드에서는 이미지가 로컬 기본 뷰어로 열립니다. 표시된 문자를
터미널에 직접 입력하세요. 임시 이미지는 입력 직후 삭제되며 외부 AI 서비스로 전송되지
않습니다.

### CAPTCHA 자동 인식 (GUI · CLI 공통)

모든 자동 인식은 **로컬에서만** 동작하며 이미지를 외부 서비스로 보내지 않습니다.
자동 인식이 실패하거나 신뢰도가 낮으면 GUI는 이유를 로그에 남기고 수동 입력으로
전환하고, CLI는 다음 CAPTCHA를 다시 요청합니다(최대 6회).

| 모드 | 설명 |
|---|---|
| `manual` (기본) | 사람이 이미지를 보고 직접 입력 |
| `local-llm` | Ollama · LM Studio · Unsloth Studio 등 OpenAI 호환 로컬 비전 모델 |

> 범용 OCR(EasyOCR)과 CAPTCHA 특화 OCR(ddddocr)은 합성 CAPTCHA 기준 전체 일치율이
> 각각 17%, 45%에 그쳐 제거했습니다. 로컬 OCR을 원하면 이전 커밋 이력을 참고하세요.

#### 로컬 LLM (Ollama · LM Studio · Unsloth Studio)

`POST {Base URL}/chat/completions` 형태의 OpenAI 호환 API를 쓰는 서버라면 모두 사용할
수 있습니다. **이미지 입력을 지원하는 비전 모델**을 서버에 먼저 내려받아 두세요.

| 서버 | Base URL | 비전 모델 예 |
|---|---|---|
| Ollama | `http://localhost:11434/v1` | `qwen2.5vl`, `llama3.2-vision`, `gemma3`, `minicpm-v` |
| LM Studio | `http://localhost:1234/v1` | 로드한 비전 모델의 식별자 (Developer 탭에 표시) |
| Unsloth Studio | `http://127.0.0.1:8888/v1` (API 키 필요 · 앱 설정에서 발급) | 로드한 모델 alias (예: `unsloth/Qwen2.5-VL-7B-Instruct-GGUF`) |

```powershell
ollama pull qwen2.5vl
python -m gensmbios_auto iMac19,1 --captcha-mode local-llm --llm-url http://localhost:11434/v1 --llm-model qwen2.5vl
python -m gensmbios_auto iMac19,1 --captcha-mode local-llm --llm-url http://localhost:1234/v1 --llm-model <lmstudio-model-id>
```

GUI에서는 `실행 설정 → CAPTCHA 해결`에서 `로컬 LLM`을 고르면 서버 프리셋(Ollama /
LM Studio / Unsloth Studio / 직접 입력), Base URL, 모델, 선택적 API 키 입력란이
활성화됩니다. 프리셋을 고르면 Base URL이 자동으로 채워지고, 실행 설정 패널은 창이
작을 때 마우스 휠로 스크롤할 수 있습니다. API 키는 저장되지 않으며 `LOCAL_LLM_API_KEY` 환경 변수로 미리 채워집니다.
서버 연결 실패, 모델 없음(404), 이미지 미지원(400)은 설정 오류로 보고 검사를 중단합니다.
소형 비전 모델은 CAPTCHA를 거절하거나 오독할 수 있으며, 그 경우 수동 입력으로 넘어갑니다.

완전 무인 실행을 원하면 GUI의 `무인 모드`를
켜거나 CLI에 `--unattended`를 주세요. 자동 인식이 실패하면 사람에게 묻지 않고 다음
CAPTCHA를 요청합니다. 한 세션에서 CAPTCHA 3회(`--captcha-attempts`)를 모두 실패하면
**같은 시리얼**을 새 세션으로 다시 검사하고(`--checker-retries`, 기본 3회, 30→60→120초
백오프로 Apple 쿨다운 회피), 그래도 실패하면 중단(종료 코드 4)하지 않고 **180초 대기 후**
다음 후보로 넘어갑니다. rate limit·서비스 오류(`CAPTCHA 요청이 거부되었습니다 (HTTP 4xx)`
포함)도 무인 모드에서는 같은 규칙으로 처리되어 실행이 멈추지 않습니다. 알려지지 않은
Apple 응답(UNKNOWN)만은 안전을 위해 여전히 중단합니다.

로컬 LLM에 보내는 CAPTCHA는 폭 480px 이상으로 확대(LANCZOS)한 뒤 전송합니다. Apple의
원본은 약 160×70px로, 이 크기에서는 7B급 비전 모델이 글자를 빠뜨리거나(예: `4DMXV`→`4mXv`)
혼동(`Y`→`i`)하지만 3배 확대 후에는 정확히 읽는 것을 실제 이미지로 확인했습니다. Apple
CAPTCHA는 대소문자를 구분하지 않습니다(소문자 답 `4amyz`가 통과함을 확인).

오독을 눈으로 확인하려면 GUI의 `CAPTCHA 이미지 저장` 또는 CLI `--save-captchas [DIR]`를
켜세요. `results/captcha/<시각>_<제출한 답>_<pass|rejected|skipped>.png`로 저장됩니다.
진행 로그는 `로그 지우기` 버튼으로 비울 수 있습니다.

진행 로그에는 CAPTCHA 수신, 인식된 답·신뢰도·소요 시간, 제출 결과(통과 / 거부 사유와
Apple 오류 토큰), coverage 조회 결과가 단계별로 남습니다.

> 클라우드 LLM(OpenRouter 비전 모델, Codex CLI)은 검토 후 제외했습니다. 무료 비전
> 모델은 대부분 이미지 입력을 지원하지 않거나 요청 제한이 낮고, Codex CLI는 CAPTCHA
> 해독 요청을 정책상 거절합니다.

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

- 탈락한 후보에서 새 후보로 이동: 10초
- 동일 후보 재검사(CAPTCHA 실패·rate limit·서비스 오류): 30초 → 60초 → 120초 (최대 180초)
- 인식/입력 오류 또는 CAPTCHA 불일치 후 다음 CAPTCHA: 5초 → 10초 → 15초 … (시도마다 증가, 최대 60초)
- **CAPTCHA 수신 후 답 제출까지 최소 8초** (`--min-solve-time`, GUI `제출 전`): Apple은 약 6초
  이내의 제출을 자동화로 판정해 답이 맞아도 `CAPTCHA_IMAGE_NOT_MATCH`로 거부합니다
  (실측: 5초 이하 0/9 통과, 7초 이상 9/12 통과 — 나머지 실패는 LLM 오독). 사람이 직접
  입력할 때는 보통 이 시간을 자연히 넘기므로 체감 변화가 없습니다.

즉 한 세션에서 CAPTCHA 3회를 모두 실패하면 30초 뒤 같은 후보를 다시 검사하고(백오프
30→60→120초), 다음 후보로 넘어갈 때 10초를 더 기다립니다. Apple의 요청 제한은 IP 기준이므로 간격을
더 줄이면 `rate-limited`·`CAPTCHA_SESSION_BLOCKED` 응답이 늘어납니다.

`--candidate-delay`, `--retry-delay`, `--captcha-delay`로 각각 변경할 수 있습니다.

### IP 차단 예방과 복구

Apple은 짧은 시간에 요청이 몰리면 `checkcoverage.apple.com` 전체를 해당 IP에 대해
**HTTP 403**으로 막습니다(다른 Apple 호스트는 정상, 몇 시간 뒤 해제). 이를 막기 위해
checker는 항상 다음을 강제합니다.

- Apple 요청 사이 최소 2초 간격 (세션 시작·CAPTCHA·제출·coverage 모두 포함)
- **10분당 CAPTCHA 요청 8회** (`--captcha-budget`). 초과하면 로그에 `요청 간격 조절`을 남기고 대기

그래도 `blocked`(403)나 `rate-limited`(429)가 오면 후보나 재시도 횟수를 소모하지 않고
**5 → 10 → 20 → 30분** 대기 후 같은 후보를 다시 검사합니다. 수동 모드는 연속 3회 차단이면
안내와 함께 중단하고, 무인 모드는 차단이 풀릴 때까지 계속 대기합니다. 차단 중에는 다른
도구나 브라우저로도 같은 IP에서 CheckCoverage를 호출하지 마세요.

## 수락 정책

| 정책 | 수락하는 Apple 응답 | 용도 |
|---|---|---|
| `safe-unused` (기본) | 구매일 미확정 | Apple이 인식하지만 아직 구매일이 확정되지 않은 번호만 허용 |
| `invalid-only` | “valid serial number를 입력” 응답 | Apple이 인식하지 않는 번호만 허용 |
| `purchase-date` | “Sign in to update purchase date” 응답 | `safe-unused`와 같은 엄격 판정의 명시적 별칭 |

등록 또는 보증 정보가 있는 시리얼은 어떤 정책에서도 수락하지 않습니다. 서비스 오류,
rate limit, CAPTCHA 실패는 **같은 후보**로 지수 백오프 재시도합니다. 알려지지 않은 응답은
Apple 페이지 변경 가능성이 있으므로 즉시 fail-closed 중단합니다.

한 검사에서 CAPTCHA 3개를 해결하지 못하면 동일 후보로 검사를 최대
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
