import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from gensmbios_auto.generator import (
    MacSerialGenerator,
    find_macserial,
    load_rom_prefixes,
    parse_macserial_output,
)
from gensmbios_auto.models import ConfigurationError, GenerationError


class GeneratorTests(unittest.TestCase):
    def test_parse_matching_model(self):
        output = "iMac18,3 | SERIAL1 | MLB1\niMac19,1 | SERIAL2 | MLB2\n"
        self.assertEqual(
            parse_macserial_output(output, "imac19,1"),
            ("iMac19,1", "SERIAL2", "MLB2"),
        )

    def test_parse_rejects_missing_or_malformed_model(self):
        with self.assertRaises(GenerationError):
            parse_macserial_output("iMac19,1 | ONLY_TWO", "iMac19,1")
        with self.assertRaises(GenerationError):
            parse_macserial_output("iMac19,1 | SERIAL | MLB", "MacPro7,1")

    def test_explicit_macserial_must_exist(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing"
            with self.assertRaises(ConfigurationError):
                find_macserial(Path(directory), missing)

    def test_finds_binary_in_gensmbios_scripts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scripts = root / "GenSMBIOS" / "Scripts"
            scripts.mkdir(parents=True)
            binary = scripts / "macserial.exe"
            binary.touch()
            self.assertEqual(find_macserial(root), binary.resolve())

    def test_load_rom_prefixes_filters_bad_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prefix.json"
            path.write_text('["A1B2C3", "NOT-HEX", 4, ""]', encoding="utf-8")
            self.assertEqual(load_rom_prefixes(path), ("A1B2C3",))

    def test_generate_invokes_macserial_and_builds_complete_record(self):
        calls = []

        def runner(command, **kwargs):
            calls.append((command, kwargs))
            return SimpleNamespace(
                returncode=0,
                stdout="iMac19,1 | C02ABC123456 | C02800123ABCD1234\n",
                stderr="",
            )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / "macserial.exe"
            binary.touch()
            generator = MacSerialGenerator(
                project_root=root,
                macserial=binary,
                extra_args=("-i",),
                runner=runner,
            )
            record = generator.generate("iMac19,1")
        self.assertEqual(calls[0][0], [str(binary.resolve()), "-a", "-i"])
        self.assertEqual(record.product_name, "iMac19,1")
        self.assertEqual(record.system_serial, "C02ABC123456")
        self.assertEqual(record.mlb, "C02800123ABCD1234")
        self.assertEqual(len(record.system_uuid), 36)
        self.assertEqual(len(record.rom), 12)

    def test_generate_reports_process_failure_and_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "macserial.exe"
            binary.touch()

            def failed(*args, **kwargs):
                return SimpleNamespace(returncode=2, stdout="", stderr="bad input\n")

            generator = MacSerialGenerator(macserial=binary, runner=failed)
            with self.assertRaisesRegex(GenerationError, "코드 2"):
                generator.generate("iMac19,1")

            def timed_out(*args, **kwargs):
                raise subprocess.TimeoutExpired(args[0], 30)

            generator = MacSerialGenerator(macserial=binary, runner=timed_out)
            with self.assertRaisesRegex(GenerationError, "초과"):
                generator.generate("iMac19,1")


if __name__ == "__main__":
    unittest.main()
