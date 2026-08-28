# 시리얼 생성·검증 자동화 설계

> 작성일: 2026-08-28  
> 상태: 완료

## Context Anchor

| Key | Value |
|---|---|
| **WHY** | GenSMBIOS 생성과 Apple 확인의 수동 반복을 제거한다. |
| **WHO** | 사용할 Mac 모델 식별자를 아는 해킨토시 CLI 사용자 |
| **RISK** | 비공개 Apple 흐름·OCR 변경이 거짓 판정을 만들 수 있다. |
| **SUCCESS** | 정책 일치까지 반복, 오류 fail-closed, 전 분기 자동 테스트, 사용 문서 완비 |
| **SCOPE** | 생성 어댑터 → 검사기 → 정책 반복기 → CLI/문서 → QA |

## 대안 비교

| 대안 | 설명 | 판단 |
|---|---|---|
| Minimal / 최대 재사용 | 기존 두 스크립트를 subprocess와 Excel로 연결 | 전역 프롬프트·무거운 초기화·문자열 출력 파싱 때문에 기각 |
| Clean / 최강 경계 | 별도 서비스, browser worker, 영속 queue | 단일 사용자 CLI에 과도하여 기각 |
| Pragmatic / 균형 | vendor는 보존하고 generator/checker/workflow/CLI 어댑터 구성 | 선택: 테스트성과 변경 격리를 동시에 확보 |

## 모듈 맵

```text
gensmbios_auto/
├── models.py       # SmbiosRecord, CheckResult, SerialStatus, AcceptancePolicy
├── generator.py    # macserial 탐색/실행/파싱 + UUID/ROM
├── checker.py      # requests session + auth/captcha/OCR/coverage 분류
├── workflow.py     # 후보 반복, 동일 후보 transient 재시도
├── cli.py          # argparse, 출력/종료 코드
└── __main__.py     # python -m gensmbios_auto
```

## 인터페이스 계약

```python
class SerialGenerator(Protocol):
    def generate(model: str) -> SmbiosRecord: ...

class SerialChecker(Protocol):
    def check(serial: str) -> CheckResult: ...

find_acceptable_serial(generator, checker, policy, max_candidates,
                       checker_retries, candidate_delay, retry_delay,
                       on_attempt) -> WorkflowResult
```

`SmbiosRecord`는 product_name/system_serial/mlb/system_uuid/rom을 갖는 불변 값이다.
`CheckResult`는 status, message, retryable을 갖는다. JSON 출력은 이 필드 이름을 그대로 쓴다.

## 상태와 수락 정책

| 상태 | 의미 | retryable | safe-unused | invalid-only | purchase-date |
|---|---|:---:|:---:|:---:|:---:|
| INVALID | Apple이 유효한 번호로 인식하지 않음 | 아니오 | 거부 | 수락 | 거부 |
| PURCHASE_DATE_UNVALIDATED | 구매일 업데이트 요구 | 아니오 | 수락 | 거부 | 수락 |
| REGISTERED | 보증/제품 정보가 존재 | 아니오 | 거부 | 거부 | 거부 |
| CAPTCHA_REJECTED | OCR 답 불일치가 한도 초과 | 예 | - | - | - |
| RATE_LIMITED | 처리 제한/일시 불가 | 예 | - | - | - |
| SERVICE_ERROR | HTTP/네트워크/프로토콜 오류 | 예 | - | - | - |
| UNKNOWN | 알려진 안전 상태를 증명하지 못함 | 아니오 | 거부 | 거부 | 거부 |

## 주요 흐름

```text
generate candidate
  → check same serial
      → transient? backoff and recheck same serial
      → accepted? return full candidate + evidence
      → rejected? wait candidate_delay and generate next
      → unknown? fail closed
```

후보 상한 0은 무제한이다. 양수 상한 도달 시 `NoAcceptableSerialError`를 낸다.
사용자 인터럽트는 CLI가 130으로 종료한다.

