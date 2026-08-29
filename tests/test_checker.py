import base64
import io
import sys
import types
import unittest
import warnings
from pathlib import Path
from unittest.mock import Mock, patch

from gensmbios_auto.checker import (
    AppleSerialChecker,
    ManualCaptchaSolver,
    OpenAICompatibleCaptchaSolver,
    RequestPacer,
    extract_captcha_answer,
    upscale_captcha,
    classify_coverage_response,
    classify_validation_payload,
)
from gensmbios_auto.models import ConfigurationError, SerialStatus


class FakeResponse:
    def __init__(self, content=b"", *, status=200, headers=None, payload=None):
        self.content = content
        self.text = content.decode("utf-8", errors="ignore")
        self.status_code = status
        self.headers = headers or {}
        self._payload = payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    def __init__(self, gets, posts):
        self.gets = list(gets)
        self.posts = list(posts)
        self.get_calls = []
        self.post_calls = []

    def get(self, url, **kwargs):
        self.get_calls.append((url, kwargs))
        value = self.gets.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    def post(self, url, **kwargs):
        self.post_calls.append((url, kwargs))
        value = self.posts.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


class QueueSolver:
    def __init__(self, *answers):
        self.answers = list(answers)

    def solve(self, image):
        return self.answers.pop(0)


class RaisingSolver:
    def solve(self, image):
        raise RuntimeError("ocr crashed")


def captcha_response(*, status=401):
    return FakeResponse(
        status=status,
        payload={
            "data": {
                "binary": base64.b64encode(b"png").decode("ascii"),
                "type": "image",
                "isValidPat": False,
            }
        },
    )


def page_response(content=None, *, status=200):
    body = content or b'<html><meta name="csrf-token" content="CSRF"></html>'
    return FakeResponse(body, status=status)


def validation_error(token, message="error", *, status=400):
    return FakeResponse(
        status=status,
        payload={"error": {"token": token, "message": message, "type": "INLINE"}},
    )


def _zero_pacer_init(self_, **kw):
    """Test helper: a RequestPacer that never waits."""
    self_.min_interval = 0.0
    self_.captcha_budget = 10_000
    self_.window = 1.0
    self_.clock = lambda: 0.0
    self_._last_request = None
    self_._captcha_times = []


class ClassifierTests(unittest.TestCase):
    def test_known_terminal_states(self):
        cases = {
            b"Please enter a valid serial number.": SerialStatus.INVALID,
            b"Sign in to update purchase date": SerialStatus.PURCHASE_DATE_UNVALIDATED,
            b"Your coverage includes the following benefits": SerialStatus.REGISTERED,
            b"Coverage Expired": SerialStatus.REGISTERED,
            b"Apple coverage for your product": SerialStatus.REGISTERED,
        }
        for body, expected in cases.items():
            with self.subTest(body=body):
                result = classify_coverage_response(body)
                self.assertEqual(result.status, expected)
                self.assertFalse(result.retryable)

    def test_transient_and_unknown_states(self):
        self.assertEqual(
            classify_coverage_response(b"", 429).status,
            SerialStatus.RATE_LIMITED,
        )
        self.assertTrue(classify_coverage_response(b"", 503).retryable)
        unknown = classify_coverage_response(b"new page layout")
        self.assertEqual(unknown.status, SerialStatus.UNKNOWN)
        self.assertFalse(unknown.retryable)

    def test_current_validation_payload_states(self):
        invalid = classify_validation_payload(
            {"error": {"token": "INVALID_SERIAL_NUMBER"}}, 400
        )
        self.assertEqual(invalid.status, SerialStatus.INVALID)
        captcha = classify_validation_payload(
            {"error": {"token": "CAPTCHA_IMAGE_NOT_MATCH"}}, 400
        )
        self.assertEqual(captcha.status, SerialStatus.CAPTCHA_REJECTED)
        self.assertTrue(captcha.retryable)
        self.assertIsNone(classify_validation_payload({"data": {}}, 200))
        unknown = classify_validation_payload(
            {"error": {"token": "NEW_APPLE_ERROR"}}, 400
        )
        self.assertEqual(unknown.status, SerialStatus.UNKNOWN)


