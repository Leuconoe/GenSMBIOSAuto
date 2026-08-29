"""Domain values shared by generators, checkers, and the workflow."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any


class SerialStatus(str, Enum):
    """Stable states derived from Apple Coverage responses."""

    INVALID = "invalid"
    PURCHASE_DATE_UNVALIDATED = "purchase-date-unvalidated"
    REGISTERED = "registered"
    CAPTCHA_REJECTED = "captcha-rejected"
    RATE_LIMITED = "rate-limited"
    BLOCKED = "blocked"
    SERVICE_ERROR = "service-error"
    UNKNOWN = "unknown"


class AcceptancePolicy(str, Enum):
    """Safe policies exposed by the CLI.

    REGISTERED is deliberately absent from every policy because returning an
    already registered serial would risk colliding with a real Apple device.
    """

    SAFE_UNUSED = "safe-unused"
    INVALID_ONLY = "invalid-only"
    PURCHASE_DATE = "purchase-date"

    def accepts(self, status: SerialStatus) -> bool:
        if self is AcceptancePolicy.SAFE_UNUSED:
            return status is SerialStatus.PURCHASE_DATE_UNVALIDATED
        if self is AcceptancePolicy.INVALID_ONLY:
            return status is SerialStatus.INVALID
        return status is SerialStatus.PURCHASE_DATE_UNVALIDATED


@dataclass(frozen=True)
class SmbiosRecord:
    product_name: str
    system_serial: str
    mlb: str
    system_uuid: str
    rom: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class CheckResult:
    status: SerialStatus
    message: str
    retryable: bool = False
    http_status: int | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        return data


@dataclass(frozen=True)
class WorkflowResult:
    smbios: SmbiosRecord
    check: CheckResult
    candidate_attempts: int
    check_attempts: int
    policy: AcceptancePolicy

    def to_dict(self) -> dict[str, Any]:
        return {
            "smbios": self.smbios.to_dict(),
            "check": self.check.to_dict(),
            "candidate_attempts": self.candidate_attempts,
            "check_attempts": self.check_attempts,
            "policy": self.policy.value,
        }


class GenSmbiosAutoError(RuntimeError):
    """Base class for expected user-facing failures."""


class ConfigurationError(GenSmbiosAutoError):
    pass


class GenerationError(GenSmbiosAutoError):
    pass


class VerificationError(GenSmbiosAutoError):
    pass


class NoAcceptableSerialError(GenSmbiosAutoError):
    pass
