"""Fail-closed Apple Coverage checker derived from Apple-Serial-Checker."""

from __future__ import annotations

import base64
import html
import io
import json
import os
import re
import sys
import tempfile
import time
import webbrowser
from collections.abc import Callable
from html.parser import HTMLParser
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol, TextIO

from .models import CheckResult, ConfigurationError, SerialStatus

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_5) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.5 Safari/605.1.15"
)
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    # Response classification intentionally uses the original checker's
    # English phrases, so request a stable language instead of using locale.
    "Accept-Language": "en-US,en;q=0.9",
}
API_APP_NAME = "CoverageCentralWeb"


class _CsrfTokenParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.token: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if (
            tag.casefold() == "meta"
            and values.get("name", "").casefold() == "csrf-token"
        ):
            self.token = html.unescape(values.get("content") or "") or None


MIN_REQUEST_INTERVAL = 2.0
CAPTCHA_BUDGET = 8
CAPTCHA_BUDGET_WINDOW = 600.0


class RequestPacer:
    """Keep Apple traffic under the rate that gets an IP blocked.

    Two rules, both measured against a monotonic ``clock``:
    * at least ``min_interval`` seconds between any two Apple requests;
    * at most ``captcha_budget`` CAPTCHA fetches per ``window`` seconds.
    ``wait_for_request``/``wait_for_captcha`` return the seconds the caller
    must sleep before proceeding (0 when none) and record the request.
    """

    def __init__(
        self,
        *,
        min_interval: float = MIN_REQUEST_INTERVAL,
        captcha_budget: int = CAPTCHA_BUDGET,
        window: float = CAPTCHA_BUDGET_WINDOW,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if min_interval < 0 or window <= 0 or captcha_budget < 1:
            raise ValueError("pacer 설정이 올바르지 않습니다.")
        self.min_interval = min_interval
        self.captcha_budget = captcha_budget
        self.window = window
        self.clock = clock
        self._last_request: float | None = None
        self._captcha_times: list[float] = []

    def _now(self) -> float:
        return self.clock()

    def wait_for_request(self) -> float:
        now = self._now()
        wait = 0.0
        if self._last_request is not None:
            wait = max(0.0, self._last_request + self.min_interval - now)
        self._last_request = now + wait
        return wait

    def wait_for_captcha(self) -> float:
        now = self._now()
        cutoff = now - self.window
        self._captcha_times = [t for t in self._captcha_times if t > cutoff]
        wait = 0.0
        if len(self._captcha_times) >= self.captcha_budget:
            wait = self._captcha_times[0] + self.window - now
        if self._last_request is not None:
            wait = max(wait, self._last_request + self.min_interval - now)
        wait = max(0.0, wait)
        self._captcha_times.append(now + wait)
        self._last_request = now + wait
        return wait


class CaptchaSolver(Protocol):
    def solve(self, image: bytes) -> tuple[str, float]: ...


class ManualCaptchaSolver:
    """Show each CAPTCHA locally and read its answer from the terminal."""

    def __init__(
        self,
        *,
        input_fn: Callable[[], str] | None = None,
        output: TextIO | None = None,
        image_opener: Callable[[str], object] | None = None,
    ) -> None:
        self.input_fn = input_fn or input
        self.output = output or sys.stderr
        self.image_opener = image_opener or webbrowser.open

    def solve(self, image: bytes) -> tuple[str, float]:
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
                handle.write(image)
                temp_path = Path(handle.name)
            print(f"CAPTCHA 이미지: {temp_path}", file=self.output)
            try:
                self.image_opener(temp_path.as_uri())
            except Exception as exc:  # noqa: BLE001 - desktop opener boundary
                print(
                    f"이미지 자동 열기 실패 ({type(exc).__name__}); 위 경로를 직접 여세요.",
                    file=self.output,
                )
            print("CAPTCHA 답을 입력하고 Enter를 누르세요: ", end="", file=self.output)
            self.output.flush()
            try:
                raw_answer = self.input_fn()
            except EOFError as exc:
                raise ConfigurationError(
                    "manual CAPTCHA 모드는 대화형 터미널 입력이 필요합니다."
                ) from exc
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink()
                except OSError:
                    pass
        answer = re.sub(r"[^A-Za-z0-9]", "", raw_answer.strip())
        return answer, 1.0 if answer else 0.0


LOCAL_LLM_PROMPT = (
    "This is a distorted text CAPTCHA containing only UPPERCASE letters A-Z and "
    "digits 0-9 (usually 4 to 6 characters). Read every character from left to "
    "right, including partially overlapped or rotated ones. Reply with only the "
    "characters in uppercase, no spaces, no punctuation, no explanation."
)
LOCAL_LLM_MIN_WIDTH = 480


def upscale_captcha(image: bytes, min_width: int = LOCAL_LLM_MIN_WIDTH) -> bytes:
    """Enlarge tiny CAPTCHA bitmaps so vision models stop dropping glyphs.

    Apple serves ~160x70 px images; at that size a 7B VL model misses or
    confuses characters, while a 3x LANCZOS upscale reads cleanly. Returns the
    original bytes when the image is already wide enough or cannot be decoded.
    """
    try:
        from PIL import Image
    except ImportError:  # pragma: no cover - pillow is a hard dependency
        return image
    try:
        with Image.open(io.BytesIO(image)) as source:
            width, height = source.size
            if width <= 0 or width >= min_width:
                return image
            scale = -(-min_width // width)  # ceil
            resized = source.convert("RGB").resize(
                (width * scale, height * scale), Image.LANCZOS
            )
    except Exception:  # noqa: BLE001 - fall back to the raw bytes
        return image
    buffer = io.BytesIO()
    resized.save(buffer, format="PNG")
    return buffer.getvalue()
LOCAL_LLM_API_KEY_ENV = "LOCAL_LLM_API_KEY"
LOCAL_LLM_PRESETS: dict[str, tuple[str, str]] = {
    # key: (label, default base URL). "custom" keeps whatever the user typed.
    "ollama": ("Ollama", "http://localhost:11434/v1"),
    "lmstudio": ("LM Studio", "http://localhost:1234/v1"),
    "unsloth": ("Unsloth Studio", "http://127.0.0.1:8888/v1"),
    "custom": ("직접 입력", ""),
}
DEFAULT_LOCAL_LLM_URL = LOCAL_LLM_PRESETS["ollama"][1]
DEFAULT_LOCAL_LLM_MODEL = "qwen2.5vl"


def extract_captcha_answer(text: str) -> str:
    """Pull one 4–12 character alphanumeric token out of a model reply."""

    cleaned = text.strip().strip("`\"'*").strip()
    # Drop <think>…</think> blocks emitted by reasoning models.
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.S).strip()
    if re.fullmatch(r"[A-Za-z0-9]{4,12}", cleaned):
        return cleaned
    # Chatty reply. Accept only an explicit "…: TOKEN" trailer so that prose
    # such as "I cannot read it" never becomes an answer.
    if ":" in cleaned:
        tail = cleaned.rsplit(":", 1)[1].strip().strip("`\"'*.").strip()
        if re.fullmatch(r"[A-Za-z0-9]{4,12}", tail):
            return tail
    return ""


def _api_error_detail(response: Any) -> str:
    """Return an OpenAI-style error message from a response body, or ''."""
    try:
        body = response.json()
        error = body.get("error") if isinstance(body, dict) else None
        if isinstance(error, dict):
            return str(error.get("message") or "").strip()[:200]
        if isinstance(error, str):
            return error.strip()[:200]
    except Exception:  # noqa: BLE001 - best-effort diagnostics only
        pass
    return ""


class OpenAICompatibleCaptchaSolver:
    """Ask a local vision model behind an OpenAI-compatible chat API.

    Works with Ollama, LM Studio, Unsloth Studio and any other server that
    exposes ``POST {base_url}/chat/completions``.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        session: Any | None = None,
        timeout: float = 120.0,
    ) -> None:
        self.base_url = (base_url or DEFAULT_LOCAL_LLM_URL).strip().rstrip("/")
        self.model = (model or DEFAULT_LOCAL_LLM_MODEL).strip()
        self.api_key = (
            api_key if api_key is not None else os.environ.get(LOCAL_LLM_API_KEY_ENV, "")
        ).strip()
        self.timeout = timeout
        self._session = session

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}/chat/completions"

    def _get_session(self) -> Any:
        if self._session is None:
            import requests

            self._session = requests.Session()
        return self._session

    def solve(self, image: bytes) -> tuple[str, float]:
        if not self.base_url:
            raise ConfigurationError("로컬 LLM 서버 주소(Base URL)를 입력하세요.")
        if not self.model:
            raise ConfigurationError("로컬 LLM 모델 이름을 입력하세요.")
        prepared = upscale_captcha(image)
        data_url = "data:image/png;base64," + base64.b64encode(prepared).decode("ascii")
        payload = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": 64,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": LOCAL_LLM_PROMPT},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            response = self._get_session().post(
                self.endpoint, json=payload, headers=headers, timeout=self.timeout
            )
        except OSError as exc:  # requests.ConnectionError is an OSError
            raise ConfigurationError(
                f"로컬 LLM 서버에 연결할 수 없습니다: {self.endpoint} "
                f"({type(exc).__name__}). 서버가 실행 중인지 확인하세요."
            ) from exc
        status = int(getattr(response, "status_code", 0))
        if status >= 400:
            detail = _api_error_detail(response)
            suffix = f" · {detail}" if detail else ""
            if status in (400, 401, 403, 404):
                lowered = detail.casefold()
                hint = (
                    " 이미지 입력을 지원하는 비전 모델인지 확인하세요."
                    if "image" in lowered or "vision" in lowered or "modal" in lowered
                    else " 모델 이름이 서버에 로드된 모델과 같은지 확인하세요."
                    if status == 404 or "model" in lowered
                    else ""
                )
                raise ConfigurationError(
                    f"로컬 LLM 서버가 모델 {self.model} 요청을 거부했습니다 "
                    f"({status}){suffix}.{hint}"
                )
            raise RuntimeError(f"로컬 LLM 요청 실패: HTTP {status}{suffix}")
        try:
            body = response.json()
            message = body["choices"][0]["message"]
            content = message.get("content")
            if isinstance(content, list):
                content = "".join(
                    str(part.get("text", "")) for part in content if isinstance(part, dict)
                )
            text = str(content or "")
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise RuntimeError(
                f"로컬 LLM 응답 형식이 올바르지 않습니다: {type(exc).__name__}"
            ) from exc
        answer = extract_captcha_answer(text)
        return answer, 1.0 if answer else 0.0


def _contains(text: str, *needles: str) -> bool:
    lowered = text.casefold()
    return any(needle.casefold() in lowered for needle in needles)


def classify_coverage_response(
    content: bytes | str, http_status: int = 200
) -> CheckResult:
    """Classify only known responses; unfamiliar output remains UNKNOWN."""
    if http_status == 429:
        return CheckResult(
            SerialStatus.RATE_LIMITED,
            "Apple 요청 제한에 도달했습니다.",
            True,
            http_status,
        )
    if http_status >= 500:
        return CheckResult(
            SerialStatus.SERVICE_ERROR,
            "Apple 서비스가 일시 오류를 반환했습니다.",
            True,
            http_status,
        )
    if http_status == 403:
        return CheckResult(
            SerialStatus.BLOCKED,
            "Apple이 이 IP의 요청을 차단했습니다 (HTTP 403). 시간이 지나면 풀립니다.",
            True,
            http_status,
        )
    if http_status >= 400 and http_status != 401:
        return CheckResult(
            SerialStatus.SERVICE_ERROR,
            "Apple 요청이 거부되었습니다.",
            True,
            http_status,
        )
    text = (
        content.decode("utf-8", errors="ignore")
        if isinstance(content, bytes)
        else content
    )
    if _contains(text, "The code you entered does not match"):
        return CheckResult(
            SerialStatus.CAPTCHA_REJECTED,
            "CAPTCHA 답이 일치하지 않습니다.",
            True,
            http_status,
        )
    if _contains(text, "Please enter a valid serial number"):
        return CheckResult(
            SerialStatus.INVALID,
            "Apple이 유효한 시리얼로 인식하지 않습니다.",
            False,
            http_status,
        )
    if _contains(
        text,
        "Sign in to update purchase date",
        "Purchase Date not Validated",
        "purchase-date-unvalidated",
    ):
        return CheckResult(
            SerialStatus.PURCHASE_DATE_UNVALIDATED,
            "Apple이 시리얼을 인식하지만 구매일이 확정되지 않았습니다.",
            False,
            http_status,
        )
    if _contains(
        text,
        "Your coverage includes the following benefits",
        "Coverage Expired",
        "Apple coverage for your product",
    ):
        return CheckResult(
            SerialStatus.REGISTERED,
            "등록 또는 보증 정보가 존재합니다.",
            False,
            http_status,
        )
    if _contains(
        text,
        "process your request",
        "currently unable to process",
        "We cannot process your request at this time",
    ):
        return CheckResult(
            SerialStatus.RATE_LIMITED,
            "Apple이 요청을 일시 처리할 수 없습니다.",
            True,
            http_status,
        )
    return CheckResult(
        SerialStatus.UNKNOWN, "알려지지 않은 Apple 응답입니다.", False, http_status
    )


def classify_validation_payload(payload: Any, http_status: int) -> CheckResult | None:
    """Classify the current captchaValidate JSON; None means load coverage."""
    if http_status == 429:
        return CheckResult(
            SerialStatus.RATE_LIMITED,
            "Apple 요청 제한에 도달했습니다.",
            True,
            http_status,
        )
    if http_status >= 500:
        return CheckResult(
            SerialStatus.SERVICE_ERROR,
            "Apple 서비스가 일시 오류를 반환했습니다.",
            True,
            http_status,
        )
    if not isinstance(payload, dict):
        return CheckResult(
            SerialStatus.SERVICE_ERROR,
            "Apple 검증 응답이 JSON 객체가 아닙니다.",
            True,
            http_status,
        )
    error = payload.get("error")
    if error:
        if isinstance(error, dict):
            token = str(error.get("token") or "").upper()
            message = str(error.get("message") or "")
        else:
            token, message = "", str(error)
        if token == "INVALID_SERIAL_NUMBER" or _contains(  # nosec B105
            message, "Please enter a valid serial number"
        ):
            return CheckResult(
                SerialStatus.INVALID,
                "Apple이 유효한 시리얼로 인식하지 않습니다.",
                False,
                http_status,
            )
        if token.startswith("CAPTCHA_") and any(
            marker in token for marker in ("NOT_MATCH", "INVALID", "EXPIRED")
        ):
            reason = "만료되었습니다" if "EXPIRED" in token else "일치하지 않습니다"
            detail = f" · {message}" if message else ""
            return CheckResult(
                SerialStatus.CAPTCHA_REJECTED,
                f"CAPTCHA 답이 {reason} ({token}{detail})",
                True,
                http_status,
            )
        if token in {"CAPTCHA_SESSION_BLOCKED", "RATE_LIMITED"}:
            return CheckResult(
                SerialStatus.RATE_LIMITED,
                "Apple이 현재 세션의 요청을 제한했습니다.",
                True,
                http_status,
            )
        legacy = classify_coverage_response(message, 200)
        if legacy.status is not SerialStatus.UNKNOWN:
            return legacy
        return CheckResult(
            SerialStatus.UNKNOWN,
            f"알려지지 않은 Apple 검증 오류입니다 ({token or 'NO_TOKEN'}).",
            False,
            http_status,
        )
    if http_status >= 400:
        return CheckResult(
            SerialStatus.SERVICE_ERROR,
            "Apple 검증 요청이 거부되었습니다.",
            True,
            http_status,
        )
    if "data" not in payload:
        return CheckResult(
            SerialStatus.UNKNOWN,
            "Apple 검증 성공 응답에 data가 없습니다.",
            False,
            http_status,
        )
    return None


class AppleSerialChecker:
    def __init__(
        self,
        *,
        session: Any = None,
        solver: CaptchaSolver | None = None,
        base_url: str = "https://checkcoverage.apple.com",
        timeout: float = 10.0,
        captcha_attempts: int = 3,
        captcha_delay: float = 5.0,
        min_solve_seconds: float = 8.0,
        min_solver_confidence: float = 0.25,
        locale: str = "en_US",
        sleep: Callable[[float], None] = time.sleep,
        log: Callable[[str], None] | None = None,
        capture_dir: Path | str | None = None,
        pacer: RequestPacer | None = None,
    ) -> None:
        if captcha_delay < 0:
            raise ValueError("captcha_delay는 0 이상이어야 합니다.")
        if min_solve_seconds < 0:
            raise ValueError("min_solve_seconds는 0 이상이어야 합니다.")
        if session is None:
            try:
                import requests
            except ImportError as exc:
                raise ConfigurationError(
                    "requests가 필요합니다. `python -m pip install -e .`를 실행하세요."
                ) from exc
            session = requests.Session()
        self.session = session
        self.solver = solver or ManualCaptchaSolver()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.captcha_attempts = captcha_attempts
        self.captcha_delay = captcha_delay
        self.min_solve_seconds = min_solve_seconds
        self.min_solver_confidence = min_solver_confidence
        self.locale = locale
        self.sleep = sleep
        self.log = log
        self.capture_dir = Path(capture_dir) if capture_dir else None
        self.pacer = pacer if pacer is not None else RequestPacer()

    def _pace(self, wait: float, why: str) -> None:
        if wait > 0:
            self._emit(f"요청 간격 조절 · {why} · {wait:.0f}s 대기")
            self.sleep(wait)

    def _capture(self, image: bytes, answer: str, verdict: str) -> None:
        """Save the CAPTCHA with the submitted answer and verdict for review."""
        if self.capture_dir is None:
            return
        try:
            self.capture_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            safe = re.sub(r"[^A-Za-z0-9]", "", answer) or "none"
            (self.capture_dir / f"{stamp}_{safe}_{verdict}.png").write_bytes(image)
        except OSError as exc:
            self._emit(f"CAPTCHA 이미지 저장 실패: {type(exc).__name__}")

    def _emit(self, message: str) -> None:
        if self.log is not None:
            self.log(message)

    def _wait_for_next_captcha(self, attempt: int) -> None:
        """Back off linearly between CAPTCHA fetches: delay, 2*delay, 3*delay…"""
        if attempt < self.captcha_attempts - 1 and self.captcha_delay:
            self.sleep(min(60.0, self.captcha_delay * (attempt + 1)))

    def _request_error(self, exc: Exception) -> CheckResult:
        return CheckResult(
            SerialStatus.SERVICE_ERROR, f"Apple 요청 실패: {type(exc).__name__}", True
        )

    def _start_session(self) -> tuple[str | None, CheckResult | None]:
        try:
            response = self.session.get(
                f"{self.base_url}/?locale={self.locale}",
                headers=DEFAULT_HEADERS,
                timeout=self.timeout,
            )
        except Exception as exc:  # noqa: BLE001 - external HTTP adapter boundary
            return None, self._request_error(exc)
        status = int(getattr(response, "status_code", 200))
        if status >= 400:
            return None, classify_coverage_response(b"", status)
        content = getattr(response, "text", None)
        if content is None:
            content = getattr(response, "content", b"").decode("utf-8", errors="ignore")
        parser = _CsrfTokenParser()
        parser.feed(content)
        if not parser.token:
            return None, CheckResult(
                SerialStatus.SERVICE_ERROR,
                "Apple 페이지에 CSRF 토큰이 없습니다.",
                True,
                status,
            )
        return parser.token, None

    def _api_headers(self, csrf_token: str) -> dict[str, str]:
        return {
            **DEFAULT_HEADERS,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Apple-Csrf-Token": csrf_token,
            "X-Apple-SSE-ONLINE-CLIENT-APP-NAME": API_APP_NAME,
            "Referer": f"{self.base_url}/?locale={self.locale}",
        }

    def _get_captcha(
        self, csrf_token: str
    ) -> tuple[tuple[bytes, str] | None, CheckResult | None]:
        try:
            response = self.session.get(
                f"{self.base_url}/api/v1/captcha?locale={self.locale}",
                headers=self._api_headers(csrf_token),
                timeout=self.timeout,
            )
        except Exception as exc:  # noqa: BLE001 - external HTTP adapter boundary
            return None, self._request_error(exc)
        status = int(getattr(response, "status_code", 200))
        try:
            payload = (
                response.json()
                if hasattr(response, "json")
                else json.loads(response.content)
            )
            # Apple's current Next.js client explicitly treats HTTP 401 as a
            # JSON-bearing success response for this anonymous flow.
            if status >= 400 and status != 401:
                if status == 429:
                    return None, CheckResult(
                        SerialStatus.RATE_LIMITED,
                        "Apple CAPTCHA 요청 제한에 도달했습니다.",
                        True,
                        status,
                    )
                if status == 403:
                    return None, CheckResult(
                        SerialStatus.BLOCKED,
                        "Apple이 이 IP의 CAPTCHA 요청을 차단했습니다 (HTTP 403).",
                        True,
                        status,
                    )
                return None, CheckResult(
                    SerialStatus.SERVICE_ERROR,
                    f"Apple CAPTCHA 요청이 거부되었습니다 (HTTP {status}).",
                    True,
                    status,
                )
            data = payload.get("data") or payload
            encoded = data.get("binary") or payload.get("binaryValue")
            captcha_type = str(data.get("type") or "image")
            if not encoded:
                raise KeyError("binary")
            image = base64.b64decode(encoded, validate=True)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            return None, CheckResult(
                SerialStatus.SERVICE_ERROR,
                f"CAPTCHA 응답 형식이 올바르지 않습니다: {type(exc).__name__}",
                True,
                status,
            )
        return (image, captcha_type), None

    def _coverage_result(self, csrf_token: str) -> CheckResult:
        self._pace(self.pacer.wait_for_request(), "coverage 조회")
        try:
            response = self.session.get(
                f"{self.base_url}/coverage?locale={self.locale}",
                headers=self._api_headers(csrf_token),
                timeout=self.timeout,
            )
        except Exception as exc:  # noqa: BLE001 - external HTTP adapter boundary
            return self._request_error(exc)
        return classify_coverage_response(
            getattr(response, "content", b""),
            int(getattr(response, "status_code", 200)),
        )

    def check(self, serial: str) -> CheckResult:
        self._pace(self.pacer.wait_for_request(), "세션 시작")
        csrf_token, error = self._start_session()
        if error is not None:
            return error
        if csrf_token is None:
            return CheckResult(
                SerialStatus.SERVICE_ERROR,
                "Apple CSRF 토큰 결과가 비어 있습니다.",
                True,
            )
        for attempt in range(self.captcha_attempts):
            self._pace(
                self.pacer.wait_for_captcha(),
                f"CAPTCHA 예산 {self.pacer.captcha_budget}회/{self.pacer.window / 60:.0f}분",
            )
            captcha, error = self._get_captcha(csrf_token)
            if error is not None:
                self._emit(f"CAPTCHA 요청 실패 · {error.message}")
                return error
            if captcha is None:
                return CheckResult(
                    SerialStatus.SERVICE_ERROR,
                    "Apple CAPTCHA 이미지 결과가 비어 있습니다.",
                    True,
                )
            image, captcha_type = captcha
            self._emit(
                f"CAPTCHA {attempt + 1}/{self.captcha_attempts} 수신 "
                f"({len(image)} bytes, type={captcha_type})"
            )
            solve_started = time.monotonic()
            try:
                answer, confidence = self.solver.solve(image)
            except ConfigurationError:
                raise
            except Exception as exc:  # noqa: BLE001 - third-party solver boundary
                return CheckResult(
                    SerialStatus.SERVICE_ERROR,
                    f"CAPTCHA 자동 인식 실패: {type(exc).__name__}",
                    True,
                )
            elapsed = time.monotonic() - solve_started
            if not 4 <= len(answer) <= 12 or confidence < self.min_solver_confidence:
                self._emit(
                    f"CAPTCHA 답 {answer or '없음'!r} (신뢰도 {confidence:.2f}, "
                    f"{elapsed:.1f}s) · 제출 기준 미달, 새 CAPTCHA 요청"
                )
                self._capture(image, answer, "skipped")
                self._wait_for_next_captcha(attempt)
                continue
            # Apple rejects answers posted within a few seconds of the CAPTCHA
            # fetch as automated (measured: 0/9 under 5 s, 9/12 at 7 s or more),
            # so hold the submission until a human-plausible solve time passed.
            remaining = self.min_solve_seconds - elapsed
            if remaining > 0:
                self._emit(
                    f"CAPTCHA 답 {answer!r} (신뢰도 {confidence:.2f}, {elapsed:.1f}s) · "
                    f"봇 판정 회피를 위해 {remaining:.1f}s 대기 후 제출"
                )
                self.sleep(remaining)
            else:
                self._emit(
                    f"CAPTCHA 답 {answer!r} (신뢰도 {confidence:.2f}, {elapsed:.1f}s) 제출"
                )
            self._pace(self.pacer.wait_for_request(), "CAPTCHA 제출")
            try:
                response = self.session.post(
                    f"{self.base_url}/api/v1/captchaValidate?locale={self.locale}",
                    headers=self._api_headers(csrf_token),
                    json={
                        "serialInput": serial,
                        "answer": answer,
                        "captchaType": captcha_type,
                    },
                    timeout=self.timeout,
                )
            except Exception as exc:  # noqa: BLE001 - external HTTP adapter boundary
                return self._request_error(exc)
            status = int(getattr(response, "status_code", 200))
            try:
                payload = (
                    response.json()
                    if hasattr(response, "json")
                    else json.loads(response.content)
                )
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                return CheckResult(
                    SerialStatus.SERVICE_ERROR,
                    f"Apple 검증 응답 형식이 올바르지 않습니다: {type(exc).__name__}",
                    True,
                    status,
                )
            result = classify_validation_payload(payload, status)
            if result is None:
                self._emit(f"CAPTCHA 통과 (HTTP {status}) · coverage 조회")
                self._capture(image, answer, "pass")
                coverage = self._coverage_result(csrf_token)
                self._emit(
                    f"coverage 결과 · {coverage.status.value} · {coverage.message}"
                )
                return coverage
            if result.status is SerialStatus.CAPTCHA_REJECTED:
                self._emit(f"CAPTCHA 거부 (HTTP {status}) · {result.message}")
                self._capture(image, answer, "rejected")
                self._wait_for_next_captcha(attempt)
                continue
            self._emit(f"검증 응답 · {result.status.value} · {result.message}")
            return result
        return CheckResult(
            SerialStatus.CAPTCHA_REJECTED,
            f"CAPTCHA를 {self.captcha_attempts}회 안에 해결하지 못했습니다.",
            True,
        )
