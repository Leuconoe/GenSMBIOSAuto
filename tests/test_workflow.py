import unittest

from gensmbios_auto.models import (
    AcceptancePolicy,
    CheckResult,
    NoAcceptableSerialError,
    SerialStatus,
    SmbiosRecord,
    VerificationError,
)
from gensmbios_auto.workflow import find_acceptable_serial


def record(serial):
    return SmbiosRecord("iMac19,1", serial, f"MLB-{serial}", "UUID", "AABBCCDDEEFF")


class QueueGenerator:
    def __init__(self, *records):
        self.records = list(records)
        self.calls = 0

    def generate(self, model):
        self.calls += 1
        return self.records.pop(0)


class QueueChecker:
    def __init__(self, *results):
        self.results = list(results)
        self.serials = []

    def check(self, serial):
        self.serials.append(serial)
        return self.results.pop(0)


class WorkflowTests(unittest.TestCase):
    def test_rejects_negative_limits(self):
        with self.assertRaises(ValueError):
            find_acceptable_serial(
                generator=QueueGenerator(),
                checker=QueueChecker(),
                model="iMac19,1",
                max_candidates=-1,
            )
        with self.assertRaises(ValueError):
            find_acceptable_serial(
                generator=QueueGenerator(),
                checker=QueueChecker(),
                model="iMac19,1",
                checker_retries=-1,
            )

    def test_skip_on_captcha_failure_moves_to_next_candidate(self):
        generator = QueueGenerator(record("SERIAL1"), record("SERIAL2"))
        checker = QueueChecker(
            CheckResult(SerialStatus.CAPTCHA_REJECTED, "captcha", True),
            CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "safe"),
        )
        sleeps = []
        result = find_acceptable_serial(
            generator=generator,
            checker=checker,
            model="iMac19,1",
            checker_retries=3,
            candidate_delay=5.0,
            sleep=sleeps.append,
            skip_on_captcha_failure=True,
        )
        self.assertEqual(result.smbios.system_serial, "SERIAL2")
        self.assertEqual(result.candidate_attempts, 2)
        self.assertEqual(checker.serials, ["SERIAL1", "SERIAL2"])
        # only the candidate delay, no same-candidate backoff
        self.assertEqual(sleeps, [5.0])

    def test_skip_flag_does_not_affect_other_retryable_states(self):
        generator = QueueGenerator(record("SERIAL1"))
        checker = QueueChecker(
            CheckResult(SerialStatus.RATE_LIMITED, "limit", True),
            CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "safe"),
        )
        result = find_acceptable_serial(
            generator=generator,
            checker=checker,
            model="iMac19,1",
            sleep=lambda _s: None,
            skip_on_captcha_failure=True,
        )
        self.assertEqual(result.check_attempts, 2)

    def test_rejected_candidate_generates_next_until_accepted(self):
        generator = QueueGenerator(record("SERIAL1"), record("SERIAL2"))
        checker = QueueChecker(
            CheckResult(SerialStatus.REGISTERED, "used"),
            CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "safe"),
        )
        sleeps = []
        events = []
        result = find_acceptable_serial(
            generator=generator,
            checker=checker,
            model="iMac19,1",
            candidate_delay=2,
            sleep=sleeps.append,
            on_attempt=events.append,
        )
        self.assertEqual(result.smbios.system_serial, "SERIAL2")
        self.assertEqual(result.candidate_attempts, 2)
        self.assertEqual(checker.serials, ["SERIAL1", "SERIAL2"])
        self.assertEqual(sleeps, [2])
        self.assertEqual(len(events), 2)

    def test_transient_retries_same_candidate_with_backoff(self):
        generator = QueueGenerator(record("SERIAL1"))
        checker = QueueChecker(
            CheckResult(SerialStatus.RATE_LIMITED, "wait", True),
            CheckResult(SerialStatus.SERVICE_ERROR, "wait", True),
            CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "safe"),
        )
        sleeps = []
        result = find_acceptable_serial(
            generator=generator,
            checker=checker,
            model="iMac19,1",
            checker_retries=2,
            retry_delay=3,
            sleep=sleeps.append,
        )
        self.assertEqual(generator.calls, 1)
        self.assertEqual(checker.serials, ["SERIAL1"] * 3)
        self.assertEqual(sleeps, [3, 6])
        self.assertEqual(result.check_attempts, 3)

    def test_transient_exhaustion_and_unknown_fail_closed(self):
        with self.assertRaises(VerificationError):
            find_acceptable_serial(
                generator=QueueGenerator(record("SERIAL1")),
                checker=QueueChecker(
                    CheckResult(SerialStatus.SERVICE_ERROR, "down", True)
                ),
                model="iMac19,1",
                checker_retries=0,
                sleep=lambda _: None,
            )
        with self.assertRaises(VerificationError):
            find_acceptable_serial(
                generator=QueueGenerator(record("SERIAL1")),
                checker=QueueChecker(CheckResult(SerialStatus.UNKNOWN, "changed")),
                model="iMac19,1",
                sleep=lambda _: None,
            )

    def test_candidate_limit_returns_specific_failure(self):
        with self.assertRaises(NoAcceptableSerialError):
            find_acceptable_serial(
                generator=QueueGenerator(record("SERIAL1"), record("SERIAL2")),
                checker=QueueChecker(
                    CheckResult(SerialStatus.REGISTERED, "used"),
                    CheckResult(SerialStatus.REGISTERED, "used"),
                ),
                model="iMac19,1",
                max_candidates=2,
                candidate_delay=0,
            )

    def test_purchase_date_policy_rejects_invalid_then_accepts_purchase_date(self):
        result = find_acceptable_serial(
            generator=QueueGenerator(record("SERIAL1"), record("SERIAL2")),
            checker=QueueChecker(
                CheckResult(SerialStatus.INVALID, "invalid"),
                CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "new"),
            ),
            model="iMac19,1",
            policy=AcceptancePolicy.PURCHASE_DATE,
            candidate_delay=0,
        )
        self.assertEqual(result.smbios.system_serial, "SERIAL2")

    def test_safe_unused_rejects_invalid_then_accepts_purchase_date(self):
        result = find_acceptable_serial(
            generator=QueueGenerator(record("SERIAL1"), record("SERIAL2")),
            checker=QueueChecker(
                CheckResult(SerialStatus.INVALID, "invalid"),
                CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "new"),
            ),
            model="iMac19,1",
            candidate_delay=0,
        )
        self.assertEqual(result.smbios.system_serial, "SERIAL2")
        self.assertEqual(result.candidate_attempts, 2)


if __name__ == "__main__":
    unittest.main()
