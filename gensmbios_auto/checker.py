"""Fail-closed Apple Coverage checker derived from Apple-Serial-Checker."""

from __future__ import annotations

import base64
import html
import json
import re
import string
import sys
import tempfile
import time
import warnings
import webbrowser
from collections.abc import Callable
from html.parser import HTMLParser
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


class CaptchaSolver(Protocol):
    def solve(self, image: bytes) -> tuple[str, float]: ...


class EasyOcrSolver:
    """Load EasyOCR only when the first CAPTCHA must be solved."""

    def __init__(self) -> None:
        self._reader: Any = None

    def _get_reader(self) -> Any:
        if self._reader is None:
            try:
                import easyocr
            except ImportError as exc:
                raise ConfigurationError(
                    "EasyOCR가 필요합니다. `python -m pip install -e .[ocr]`를 실행하세요."
                ) from exc
            # EasyOCR's download progress bar uses glyphs that can raise
            # UnicodeEncodeError in non-interactive Windows code pages.
            self._reader = easyocr.Reader(
                ["en"], gpu=False, verbose=False, quantize=False
            )
        return self._reader

    def solve(self, image: bytes) -> tuple[str, float]:
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
                handle.write(image)
                temp_path = Path(handle.name)
            with warnings.catch_warnings():
                # EasyOCR 1.7.x hard-codes pin_memory=True even on CPU. Hide
                # only PyTorch's resulting no-accelerator warning here.
                warnings.filterwarnings(
                    "ignore",
                    message=(
                        r"'pin_memory' argument is set as true but no accelerator "
                        r"is found.*"
                    ),
                    category=UserWarning,
                )
                results = self._get_reader().readtext(
                    str(temp_path),
                    allowlist=string.ascii_letters + string.digits,
                    decoder="beamsearch",
                    beamWidth=10,
                )
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink()
                except OSError:
                    pass
        if not results:
            return "", 0.0
        best = max(results, key=lambda result: float(result[2]))
        # CAPTCHA answers are case-sensitive; preserve EasyOCR's letter case.
        answer = re.sub(r"[^A-Za-z0-9]", "", str(best[1]))
        return answer, float(best[2])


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
            return CheckResult(
                SerialStatus.CAPTCHA_REJECTED,
                "CAPTCHA 답이 일치하지 않거나 만료되었습니다.",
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
        captcha_attempts: int = 6,
        captcha_delay: float = 3.0,
        min_ocr_confidence: float = 0.25,
        locale: str = "en_US",
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if captcha_delay < 0:
            raise ValueError("captcha_delay는 0 이상이어야 합니다.")
        if session is None:
            try:
                import requests
            except ImportError as exc:
                raise ConfigurationError(
                    "requests가 필요합니다. `python -m pip install -e .[ocr]`를 실행하세요."
                ) from exc
            session = requests.Session()
        self.session = session
        self.solver = solver or EasyOcrSolver()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.captcha_attempts = captcha_attempts
        self.captcha_delay = captcha_delay
        self.min_ocr_confidence = min_ocr_confidence
        self.locale = locale
        self.sleep = sleep

    def _wait_for_next_captcha(self, attempt: int) -> None:
        if attempt < self.captcha_attempts - 1 and self.captcha_delay:
            self.sleep(self.captcha_delay)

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
                return None, CheckResult(
                    SerialStatus.SERVICE_ERROR,
                    "Apple CAPTCHA 요청이 거부되었습니다.",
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
            captcha, error = self._get_captcha(csrf_token)
            if error is not None:
                return error
            if captcha is None:
                return CheckResult(
                    SerialStatus.SERVICE_ERROR,
                    "Apple CAPTCHA 이미지 결과가 비어 있습니다.",
                    True,
                )
            image, captcha_type = captcha
            try:
                answer, confidence = self.solver.solve(image)
            except ConfigurationError:
                raise
            except Exception as exc:  # noqa: BLE001 - third-party OCR boundary
                return CheckResult(
                    SerialStatus.SERVICE_ERROR,
                    f"CAPTCHA OCR 실패: {type(exc).__name__}",
                    True,
                )
            if not 4 <= len(answer) <= 12 or confidence < self.min_ocr_confidence:
                self._wait_for_next_captcha(attempt)
                continue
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
                return self._coverage_result(csrf_token)
            if result.status is SerialStatus.CAPTCHA_REJECTED:
                self._wait_for_next_captcha(attempt)
                continue
            return result
        return CheckResult(
            SerialStatus.CAPTCHA_REJECTED,
            f"CAPTCHA를 {self.captcha_attempts}회 안에 해결하지 못했습니다.",
            True,
        )
