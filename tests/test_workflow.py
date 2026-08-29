import unittest

from gensmbios_auto.models import (
    AcceptancePolicy,
    CheckResult,
    NoAcceptableSerialError,
    SerialStatus,
    SmbiosRecord,
    VerificationError,
)
from gensmbios_auto.workflow import (
    BLOCK_COOLDOWNS,
    UNATTENDED_COOLDOWN,
    find_acceptable_serial,
)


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

    def test_unattended_retries_same_serial_then_moves_on(self):
        captcha_fail = CheckResult(SerialStatus.CAPTCHA_REJECTED, "captcha", True)
        generator = QueueGenerator(record("SERIAL1"), record("SERIAL2"))
        checker = QueueChecker(
            captcha_fail,
            captcha_fail,
            CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "safe"),
        )
        sleeps = []
        result = find_acceptable_serial(
            generator=generator,
            checker=checker,
            model="iMac19,1",
            checker_retries=3,
            retry_delay=10.0,
            sleep=sleeps.append,
            unattended=True,
        )
        # same serial retried after a CAPTCHA failure, accepted on 3rd round
        self.assertEqual(result.smbios.system_serial, "SERIAL1")
        self.assertEqual(result.check_attempts, 3)
        self.assertEqual(checker.serials, ["SERIAL1"] * 3)
        self.assertEqual(sleeps, [10.0, 20.0])

    def test_unattended_abandons_serial_after_retries_instead_of_aborting(self):
        captcha_fail = CheckResult(SerialStatus.CAPTCHA_REJECTED, "captcha", True)
        generator = QueueGenerator(record("SERIAL1"), record("SERIAL2"))
        checker = QueueChecker(
            captcha_fail,
            captcha_fail,
            CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "safe"),
        )
        result = find_acceptable_serial(
            generator=generator,
            checker=checker,
            model="iMac19,1",
            checker_retries=1,
            sleep=lambda _s: None,
            unattended=True,
        )
        self.assertEqual(result.smbios.system_serial, "SERIAL2")
        self.assertEqual(result.candidate_attempts, 2)
        self.assertEqual(checker.serials, ["SERIAL1", "SERIAL1", "SERIAL2"])

    def test_unattended_never_aborts_on_service_errors(self):
        service = CheckResult(SerialStatus.SERVICE_ERROR, "captcha fetch rejected", True, 403)
        generator = QueueGenerator(record("SERIAL1"), record("SERIAL2"))
        checker = QueueChecker(
            service,
            service,
            CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "safe"),
        )
        sleeps = []
        events = []
        result = find_acceptable_serial(
            generator=generator,
            checker=checker,
            model="iMac19,1",
            checker_retries=1,
            retry_delay=30.0,
            candidate_delay=10.0,
            sleep=sleeps.append,
            on_attempt=events.append,
            unattended=True,
        )
        self.assertEqual(result.smbios.system_serial, "SERIAL2")
        # backoff, cooldown, then candidate delay
        self.assertEqual(sleeps, [30.0, UNATTENDED_COOLDOWN, 10.0])
        self.assertIn("무인 모드", events[-2].result.message)
        self.assertIn("captcha fetch rejected", events[-2].result.message)

    def test_block_waits_escalating_and_rechecks_same_serial(self):
        blocked = CheckResult(SerialStatus.BLOCKED, "403", True, 403)
        generator = QueueGenerator(record("SERIAL1"))
        checker = QueueChecker(
            blocked, blocked, CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "safe")
        )
        sleeps = []
        events = []
        result = find_acceptable_serial(
            generator=generator,
            checker=checker,
            model="iMac19,1",
            checker_retries=0,
            sleep=sleeps.append,
            on_attempt=events.append,
        )
        self.assertEqual(result.smbios.system_serial, "SERIAL1")
        self.assertEqual(checker.serials, ["SERIAL1"] * 3)
        self.assertEqual(sleeps, [BLOCK_COOLDOWNS[0], BLOCK_COOLDOWNS[1]])
        # a block does not count as a failed check of the serial
        self.assertEqual(result.check_attempts, 1)
        self.assertIn("차단/제한 감지 2회", events[-2].result.message)

    def test_attended_gives_up_after_repeated_blocks_with_guidance(self):
        blocked = CheckResult(SerialStatus.RATE_LIMITED, "429", True, 429)
        with self.assertRaises(VerificationError) as ctx:
            find_acceptable_serial(
                generator=QueueGenerator(record("SERIAL1")),
                checker=QueueChecker(*([blocked] * 5)),
                model="iMac19,1",
                sleep=lambda _s: None,
            )
        self.assertIn("IP", str(ctx.exception))

    def test_unattended_waits_through_many_blocks(self):
        blocked = CheckResult(SerialStatus.BLOCKED, "403", True, 403)
        sleeps = []
        result = find_acceptable_serial(
            generator=QueueGenerator(record("SERIAL1")),
            checker=QueueChecker(*([blocked] * 6), CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "safe")),
            model="iMac19,1",
            sleep=sleeps.append,
            unattended=True,
        )
        self.assertEqual(result.smbios.system_serial, "SERIAL1")
        self.assertEqual(sleeps[-1], BLOCK_COOLDOWNS[-1])
        self.assertEqual(len(sleeps), 6)

    def test_attended_mode_still_aborts_after_captcha_retries(self):
        captcha_fail = CheckResult(SerialStatus.CAPTCHA_REJECTED, "captcha", True)
        with self.assertRaises(VerificationError):
            find_acceptable_serial(
                generator=QueueGenerator(record("SERIAL1")),
                checker=QueueChecker(captcha_fail, captcha_fail),
                model="iMac19,1",
                checker_retries=1,
                sleep=lambda _s: None,
            )

    def test_unattended_does_not_affect_other_retryable_states(self):
        generator = QueueGenerator(record("SERIAL1"))
        checker = QueueChecker(
            CheckResult(SerialStatus.SERVICE_ERROR, "limit", True),
            CheckResult(SerialStatus.PURCHASE_DATE_UNVALIDATED, "safe"),
        )
        result = find_acceptable_serial(
            generator=generator,
            checker=checker,
            model="iMac19,1",
            sleep=lambda _s: None,
            unattended=True,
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
            CheckResult(SerialStatus.SERVICE_ERROR, "wait", True),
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
