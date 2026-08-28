from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class WrapperTests(unittest.TestCase):
    def test_windows_wrapper_runs_from_its_own_directory(self):
        wrapper = (ROOT / "GenSMBIOSAuto.bat").read_text(encoding="utf-8")
        self.assertIn('pushd "%~dp0"', wrapper)
        self.assertIn("popd", wrapper)
        self.assertIn("endlocal & exit /b %GENSMBIOS_AUTO_EXIT%", wrapper)

    def test_posix_wrapper_runs_from_its_own_directory(self):
        wrapper = (ROOT / "GenSMBIOSAuto.command").read_text(encoding="utf-8")
        self.assertIn('dirname -- "$0"', wrapper)
        self.assertIn('cd "$GENSMBIOS_AUTO_DIR"', wrapper)

    def test_gui_wrapper_runs_from_its_own_directory(self):
        wrapper = (ROOT / "GenSMBIOSAutoGUI.bat").read_text(encoding="utf-8")
        self.assertIn('pushd "%~dp0"', wrapper)
        self.assertIn("pythonw -m gensmbios_auto.gui", wrapper)


if __name__ == "__main__":
    unittest.main()
