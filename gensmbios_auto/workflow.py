"""Policy-based generation and verification loop."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from .models import (
    AcceptancePolicy,
    CheckResult,
    NoAcceptableSerialError,
    SerialStatus,
    SmbiosRecord,
    VerificationError,
    WorkflowResult,
)


class SerialGenerator(Protocol):
    def generate(self, model: str) -> SmbiosRecord: ...


class SerialChecker(Protocol):
    def check(self, serial: str) -> CheckResult: ...


@dataclass(frozen=True)
class AttemptEvent:
    candidate_attempt: int
    check_attempt: int
    smbios: SmbiosRecord
    result: CheckResult


def find_acceptable_serial(
    *,
    generator: SerialGenerator,
    checker: SerialChecker,
    model: str,
    policy: AcceptancePolicy = AcceptancePolicy.SAFE_UNUSED,
    max_candidates: int = 0,
    checker_retries: int = 3,
    candidate_delay: float = 10.0,
    retry_delay: float = 30.0,
    sleep: Callable[[float], None] = time.sleep,
    on_attempt: Callable[[AttemptEvent], None] | None = None,
    unattended: bool = False,
) -> WorkflowResult:
    """Generate candidates until ``policy`` accepts one.

    In ``unattended`` mode a candidate whose CAPTCHAs could not be solved is
    retried with a fresh session (same serial) up to ``checker_retries`` more
    times, and then abandoned for the next candidate instead of aborting the
    whole run.
    """
    if max_candidates < 0:
        raise ValueError("max_candidates는 0 이상이어야 합니다.")
    if checker_retries < 0:
        raise ValueError("checker_retries는 0 이상이어야 합니다.")
    candidate_attempt = 0
    while max_candidates == 0 or candidate_attempt < max_candidates:
        candidate_attempt += 1
        smbios = generator.generate(model)
        check_attempt = 0
        while True:
            check_attempt += 1
            result = checker.check(smbios.system_serial)
            event = AttemptEvent(candidate_attempt, check_attempt, smbios, result)
            if on_attempt is not None:
                on_attempt(event)
            if policy.accepts(result.status):
                return WorkflowResult(
                    smbios, result, candidate_attempt, check_attempt, policy
                )
            if result.status is SerialStatus.UNKNOWN:
                raise VerificationError(
                    "Apple 응답 형식을 판별할 수 없어 안전하게 중단했습니다. "
                    "checker 분류 규칙을 확인하세요."
                )
            if result.retryable:
                if check_attempt > checker_retries:
                    if (
                        unattended
                        and result.status is SerialStatus.CAPTCHA_REJECTED
                    ):
                        break
                    raise VerificationError(
                        f"같은 후보 검증을 {check_attempt}회 시도했지만 복구되지 않았습니다: "
                        f"{result.message}"
                    )
                sleep(min(180.0, retry_delay * (2 ** (check_attempt - 1))))
                continue
            break
        if max_candidates and candidate_attempt >= max_candidates:
            break
        if candidate_delay:
            sleep(candidate_delay)
    raise NoAcceptableSerialError(
        f"{max_candidates}개 후보에서 {policy.value} 정책을 만족하는 시리얼을 찾지 못했습니다."
    )
