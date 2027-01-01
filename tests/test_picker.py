from pathlib import Path
import shutil
import subprocess
import unittest


class PickerTests(unittest.TestCase):
    def test_lua_picker_actions(self):
        lua = next(
            (path for name in ("lua", "lua5.4", "lua5.3", "luajit") if (path := shutil.which(name))),
            None,
        )
        if not lua:
            self.skipTest("Lua CLI is unavailable")
        root = Path(__file__).resolve().parents[1]
        subprocess.run([lua, "tests/picker.lua"], cwd=root, check=True, timeout=10)
