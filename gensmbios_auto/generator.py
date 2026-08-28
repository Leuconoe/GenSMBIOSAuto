"""Adapter around the macserial binary managed by GenSMBIOS."""

from __future__ import annotations

import json
import os
import secrets

# The integration boundary uses a fixed argv list and never enables a shell.
import subprocess  # nosec B404
import sys
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

from .models import ConfigurationError, GenerationError, SmbiosRecord

Runner = Callable[..., subprocess.CompletedProcess[str]]


def macserial_names() -> tuple[str, ...]:
    if os.name == "nt":
        return ("macserial.exe", "macserial32.exe")
    if sys.platform.startswith("linux"):
        return ("macserial.linux", "macserial")
    return ("macserial",)


def find_macserial(project_root: Path, explicit: Path | None = None) -> Path:
    """Find macserial without downloading or mutating the vendor checkout."""
    if explicit is not None:
        path = explicit.expanduser().resolve()
        if path.is_file():
            return path
        raise ConfigurationError(f"macserial 파일을 찾을 수 없습니다: {path}")

    roots = (
        project_root / "GenSMBIOS" / "Scripts",
        project_root / "GenSMBIOS",
        project_root,
    )
    for root in roots:
        for name in macserial_names():
            candidate = root / name
            if candidate.is_file():
                return candidate.resolve()
    names = ", ".join(macserial_names())
    raise ConfigurationError(
        "macserial이 설치되지 않았습니다. GenSMBIOS의 1번 메뉴로 설치하거나 "
        f"--macserial 경로를 지정하세요 (검색 파일: {names})."
    )


def parse_macserial_output(output: str, model: str) -> tuple[str, str, str]:
    """Return product name, serial, and MLB from a macserial -a response."""
    wanted = model.strip().casefold()
    if not wanted:
        raise GenerationError("SMBIOS 모델은 비어 있을 수 없습니다.")
    for raw_line in output.splitlines():
        parts = [part.strip() for part in raw_line.split("|")]
        if len(parts) < 3 or parts[0].casefold() != wanted:
            continue
        product_name, serial, mlb = parts[:3]
        if not serial or not mlb:
            raise GenerationError(
                "macserial이 빈 System Serial 또는 MLB를 반환했습니다."
            )
        return product_name, serial, mlb
    raise GenerationError(f"macserial 출력에 요청 모델이 없습니다: {model}")


def load_rom_prefixes(path: Path) -> tuple[str, ...]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ()
    if not isinstance(value, list):
        return ()
    return tuple(
        item.upper()
        for item in value
        if isinstance(item, str)
        and 0 < len(item) <= 12
        and all(char in "0123456789ABCDEFabcdef" for char in item)
    )


class MacSerialGenerator:
    def __init__(
        self,
        *,
        project_root: Path | None = None,
        macserial: Path | None = None,
        extra_args: Sequence[str] = (),
        timeout: float = 30.0,
        runner: Runner = subprocess.run,
    ) -> None:
        self.project_root = (
            project_root or Path(__file__).resolve().parent.parent
        ).resolve()
        self.macserial = find_macserial(self.project_root, macserial)
        self.extra_args = tuple(extra_args)
        self.timeout = timeout
        self.runner = runner
        self.rom_prefixes = load_rom_prefixes(
            self.project_root / "GenSMBIOS" / "Scripts" / "prefix.json"
        )

    def _new_rom(self) -> str:
        value = secrets.token_hex(6).upper()
        if self.rom_prefixes:
            prefix = secrets.choice(self.rom_prefixes)
            value = prefix + value[len(prefix) :]
        return value

    def generate(self, model: str) -> SmbiosRecord:
        command = [str(self.macserial), "-a", *self.extra_args]
        try:
            completed = self.runner(
                command,
                cwd=str(self.macserial.parent),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise GenerationError(
                f"macserial 실행이 {self.timeout:g}초를 초과했습니다."
            ) from exc
        except OSError as exc:
            raise GenerationError(f"macserial을 실행할 수 없습니다: {exc}") from exc
        if completed.returncode != 0:
            detail = (completed.stderr or "").strip().splitlines()
            suffix = f": {detail[-1]}" if detail else ""
            raise GenerationError(
                f"macserial이 코드 {completed.returncode}로 실패했습니다{suffix}"
            )
        product_name, serial, mlb = parse_macserial_output(completed.stdout, model)
        return SmbiosRecord(
            product_name=product_name,
            system_serial=serial,
            mlb=mlb,
            system_uuid=str(uuid.uuid4()).upper(),
            rom=self._new_rom(),
        )