class CheckerContractTests(unittest.TestCase):
    def setUp(self):
        self._pacer_patch = patch(
            "gensmbios_auto.checker.RequestPacer.__init__",
            lambda self_, **kw: _zero_pacer_init(self_, **kw),
        )
        self._pacer_patch.start()
        self.addCleanup(self._pacer_patch.stop)

    def test_complete_request_flow_and_payload(self):
        session = FakeSession(
            gets=[
                page_response(),
                captcha_response(),
            ],
            posts=[validation_error("INVALID_SERIAL_NUMBER")],
        )
        checker = AppleSerialChecker(
            min_solve_seconds=0,
            session=session,
            solver=QueueSolver(("A1B2", 0.95)),
        )
        result = checker.check("C02ABC")
        self.assertEqual(result.status, SerialStatus.INVALID)
        self.assertEqual(
            session.post_calls[0][1]["json"],
            {
                "serialInput": "C02ABC",
                "answer": "A1B2",
                "captchaType": "image",
            },
        )
        self.assertEqual(
            session.post_calls[0][1]["headers"]["X-Apple-Csrf-Token"],
            "CSRF",
        )
        self.assertEqual(
            session.post_calls[0][1]["headers"]["Accept-Language"],
            "en-US,en;q=0.9",
        )

    def test_retries_bad_answer_and_rejected_captcha(self):
        sleeps = []
        session = FakeSession(
            gets=[
                page_response(),
                captcha_response(),
                captcha_response(),
                captcha_response(),
                FakeResponse(b"Purchase Date not Validated"),
            ],
            posts=[
                validation_error("CAPTCHA_IMAGE_NOT_MATCH"),
                FakeResponse(payload={"data": {"validated": True}}),
            ],
        )
        checker = AppleSerialChecker(
            session=session,
            solver=QueueSolver(("ABC", 0.9), ("BAD1", 0.9), ("GOOD", 0.9)),
            captcha_attempts=3,
            sleep=sleeps.append,
            min_solve_seconds=0,
        )
        result = checker.check("SERIAL")
        self.assertEqual(result.status, SerialStatus.PURCHASE_DATE_UNVALIDATED)
        self.assertEqual(len(session.post_calls), 2)
        self.assertEqual(sleeps, [5.0, 10.0])

    def test_logs_each_captcha_stage(self):
        logs = []
        session = FakeSession(
            gets=[
                page_response(),
                captcha_response(),
                captcha_response(),
                FakeResponse(b"Purchase Date not Validated"),
            ],
            posts=[
                validation_error("CAPTCHA_IMAGE_NOT_MATCH", "Wrong answer"),
                FakeResponse(payload={"data": {"validated": True}}),
            ],
        )
        checker = AppleSerialChecker(
            session=session,
            solver=QueueSolver(("BAD1", 0.9), ("GOOD", 0.9)),
            captcha_attempts=3,
            sleep=lambda _s: None,
            log=logs.append,
        )
        result = checker.check("SERIAL")
        self.assertEqual(result.status, SerialStatus.PURCHASE_DATE_UNVALIDATED)
        joined = "\n".join(logs)
        self.assertIn("CAPTCHA 1/3 수신", joined)
        self.assertIn("'BAD1'", joined)
        self.assertIn("CAPTCHA 거부", joined)
        self.assertIn("CAPTCHA_IMAGE_NOT_MATCH", joined)
        self.assertIn("Wrong answer", joined)
        self.assertIn("'GOOD'", joined)
        self.assertIn("CAPTCHA 통과", joined)
        self.assertIn("coverage 결과 · purchase-date-unvalidated", joined)

    def test_missing_token_and_network_error_are_retryable(self):
        missing = AppleSerialChecker(
            session=FakeSession([FakeResponse(b"<html></html>")], []),
            solver=QueueSolver(),
        ).check("SERIAL")
        self.assertEqual(missing.status, SerialStatus.SERVICE_ERROR)
        self.assertTrue(missing.retryable)

        network = AppleSerialChecker(
            session=FakeSession([OSError("offline")], []),
            solver=QueueSolver(),
        ).check("SERIAL")
        self.assertEqual(network.status, SerialStatus.SERVICE_ERROR)
        self.assertTrue(network.retryable)

    def test_exhausted_captcha_is_retryable(self):
        sleeps = []
        session = FakeSession(
            gets=[
                page_response(),
                captcha_response(),
                captcha_response(),
            ],
            posts=[],
        )
        checker = AppleSerialChecker(
            session=session,
            solver=QueueSolver(("", 0.0), ("", 0.0)),
            captcha_attempts=2,
            sleep=sleeps.append,
            min_solve_seconds=0,
        )
        result = checker.check("SERIAL")
        self.assertEqual(result.status, SerialStatus.CAPTCHA_REJECTED)
        self.assertTrue(result.retryable)
        self.assertEqual(sleeps, [5.0])

    def test_rejects_negative_captcha_delay(self):
        with self.assertRaises(ValueError):
            AppleSerialChecker(
                session=FakeSession([], []),
                solver=QueueSolver(),
                captcha_delay=-1,
            )

    def test_token_server_error_is_retryable(self):
        checker = AppleSerialChecker(
            session=FakeSession([FakeResponse(status=503)], []),
            solver=QueueSolver(),
        )
        result = checker.check("SERIAL")
        self.assertEqual(result.status, SerialStatus.SERVICE_ERROR)
        self.assertTrue(result.retryable)

    def test_malformed_captcha_and_fetch_http_error_fail_closed(self):
        malformed = AppleSerialChecker(
            session=FakeSession(
                [
                    page_response(),
                    FakeResponse(payload={}),
                ],
                [],
            ),
            solver=QueueSolver(),
        ).check("SERIAL")
        self.assertEqual(malformed.status, SerialStatus.SERVICE_ERROR)

        forbidden = AppleSerialChecker(
            session=FakeSession(
                [
                    page_response(),
                    FakeResponse(status=403, payload={"error": "forbidden"}),
                ],
                [],
            ),
            solver=QueueSolver(),
        ).check("SERIAL")
        self.assertEqual(forbidden.status, SerialStatus.BLOCKED)
        self.assertTrue(forbidden.retryable)

    def test_solver_and_post_exceptions_are_retryable(self):
        ocr_failure = AppleSerialChecker(
            min_solve_seconds=0,
            session=FakeSession(
                [
                    page_response(),
                    captcha_response(),
                ],
                [],
            ),
            solver=RaisingSolver(),
        ).check("SERIAL")
        self.assertEqual(ocr_failure.status, SerialStatus.SERVICE_ERROR)

        post_failure = AppleSerialChecker(
            min_solve_seconds=0,
            session=FakeSession(
                [
                    page_response(),
                    captcha_response(),
                ],
                [OSError("offline")],
            ),
            solver=QueueSolver(("AB12", 0.9)),
        ).check("SERIAL")
        self.assertEqual(post_failure.status, SerialStatus.SERVICE_ERROR)
        self.assertTrue(post_failure.retryable)


