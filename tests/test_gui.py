import tempfile
import threading
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from gensmbios_auto.checker import OpenAICompatibleCaptchaSolver
from gensmbios_auto.gui import (
    CaptchaBridge,
    GuiCancelled,
    GuiSettings,
    GenSmbiosAutoApp,
    format_gui_attempt,
    format_gui_result,
    normalize_captcha_answer,
    prepare_captcha_image,
    save_gui_result,
)
from gensmbios_auto.models import (
    AcceptancePolicy,
    CheckResult,
    ConfigurationError,
    SerialStatus,
    SmbiosRecord,
    WorkflowResult,
)
from gensmbios_auto.workflow import AttemptEvent


class GuiSettingsTests(unittest.TestCase):
    def test_parses_defaults(self):
        settings = GuiSettings.parse(
            model=" iMac19,1 ",
            policy="safe-unused",
            max_candidates="0",
            checker_retries="3",
            candidate_delay="5",
            retry_delay="5",
            captcha_delay="3",
            timeout="10",
        )
        self.assertEqual(settings.model, "iMac19,1")
        self.assertEqual(settings.policy, AcceptancePolicy.SAFE_UNUSED)
        self.assertEqual(settings.captcha_delay, 3.0)
        self.assertEqual(settings.min_solve_time, 8.0)
        self.assertEqual(
            GuiSettings.parse(
                model="iMac19,1", policy="safe-unused", max_candidates="0", checker_retries="3",
                candidate_delay="5", retry_delay="5", captcha_delay="3", timeout="10", min_solve_time="12",
            ).min_solve_time,
            12.0,
        )

    def test_rejects_empty_model_and_bad_ranges(self):
        common = {
            "policy": "safe-unused",
            "max_candidates": "0",
            "checker_retries": "3",
            "candidate_delay": "5",
            "retry_delay": "5",
            "captcha_delay": "3",
            "timeout": "10",
        }
        with self.assertRaises(ValueError):
            GuiSettings.parse(model=" ", **common)
        with self.assertRaises(ValueError):
            GuiSettings.parse(model="iMac19,1", **{**common, "captcha_delay": "-1"})
        with self.assertRaises(ValueError):
            GuiSettings.parse(model="iMac19,1", **{**common, "timeout": "0"})

    def test_captcha_mode_accepts_label_or_key_and_builds_solver(self):
        common = {
            "model": "iMac19,1",
            "policy": "safe-unused",
            "max_candidates": "0",
            "checker_retries": "3",
            "candidate_delay": "5",
            "retry_delay": "5",
            "captcha_delay": "3",
            "timeout": "10",
        }
        manual = GuiSettings.parse(**common)
        self.assertEqual(manual.captcha_mode, "manual")
        self.assertIsNone(manual.build_auto_solver())

        llm = GuiSettings.parse(
            **common,
            captcha_mode="local-llm",
            llm_url=" http://localhost:11434/v1/ ",
            llm_model=" qwen2.5vl ",
            llm_api_key=" k ",
        )
        solver = llm.build_auto_solver()
        self.assertIsInstance(solver, OpenAICompatibleCaptchaSolver)
        self.assertEqual(solver.endpoint, "http://localhost:11434/v1/chat/completions")
        self.assertEqual((solver.model, solver.api_key), ("qwen2.5vl", "k"))

        self.assertTrue(
            GuiSettings.parse(
                **common,
                captcha_mode="local-llm",
                llm_url="http://x/v1",
                unattended=True,
            ).unattended
        )
        # skipping is meaningless without an automatic solver
        self.assertFalse(
            GuiSettings.parse(**common, unattended=True).unattended
        )
        with self.assertRaises(ValueError):
            GuiSettings.parse(**common, captcha_mode="local-llm", llm_url="")
        with self.assertRaises(ValueError):
            GuiSettings.parse(**common, captcha_mode="local-llm", llm_url="localhost:1234")
        with self.assertRaises(ValueError):
            GuiSettings.parse(
                **common, captcha_mode="local-llm", llm_url="http://x/v1", llm_model=" "
            )

        with self.assertRaises(ValueError):
            GuiSettings.parse(**common, captcha_mode="teleport")


class FixedSolver:
    def __init__(self, answer, confidence=0.9, error=None):
        self.answer = answer
        self.confidence = confidence
        self.error = error
        self.calls = 0

    def solve(self, image):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.answer, self.confidence


