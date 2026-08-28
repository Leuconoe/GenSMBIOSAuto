"""Generate GenSMBIOS candidates and validate them with Apple Coverage."""

from .models import AcceptancePolicy, CheckResult, SerialStatus, SmbiosRecord

__all__ = ["AcceptancePolicy", "CheckResult", "SerialStatus", "SmbiosRecord"]
__version__ = "0.3.0"
