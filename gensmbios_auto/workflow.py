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


UNATTENDED_COOLDOWN = 180.0
MAX_RETRY_BACKOFF = 180.0
# Apple blocks an IP (HTTP 403) or rate-limits it (429) after too many requests.
# Wait long and escalate instead of burning candidates or retries.
BLOCK_COOLDOWNS = (300.0, 600.0, 1200.0, 1800.0)
MAX_BLOCKS_ATTENDED = 3
BLOCK_STATES = frozenset({SerialStatus.BLOCKED, SerialStatus.RATE_LIMITED})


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

    A BLOCKED/RATE_LIMITED result never consumes a candidate or a retry: the
    loop waits ``BLOCK_COOLDOWNS`` (escalating per consecutive block) and
    re-checks the same serial. Attended runs give up after
    ``MAX_BLOCKS_ATTENDED`` consecutive blocks; unattended runs wait forever.

    In ``unattended`` mode no retryable failure (CAPTCHA, rate limit, service
    error) aborts the run: the same serial is retried with a fresh session up
    to ``checker_retries`` more times, then the loop cools down for
    ``UNATTENDED_COOLDOWN`` seconds and moves on to the next candidate. Only
    an UNKNOWN Apple response still stops the run (fail-closed).
    """
    if max_candidates < 0:
        raise ValueError("max_candidates는 0 이상이어야 합니다.")
    if checker_retries < 0:
        raise ValueError("checker_retries는 0 이상이어야 합니다.")
    candidate_attempt = 0
    consecutive_blocks = 0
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
            if result.status in BLOCK_STATES:
                consecutive_blocks += 1
                if not unattended and consecutive_blocks > MAX_BLOCKS_ATTENDED:
                    raise VerificationError(
                        f"Apple이 요청을 {consecutive_blocks}회 연속 차단/제한했습니다: "
                        f"{result.message} 몇 시간 뒤 다시 실행하거나 IP를 바꾸세요. "
                        "무인 모드는 차단이 풀릴 때까지 자동으로 대기합니다."
                    )
                cooldown = BLOCK_COOLDOWNS[min(consecutive_blocks, len(BLOCK_COOLDOWNS)) - 1]
                if on_attempt is not None:
                    on_attempt(
                        AttemptEvent(
                            candidate_attempt,
                            check_attempt,
                            smbios,
                            CheckResult(
                                result.status,
                                f"차단/제한 감지 {consecutive_blocks}회 · {cooldown / 60:.0f}분 대기 후 "
                                f"같은 후보 재검사 ({result.message})",
                                True,
                                result.http_status,
                            ),
                        )
                    )
                sleep(cooldown)
                check_attempt -= 1  # a block is not a failed check of this serial
                continue
            consecutive_blocks = 0
            if result.retryable:
                if check_attempt > checker_retries:
                    if unattended:
                        if on_attempt is not None:
                            on_attempt(
                                AttemptEvent(
                                    candidate_attempt,
                                    check_attempt,
                                    smbios,
                                    CheckResult(
                                        result.status,
                                        f"무인 모드 · {UNATTENDED_COOLDOWN:.0f}초 대기 후 다음 후보로 넘어갑니다 ({result.message})",
                                        True,
                                        result.http_status,
                                    ),
                                )
                            )
                        sleep(UNATTENDED_COOLDOWN)
                        break
                    raise VerificationError(
                        f"같은 후보 검증을 {check_attempt}회 시도했지만 복구되지 않았습니다: "
                        f"{result.message}"
                    )
                sleep(min(MAX_RETRY_BACKOFF, retry_delay * (2 ** (check_attempt - 1))))
                continue
            break
        if max_candidates and candidate_attempt >= max_candidates:
            break
        if candidate_delay:
            sleep(candidate_delay)
    raise NoAcceptableSerialError(
        f"{max_candidates}개 후보에서 {policy.value} 정책을 만족하는 시리얼을 찾지 못했습니다."
    )