class ManualCaptchaSolverTests(unittest.TestCase):
    def test_reads_answer_opens_image_and_removes_temporary_file(self):
        output = io.StringIO()
        opened = []
        solver = ManualCaptchaSolver(
            input_fn=lambda: " a-b12 ",
            output=output,
            image_opener=opened.append,
        )
        self.assertEqual(solver.solve(b"png"), ("ab12", 1.0))
        self.assertEqual(len(opened), 1)
        self.assertTrue(opened[0].startswith("file:"))
        path_text = output.getvalue().splitlines()[0].removeprefix("CAPTCHA 이미지: ")
        self.assertFalse(Path(path_text).exists())

    def test_requires_interactive_input(self):
        def eof():
            raise EOFError

        solver = ManualCaptchaSolver(
            input_fn=eof,
            output=io.StringIO(),
            image_opener=lambda _: None,
        )
        with self.assertRaises(ConfigurationError):
            solver.solve(b"png")


class PostSession:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


def completion(text, *, status=200):
    return FakeResponse(
        status=status,
        payload={"choices": [{"message": {"role": "assistant", "content": text}}]},
    )


class RequestPacerTests(unittest.TestCase):
    def test_min_interval_between_requests(self):
        now = [100.0]
        pacer = RequestPacer(min_interval=2.0, captcha_budget=10, window=600, clock=lambda: now[0])
        self.assertEqual(pacer.wait_for_request(), 0.0)
        now[0] += 0.5
        self.assertAlmostEqual(pacer.wait_for_request(), 1.5)
        now[0] += 5.0
        self.assertEqual(pacer.wait_for_request(), 0.0)

    def test_captcha_budget_waits_until_window_frees(self):
        now = [0.0]
        pacer = RequestPacer(min_interval=0.0, captcha_budget=3, window=600, clock=lambda: now[0])
        for _ in range(3):
            self.assertEqual(pacer.wait_for_captcha(), 0.0)
            now[0] += 10
        # 4th fetch inside the window must wait until the first one expires
        self.assertAlmostEqual(pacer.wait_for_captcha(), 600 - 30)
        now[0] += 600
        self.assertEqual(pacer.wait_for_captcha(), 0.0)

    def test_rejects_bad_settings(self):
        with self.assertRaises(ValueError):
            RequestPacer(captcha_budget=0)

    def test_checker_applies_pacer_and_logs(self):
        now = [0.0]
        sleeps = []
        logs = []
        pacer = RequestPacer(min_interval=2.0, captcha_budget=1, window=600, clock=lambda: now[0])

        def sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds
        session = FakeSession(
            gets=[page_response(), captcha_response(), FakeResponse(b"Purchase Date not Validated")],
            posts=[FakeResponse(payload={"data": {"validated": True}})],
        )
        AppleSerialChecker(
            session=session,
            solver=QueueSolver(("GOOD", 0.9)),
            sleep=sleep,
            min_solve_seconds=0,
            pacer=pacer,
            log=logs.append,
        ).check("SERIAL")
        # session start (no wait), captcha (2s spacing), submit (2s), coverage (2s)
        self.assertEqual(sleeps, [2.0, 2.0, 2.0])
        self.assertTrue(any("요청 간격 조절" in line for line in logs))