## Apple checker 세부 설계

1. 하나의 `requests.Session`으로 `/?locale=en_US`를 열어 `ccAuthToken` 쿠키와
   `meta[name=csrf-token]` 값을 얻는다.
2. 현재 Apple 클라이언트와 같은 CSRF 및
   `X-Apple-SSE-ONLINE-CLIENT-APP-NAME: CoverageCentralWeb` 헤더로
   `/api/v1/captcha?locale=en_US`를 요청한다. 익명 API의 HTTP 401+정상 JSON도 성공으로 읽는다.
3. JSON `data.binary`의 base64 이미지를 임시 파일에 저장한다.
4. 기본 manual 모드는 이미지를 로컬 뷰어로 열고 사람의 터미널 입력을 받는다. 선택적
   EasyOCR 모드는 CPU·비양자화, 영숫자 allowlist/beam search로 실행하고 대소문자를
   보존한다. 4~12자 및 신뢰도 기준을 벗어난 결과는 제출하지 않는다.
5. `/api/v1/captchaValidate?locale=en_US`에 `serialInput`, `answer`, `captchaType`을 POST한다.
   `INVALID_SERIAL_NUMBER`, `CAPTCHA_IMAGE_NOT_MATCH` 같은 오류 token을 중앙 분류한다.
6. 검증 성공 시 같은 세션의 `/coverage?locale=en_US`를 읽어 purchase-date/registered 상태를
   판정한다. HTTP 429/5xx와 알려진 일시 오류는 retryable, 미지 응답은 UNKNOWN이다.

응답 본문 원문은 기본 출력하지 않아 불필요한 정보 노출을 줄이고, 상태 코드와 짧은
진단만 보존한다. CAPTCHA 재시도는 기본 3초 간격이며 Apple endpoint, timeout, sleep은
생성자 인자로 주입 가능하다.

## 생성기 세부 설계

- 명시 경로 우선, 이후 OS별 `GenSMBIOS/Scripts/macserial*`, 루트/GenSMBIOS 경로를 탐색한다.
- `[macserial, "-a", *extra_args]`를 shell 없이 실행한다.
- `|` 구분 행 중 첫 열이 모델과 대소문자 무시 일치하는 행만 사용한다.
- 최소 세 필드와 비어 있지 않은 serial/MLB를 검증한다.
- UUID4와 `secrets` 기반 6바이트 ROM을 생성하고 prefix.json 접두사를 적용한다.

## 오류, 보안, 관측

- subprocess에는 timeout을 두고 shell을 사용하지 않는다.
- 예외 계층을 사용자 입력, 생성 실패, 검사기 일시 실패, 결과 없음으로 구분한다.
- 진행 중에는 후보 번호와 마스킹된 시리얼만 표시하고 성공 시에만 전체 값을 출력한다.
- 요청은 직렬이며 API 변경이나 UNKNOWN은 안전 판정으로 승격하지 않는다.

## 테스트 설계

- parser: 정상, 타 모델, malformed, 프로세스 오류/timeout
- classifier: invalid, purchase-date, registered, transient, unknown
- checker: CSRF 없음, captcha JSON/401 정상 응답/신뢰도/불일치, validation token, HTTP 오류
- policy: 각 상태의 수락 행렬
- workflow: 거부 후 성공, transient 동일 후보, retry 소진, 후보 상한, callback
- CLI: 인자 검증, 성공 JSON, 오류 종료 코드, 인터럽트
- smoke: compileall, `--help`, fake macserial 기반 로컬 실행

## 구현 파일과 세션 순서

1. `pyproject.toml`, `gensmbios_auto/models.py`
2. `generator.py`, `checker.py`
3. `workflow.py`, `cli.py`, `__main__.py`
4. `tests/`, 실행 래퍼, README/LICENSE
5. 분석·수정·QA·보고 문서
