#!/usr/bin/env python3
################################################################################
# File: test_tv_package.py
# Path: {PROJECT_ROOT}/python/tests/test_tv_package.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: Package-level tests for shadow_utils.tv: the exports, the message
#              page as package data, no product named in the library's code, and
#              no third-party dependency.
################################################################################
# ===========================================================================
#
#
#            "~,
#                *m,
#                   *9m;
#                       *%pg
#                          "YRWu
#                              *9$&w
#                                  *R$&w
#   ;j]@@W;                   *w,      79&&w;
#   :|*%MT"                     7&&w,      ?78BWw
# . ,|*       -p     ~            *R$$$gw,     '*MU@m,
#            =W/?*%NMWgw             *T&$F ,@w;     "*4[%m,
#              7R$$$$$$$$g          yg$$Gg$@@Hh!j ,w     "*w|j=,
#       ..     ]K@ww[T$Fff            >*MB&&@@Hh ]hk{!!~^     "*v'
#          '|;, *M@@&&$P                 $$&@HHH\  ` ;w,,   ,~""
#            "|jj]]%@F"                  ]$@@H, ;*M%P)a$$C  c
#           . :|j[M"                     ]@@HHr TfR4&$NE*,/~<'
#             `!||j]@@@A`                ]@@Hh~ *TT"" "* ^ r  '~
#                *ojKM"                  l@Hh~  "*|"'   /        `
#                                        @HHkC ,;!"
#                                       ]HHhr/|!"'
#                                       #Hhr!||"
#                             ,@r       hkr!||'
#                                      [k{|!"
#                                     (r!!"        r
#                                     !!"        r
#                                      ";      /
#                                             '
#                                            '
# ===========================================================================


import importlib.resources
import re
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import shadow_utils  # noqa: E402
from fake_adb import example_profile  # noqa: E402
from shadow_utils import tv  # noqa: E402

PYDIR = Path(__file__).resolve().parents[1]
TV_DIR = PYDIR / "shadow_utils" / "tv"


class Exports(unittest.TestCase):
    def test_exports(self) -> None:
        for name in (
            "Tv",
            "Adb",
            "DeviceProfile",
            "TvError",
            "UNKNOWN",
            "UNSET",
            "NONE",
            "AWAKE",
            "ASLEEP",
        ):
            self.assertTrue(hasattr(tv, name), name)
            self.assertIn(name, tv.__all__)

    def test_shadow_utils_lists_tv(self) -> None:
        self.assertIn("tv", shadow_utils.__all__)

    def test_markers_are_distinct_and_print_their_names(self) -> None:
        markers = [tv.UNKNOWN, tv.UNSET, tv.NONE, tv.AWAKE, tv.ASLEEP]
        self.assertEqual(len({id(m) for m in markers}), 5)
        self.assertEqual([repr(m) for m in markers], ["UNKNOWN", "UNSET", "NONE", "AWAKE", "ASLEEP"])


class PackageData(unittest.TestCase):
    def test_page_loads_through_importlib_resources(self) -> None:
        page = importlib.resources.files("shadow_utils.tv").joinpath("message.html")
        self.assertTrue(page.is_file())
        self.assertIn("<!DOCTYPE html>", page.read_text(encoding="utf-8"))

    def test_pyproject_ships_the_page_and_has_no_dependencies(self) -> None:
        with (PYDIR / "pyproject.toml").open("rb") as handle:
            data = tomllib.load(handle)
        self.assertEqual(data["tool"]["setuptools"]["package-data"]["shadow_utils.tv"], ["message.html"])
        self.assertEqual(data["project"]["dependencies"], [])


class NoProductNames(unittest.TestCase):
    def test_no_example_profile_string_appears_in_the_library(self) -> None:
        profile = example_profile()
        strings = {
            profile.launcher_package,
            profile.kiosk_component,
            profile.kiosk_package,
            profile.kiosk_settings_path,
            *profile.allowed_keys,
            *profile.allowed_apps,
            *profile.allowed_settings,
        }
        sources = sorted(TV_DIR.glob("*.py")) + [TV_DIR / "message.html"]
        self.assertGreaterEqual(len(sources), 10)
        for path in sources:
            text = path.read_text(encoding="utf-8")
            for string in strings:
                self.assertNotIn(string, text, f"{string} found in {path.name}")

    def test_no_package_name_literal_in_the_library(self) -> None:
        pattern = re.compile(r"""["'](?:com|de|org|net|io|tv)\.[a-z0-9_]+\.[a-z0-9_.]+""")
        for path in sorted(TV_DIR.glob("*.py")):
            self.assertIsNone(pattern.search(path.read_text(encoding="utf-8")), path.name)

    def test_only_the_standard_library_is_imported(self) -> None:
        allowed = set(sys.stdlib_module_names) | {"shadow_utils"}
        for path in sorted(TV_DIR.glob("*.py")):
            for line in path.read_text(encoding="utf-8").splitlines():
                match = re.match(r"\s*(?:from|import)\s+([A-Za-z_][A-Za-z0-9_]*)", line)
                if match and not line.lstrip().startswith("from ."):
                    self.assertIn(match.group(1), allowed, f"{path.name}: {line}")


if __name__ == "__main__":
    unittest.main()