class BlockedClassificationTests(unittest.TestCase):
    def test_page_403_is_blocked(self):
        result = AppleSerialChecker(
            session=FakeSession([FakeResponse(b"<html>403</html>", status=403)], []),
            solver=QueueSolver(),
            pacer=RequestPacer(min_interval=0),
        ).check("SERIAL")
        self.assertEqual(result.status, SerialStatus.BLOCKED)
        self.assertTrue(result.retryable)
        self.assertEqual(result.http_status, 403)

    def test_captcha_403_is_blocked(self):
        result = AppleSerialChecker(
            session=FakeSession([page_response(), FakeResponse(status=403, payload={})], []),
            solver=QueueSolver(),
            pacer=RequestPacer(min_interval=0),
            sleep=lambda _s: None,
        ).check("SERIAL")
        self.assertEqual(result.status, SerialStatus.BLOCKED)


class UpscaleCaptchaTests(unittest.TestCase):
    def _png(self, size):
        from PIL import Image

        buffer = io.BytesIO()
        Image.new("RGB", size, "white").save(buffer, format="PNG")
        return buffer.getvalue()

    def test_small_image_is_enlarged_to_min_width(self):
        from PIL import Image

        out = upscale_captcha(self._png((160, 70)), min_width=480)
        with Image.open(io.BytesIO(out)) as image:
            self.assertEqual(image.size, (480, 210))

    def test_large_or_invalid_image_is_returned_unchanged(self):
        big = self._png((640, 200))
        self.assertIs(upscale_captcha(big, min_width=480), big)
        self.assertEqual(upscale_captcha(b"not a png"), b"not a png")

    def test_solver_sends_upscaled_image(self):
        from PIL import Image

        session = PostSession(completion("ABCD"))
        OpenAICompatibleCaptchaSolver(session=session).solve(self._png((160, 70)))
        url = session.calls[0][1]["json"]["messages"][0]["content"][1]["image_url"]["url"]
        sent = base64.b64decode(url.split(",", 1)[1])
        with Image.open(io.BytesIO(sent)) as image:
            self.assertEqual(image.size, (480, 210))