class CaptchaBridgeTests(unittest.TestCase):
    def test_returns_normalized_submitted_answer(self):
        bridge = CaptchaBridge(lambda image, submit: submit(" a-B12 "))
        self.assertEqual(bridge.solve(b"png"), ("AB12", 1.0))

    def test_auto_solver_answer_skips_human_and_reports_it(self):
        presented = []
        shown = []
        bridge = CaptchaBridge(
            lambda image, submit: presented.append(image),
            auto_solver=FixedSolver("ab12cd", 0.8),
            on_auto=lambda image, answer: shown.append((image, answer)),
        )
        self.assertEqual(bridge.solve(b"png"), ("AB12CD", 0.8))
        self.assertEqual(presented, [])
        self.assertEqual(shown, [(b"png", "AB12CD")])

    def test_low_confidence_or_bad_answer_falls_back_to_human(self):
        reasons = []
        bridge = CaptchaBridge(
            lambda image, submit: submit("HUMAN1"),
            auto_solver=FixedSolver("ab", 0.99),
            on_fallback=reasons.append,
        )
        self.assertEqual(bridge.solve(b"png"), ("HUMAN1", 1.0))
        self.assertEqual(len(reasons), 1)
        self.assertIn("신뢰", reasons[0])

        bridge = CaptchaBridge(
            lambda image, submit: submit("HUMAN2"),
            auto_solver=FixedSolver("ABCDEF", 0.1),
            min_confidence=0.5,
        )
        self.assertEqual(bridge.solve(b"png"), ("HUMAN2", 1.0))

    def test_auto_solver_crash_falls_back_but_configuration_error_propagates(self):
        reasons = []
        bridge = CaptchaBridge(
            lambda image, submit: submit("HUMAN3"),
            auto_solver=FixedSolver("", error=RuntimeError("boom")),
            on_fallback=reasons.append,
        )
        self.assertEqual(bridge.solve(b"png"), ("HUMAN3", 1.0))
        self.assertIn("boom", reasons[0])

        bridge = CaptchaBridge(
            lambda image, submit: submit("HUMAN4"),
            auto_solver=FixedSolver("", error=ConfigurationError("no key")),
        )
        with self.assertRaises(ConfigurationError):
            bridge.solve(b"png")

    def test_skip_mode_returns_empty_answer_instead_of_asking_human(self):
        presented = []
        reasons = []
        bridge = CaptchaBridge(
            lambda image, submit: presented.append(image),
            auto_solver=FixedSolver("ab", 0.9),
            on_fallback=reasons.append,
            fallback_to_human=False,
        )
        self.assertEqual(bridge.solve(b"png"), ("", 0.0))
        self.assertEqual(presented, [])
        self.assertEqual(len(reasons), 1)
        # a good auto answer still goes through
        bridge.auto_solver = FixedSolver("ABCDEF", 0.9)
        self.assertEqual(bridge.solve(b"png"), ("ABCDEF", 0.9))

    def test_skip_mode_without_auto_solver_still_asks_human(self):
        bridge = CaptchaBridge(
            lambda image, submit: submit("HUMAN9"), fallback_to_human=False
        )
        self.assertEqual(bridge.solve(b"png"), ("HUMAN9", 1.0))

    def test_cancelled_bridge_does_not_call_auto_solver(self):
        solver = FixedSolver("ABCDEF")
        bridge = CaptchaBridge(lambda image, submit: None, auto_solver=solver)
        bridge.cancel()
        with self.assertRaises(GuiCancelled):
            bridge.solve(b"png")
        self.assertEqual(solver.calls, 0)

    def test_cancel_releases_waiting_worker(self):
        presented = threading.Event()
        errors = []

        def present(image, submit):
            presented.set()

        bridge = CaptchaBridge(present)

        def solve():
            try:
                bridge.solve(b"png")
            except Exception as exc:  # noqa: BLE001 - assertion capture
                errors.append(exc)

        worker = threading.Thread(target=solve)
        worker.start()
        self.assertTrue(presented.wait(1))
        bridge.cancel()
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertIsInstance(errors[0], GuiCancelled)

    def test_failure_releases_waiting_worker(self):
        presented = threading.Event()
        errors = []
        bridge = CaptchaBridge(lambda image, submit: presented.set())

        def solve():
            try:
                bridge.solve(b"bad image")
            except Exception as exc:  # noqa: BLE001 - assertion capture
                errors.append(exc)

        worker = threading.Thread(target=solve)
        worker.start()
        self.assertTrue(presented.wait(1))
        bridge.fail("이미지 오류")
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertIsInstance(errors[0], ConfigurationError)
        self.assertIn("이미지 오류", str(errors[0]))


class GuiResultTests(unittest.TestCase):
    def setUp(self):
        self.result = WorkflowResult(
            SmbiosRecord("iMac19,1", "SERIAL", "MLB", "UUID", "AABBCCDDEEFF"),
            CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "safe"),
            2,
            1,
            AcceptancePolicy.SAFE_UNUSED,
        )

    def test_formats_complete_smbios(self):
        text = format_gui_result(self.result)
        for value in ("iMac19,1", "SERIAL", "MLB", "UUID", "AABBCCDDEEFF"):
            self.assertIn(value, text)

    def test_saves_success_result_immediately_without_overwriting(self):
        created_at = datetime(2026, 8, 28, 21, 30, 1, 123456)
        with tempfile.TemporaryDirectory() as directory:
            first = save_gui_result(
                self.result, output_dir=Path(directory), created_at=created_at
            )
            second = save_gui_result(
                self.result, output_dir=Path(directory), created_at=created_at
            )

            self.assertTrue(first.exists())
            self.assertTrue(second.exists())
            self.assertNotEqual(first, second)
            self.assertEqual(first.read_text(encoding="utf-8"), f"{format_gui_result(self.result)}\n")


