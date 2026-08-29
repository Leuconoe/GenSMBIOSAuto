import argparse
import io
import json
import unittest
from unittest.mock import patch

from gensmbios_auto.checker import (
    ManualCaptchaSolver,
    OpenAICompatibleCaptchaSolver,
)
from gensmbios_auto.cli import (
    build_parser,
    build_solver,
    mask_serial,
    positive_float,
    run,
)
from gensmbios_auto.models import (
    AcceptancePolicy,
    CheckResult,
    ConfigurationError,
    GenerationError,
    GenSmbiosAutoError,
    NoAcceptableSerialError,
    SerialStatus,
    SmbiosRecord,
    VerificationError,
    WorkflowResult,
)
from gensmbios_auto.workflow import AttemptEvent


class CliTests(unittest.TestCase):
    def test_mask_serial(self):
        self.assertEqual(mask_serial("C02ABC123456"), "C0********56")
        self.assertEqual(mask_serial("ABC"), "***")

    @patch("gensmbios_auto.cli.find_acceptable_serial")
    @patch("gensmbios_auto.cli.AppleSerialChecker")
    @patch("gensmbios_auto.cli.MacSerialGenerator")
    def test_json_success(self, generator_cls, checker_cls, workflow):
        smbios = SmbiosRecord("iMac19,1", "SERIAL", "MLB", "UUID", "AABBCCDDEEFF")
        workflow.return_value = WorkflowResult(
            smbios,
            CheckResult(SerialStatus.INVALID, "safe"),
            2,
            1,
            AcceptancePolicy.SAFE_UNUSED,
        )
        stdout, stderr = io.StringIO(), io.StringIO()
        code = run(["iMac19,1", "--json", "--quiet"], stdout=stdout, stderr=stderr)
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(stdout.getvalue())["smbios"]["system_serial"], "SERIAL"
        )
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(workflow.call_args.kwargs["model"], "iMac19,1")
        checker_kwargs = checker_cls.call_args.kwargs
        self.assertIsInstance(checker_kwargs["solver"], ManualCaptchaSolver)
        self.assertEqual(checker_kwargs["captcha_delay"], 5.0)

    def test_pacing_defaults_and_overrides(self):
        parser = build_parser()
        defaults = parser.parse_args(["iMac19,1"])
        self.assertEqual(defaults.candidate_delay, 10.0)
        self.assertEqual(defaults.retry_delay, 30.0)
        self.assertEqual(defaults.captcha_delay, 5.0)
        self.assertEqual(defaults.min_solve_time, 8.0)
        self.assertEqual(defaults.captcha_mode, "manual")
        custom = parser.parse_args(
            [
                "iMac19,1",
                "--candidate-delay",
                "7",
                "--retry-delay",
                "11",
                "--captcha-delay",
                "4",
                "--captcha-mode",
                "local-llm",
            ]
        )
        self.assertEqual(
            (custom.candidate_delay, custom.retry_delay, custom.captcha_delay),
            (7.0, 11.0, 4.0),
        )
        self.assertEqual(custom.captcha_mode, "local-llm")

    def test_build_solver_maps_modes(self):
        parser = build_parser()
        self.assertIsInstance(build_solver("manual"), ManualCaptchaSolver)
        llm = build_solver(
            "local-llm", llm_url="http://localhost:1234/v1", llm_model="m", llm_api_key="k"
        )
        self.assertIsInstance(llm, OpenAICompatibleCaptchaSolver)
        self.assertEqual(llm.endpoint, "http://localhost:1234/v1/chat/completions")
        with self.assertRaises(ValueError):
            build_solver("easyocr")
        args = parser.parse_args(
            ["iMac19,1", "--captcha-mode", "local-llm", "--llm-url", "http://h:1/v1", "--llm-model", "m"]
        )
        self.assertEqual((args.captcha_mode, args.llm_url, args.llm_model), ("local-llm", "http://h:1/v1", "m"))
        self.assertFalse(args.unattended)
        self.assertEqual(args.captcha_attempts, 3)
        unattended = parser.parse_args(["iMac19,1", "--unattended", "--captcha-attempts", "5"])
        self.assertTrue(unattended.unattended)
        self.assertEqual(unattended.captcha_attempts, 5)
        with self.assertRaises(SystemExit):
            parser.parse_args(["iMac19,1", "--captcha-attempts", "0"])
        self.assertIsNone(parser.parse_args(["iMac19,1"]).save_captchas)
        self.assertEqual(parser.parse_args(["iMac19,1"]).captcha_budget, 8)
        self.assertEqual(parser.parse_args(["iMac19,1", "--save-captchas"]).save_captchas, "results/captcha")
        self.assertEqual(parser.parse_args(["iMac19,1", "--save-captchas", "C:/x"]).save_captchas, "C:/x")
        with self.assertRaises(SystemExit):
            parser.parse_args(["iMac19,1", "--captcha-mode", "magic"])

    @patch(
        "gensmbios_auto.cli.MacSerialGenerator",
        side_effect=ConfigurationError("missing"),
    )
    def test_configuration_exit_code(self, generator_cls):
        stdout, stderr = io.StringIO(), io.StringIO()
        code = run(["iMac19,1"], stdout=stdout, stderr=stderr)
        self.assertEqual(code, 2)
        self.assertIn("설정 오류", stderr.getvalue())

    def test_timeout_must_be_positive(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            positive_float("0")

    @patch("gensmbios_auto.cli.AppleSerialChecker")
    @patch("gensmbios_auto.cli.MacSerialGenerator")
    def test_human_output_and_masked_progress(self, generator_cls, checker_cls):
        smbios = SmbiosRecord("iMac19,1", "C02ABC123456", "MLB", "UUID", "AABBCCDDEEFF")
        check = CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "safe")
        result = WorkflowResult(smbios, check, 1, 1, AcceptancePolicy.SAFE_UNUSED)

        def workflow(**kwargs):
            kwargs["on_attempt"](AttemptEvent(1, 1, smbios, check))
            return result

        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("gensmbios_auto.cli.find_acceptable_serial", side_effect=workflow):
            code = run(["iMac19,1"], stdout=stdout, stderr=stderr)
        self.assertEqual(code, 0)
        self.assertIn("SystemSerialNumber: C02ABC123456", stdout.getvalue())
        self.assertIn("C0********56", stderr.getvalue())
        self.assertNotIn("C02ABC123456", stderr.getvalue())

    @patch("gensmbios_auto.cli.AppleSerialChecker")
    @patch("gensmbios_auto.cli.MacSerialGenerator")
    def test_expected_failures_have_stable_exit_codes(self, generator_cls, checker_cls):
        cases = (
            (GenerationError("bad"), 3, "생성 오류"),
            (VerificationError("bad"), 4, "검증 오류"),
            (NoAcceptableSerialError("bad"), 5, "검색 종료"),
            (GenSmbiosAutoError("bad"), 1, "오류"),
            (KeyboardInterrupt(), 130, "중단"),
        )
        for error, expected_code, message in cases:
            with self.subTest(error=type(error).__name__):
                stderr = io.StringIO()
                with patch(
                    "gensmbios_auto.cli.find_acceptable_serial", side_effect=error
                ):
                    code = run(["iMac19,1"], stdout=io.StringIO(), stderr=stderr)
                self.assertEqual(code, expected_code)
                self.assertIn(message, stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