class MinSolveTimeTests(unittest.TestCase):
    def setUp(self):
        self._pacer_patch = patch(
            "gensmbios_auto.checker.RequestPacer.__init__",
            lambda self_, **kw: _zero_pacer_init(self_, **kw),
        )
        self._pacer_patch.start()
        self.addCleanup(self._pacer_patch.stop)

    def test_holds_fast_answers_until_min_solve_time(self):
        sleeps = []
        logs = []
        session = FakeSession(
            gets=[page_response(), captcha_response(), FakeResponse(b"Purchase Date not Validated")],
            posts=[FakeResponse(payload={"data": {"validated": True}})],
        )
        checker = AppleSerialChecker(
            session=session,
            solver=QueueSolver(("GOOD", 0.9)),
            sleep=sleeps.append,
            min_solve_seconds=8.0,
            log=logs.append,
        )
        self.assertEqual(checker.check("SERIAL").status, SerialStatus.PURCHASE_DATE_UNVALIDATED)
        self.assertEqual(len(sleeps), 1)
        self.assertGreater(sleeps[0], 7.5)
        self.assertLessEqual(sleeps[0], 8.0)
        self.assertTrue(any("봇 판정 회피" in line for line in logs))

    def test_zero_min_solve_time_submits_immediately(self):
        sleeps = []
        session = FakeSession(
            gets=[page_response(), captcha_response(), FakeResponse(b"Purchase Date not Validated")],
            posts=[FakeResponse(payload={"data": {"validated": True}})],
        )
        AppleSerialChecker(
            session=session,
            solver=QueueSolver(("GOOD", 0.9)),
            sleep=sleeps.append,
            min_solve_seconds=0,
        ).check("SERIAL")
        self.assertEqual(sleeps, [])

    def test_rejects_negative_min_solve_time(self):
        with self.assertRaises(ValueError):
            AppleSerialChecker(session=FakeSession([], []), solver=QueueSolver(), min_solve_seconds=-1)


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self._pacer_patch = patch(
            "gensmbios_auto.checker.RequestPacer.__init__",
            lambda self_, **kw: _zero_pacer_init(self_, **kw),
        )
        self._pacer_patch.start()
        self.addCleanup(self._pacer_patch.stop)

    def test_saves_image_with_answer_and_verdict(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            session = FakeSession(
                gets=[page_response(), captcha_response(), FakeResponse(b"Purchase Date not Validated")],
                posts=[FakeResponse(payload={"data": {"validated": True}})],
            )
            AppleSerialChecker(
                session=session,
                solver=QueueSolver(("GOOD", 0.9)),
                sleep=lambda _s: None,
                capture_dir=tmp,
            ).check("SERIAL")
            names = sorted(p.name for p in Path(tmp).iterdir())
            self.assertEqual(len(names), 1)
            self.assertTrue(names[0].endswith("_GOOD_pass.png"))
            self.assertEqual(Path(tmp, names[0]).read_bytes(), b"png")


class ExtractCaptchaAnswerTests(unittest.TestCase):
    def test_strips_wrapping_and_think_blocks(self):
        self.assertEqual(extract_captcha_answer(" `aB3k9Z` \n"), "aB3k9Z")
        self.assertEqual(
            extract_captcha_answer("<think>looks like six chars</think>\nX7PQ2M"),
            "X7PQ2M",
        )

    def test_accepts_only_explicit_trailer_from_chatty_reply(self):
        self.assertEqual(extract_captcha_answer("The text is: 4HJK9P."), "4HJK9P")
        self.assertEqual(extract_captcha_answer("I cannot read it."), "")
        self.assertEqual(extract_captcha_answer("abc"), "")


class OpenAICompatibleCaptchaSolverTests(unittest.TestCase):
    def test_posts_to_chat_completions_with_data_url(self):
        session = PostSession(completion("  hK7pQ2 "))
        solver = OpenAICompatibleCaptchaSolver(
            base_url="http://localhost:1234/v1/", model="qwen", api_key="", session=session
        )
        self.assertEqual(solver.solve(b"png-bytes"), ("hK7pQ2", 1.0))
        url, kwargs = session.calls[0]
        self.assertEqual(url, "http://localhost:1234/v1/chat/completions")
        self.assertNotIn("Authorization", kwargs["headers"])
        body = kwargs["json"]
        self.assertEqual(body["model"], "qwen")
        image_part = body["messages"][0]["content"][1]
        # undecodable bytes are passed through untouched
        self.assertEqual(
            image_part["image_url"]["url"],
            "data:image/png;base64," + base64.b64encode(b"png-bytes").decode(),
        )

    def test_api_key_from_argument_or_environment(self):
        with patch.dict("os.environ", {"LOCAL_LLM_API_KEY": "env-key"}):
            session = PostSession(completion("AB12CD"))
            OpenAICompatibleCaptchaSolver(session=session).solve(b"png")
        self.assertEqual(session.calls[0][1]["headers"]["Authorization"], "Bearer env-key")

    def test_connection_error_and_client_errors_are_configuration_errors(self):
        session = PostSession(ConnectionRefusedError("refused"))
        with self.assertRaises(ConfigurationError) as ctx:
            OpenAICompatibleCaptchaSolver(session=session).solve(b"png")
        self.assertIn("연결할 수 없습니다", str(ctx.exception))
        session = PostSession(
            FakeResponse(status=404, payload={"error": {"message": "model 'x' not found"}})
        )
        with self.assertRaises(ConfigurationError) as ctx:
            OpenAICompatibleCaptchaSolver(model="x", session=session).solve(b"png")
        self.assertIn("not found", str(ctx.exception))
        self.assertIn("모델 이름", str(ctx.exception))
        session = PostSession(
            FakeResponse(status=400, payload={"error": "this model does not support images"})
        )
        with self.assertRaises(ConfigurationError) as ctx:
            OpenAICompatibleCaptchaSolver(session=session).solve(b"png")
        self.assertIn("비전 모델", str(ctx.exception))

    def test_server_error_malformed_body_and_refusal(self):
        session = PostSession(
            completion("", status=500),
            FakeResponse(payload={"unexpected": True}),
            completion("Sorry, I can't help with that."),
        )
        solver = OpenAICompatibleCaptchaSolver(session=session)
        with self.assertRaises(RuntimeError):
            solver.solve(b"png")
        with self.assertRaises(RuntimeError):
            solver.solve(b"png")
        self.assertEqual(solver.solve(b"png"), ("", 0.0))

    def test_empty_configuration_is_rejected(self):
        with self.assertRaises(ConfigurationError):
            OpenAICompatibleCaptchaSolver(base_url=" ", session=PostSession()).solve(b"png")


if __name__ == "__main__":
    unittest.main()