class CaptchaImageTests(unittest.TestCase):
    @staticmethod
    def _image_bytes(image_format, size=(640, 200)):
        output = BytesIO()
        Image.new("RGB", size, "white").save(output, format=image_format)
        return output.getvalue()

    def test_decodes_png_and_jpeg_to_bounded_rgba(self):
        for image_format in ("PNG", "JPEG"):
            with self.subTest(image_format=image_format):
                prepared = prepare_captcha_image(self._image_bytes(image_format))
                self.assertEqual(prepared.mode, "RGBA")
                self.assertLessEqual(prepared.width, 560)
                self.assertLessEqual(prepared.height, 300)

    def test_preserves_tall_image_aspect_ratio_with_new_height(self):
        prepared = prepare_captcha_image(self._image_bytes("PNG", (300, 900)))
        self.assertEqual(prepared.size, (100, 300))

    def test_upscales_small_image_for_readability(self):
        prepared = prepare_captcha_image(self._image_bytes("PNG", (100, 30)))
        self.assertGreaterEqual(prepared.width, 280)

    def test_rejects_unrecognized_and_oversized_images(self):
        with self.assertRaisesRegex(ValueError, "손상된"):
            prepare_captcha_image(b"not an image")
        with self.assertRaisesRegex(ValueError, "4096"):
            prepare_captcha_image(self._image_bytes("PNG", (4097, 1)))

    def test_converts_pillow_decompression_limit_to_user_error(self):
        original_limit = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = 10
        try:
            with self.assertRaisesRegex(ValueError, "손상된"):
                prepare_captcha_image(self._image_bytes("PNG", (100, 100)))
        finally:
            Image.MAX_IMAGE_PIXELS = original_limit


class CaptchaInputTests(unittest.TestCase):
    def test_keeps_ascii_alphanumeric_and_uppercases_letters(self):
        self.assertEqual(normalize_captcha_answer(" a-b_12!z "), "AB12Z")
        self.assertEqual(normalize_captcha_answer("한글a９b"), "AB")


class GuiAttemptLogTests(unittest.TestCase):
    def test_shows_full_serial_and_marks_duplicate(self):
        event = AttemptEvent(
            2,
            1,
            SmbiosRecord("iMac19,1", "C02Y3JY8JV3Q", "MLB", "UUID", "ROM"),
            CheckResult(SerialStatus.INVALID, "invalid"),
        )
        message = format_gui_attempt(event, duplicate=True)
        self.assertIn("C02Y3JY8JV3Q", message)
        self.assertIn("중복 후보", message)


class GuiWorkerPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.result = WorkflowResult(
            SmbiosRecord("iMac19,1", "SERIAL", "MLB", "UUID", "AABBCCDDEEFF"),
            CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "safe"),
            1,
            1,
            AcceptancePolicy.SAFE_UNUSED,
        )
        self.settings = GuiSettings(
            "iMac19,1", AcceptancePolicy.SAFE_UNUSED, 0, 3, 5.0, 5.0, 3.0, 10.0
        )
        self.app = object.__new__(GenSmbiosAutoApp)
        self.app._bridge = None
        self.app._interruptible_sleep = Mock()
        self.app._on_attempt = Mock()
        self.app._finish_success = Mock()
        self.callbacks = []
        self.app._post_ui = self.callbacks.append

    def test_saves_before_posting_success_to_ui(self):
        saved_path = Path("results/saved.txt")
        with (
            patch("gensmbios_auto.gui.MacSerialGenerator"),
            patch("gensmbios_auto.gui.AppleSerialChecker"),
            patch(
                "gensmbios_auto.gui.find_acceptable_serial",
                return_value=self.result,
            ),
            patch(
                "gensmbios_auto.gui.save_gui_result", return_value=saved_path
            ) as save_result,
        ):
            self.app._run_workflow(self.settings)

        save_result.assert_called_once_with(self.result)
        self.app._finish_success.assert_not_called()
        self.callbacks[0]()
        self.app._finish_success.assert_called_once_with(
            self.result, saved_path=saved_path
        )

    def test_save_failure_still_posts_successful_result(self):
        with (
            patch("gensmbios_auto.gui.MacSerialGenerator"),
            patch("gensmbios_auto.gui.AppleSerialChecker"),
            patch(
                "gensmbios_auto.gui.find_acceptable_serial",
                return_value=self.result,
            ),
            patch(
                "gensmbios_auto.gui.save_gui_result",
                side_effect=PermissionError("denied"),
            ),
        ):
            self.app._run_workflow(self.settings)

        self.callbacks[0]()
        args, kwargs = self.app._finish_success.call_args
        self.assertEqual(args, (self.result,))
        self.assertIn("PermissionError", kwargs["save_error"])


if __name__ == "__main__":
    unittest.main()
