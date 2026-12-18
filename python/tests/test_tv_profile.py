#!/usr/bin/env python3
################################################################################
# File: test_tv_profile.py
# Path: {PROJECT_ROOT}/python/tests/test_tv_profile.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-18
# Description: Tests for DeviceProfile: a missing field, an empty field or an
#              empty allowlist is refused at construction, naming what is wrong.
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


import dataclasses
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shadow_utils.tv import DeviceProfile, TvError  # noqa: E402

VALID = {
    "launcher_package": "com.example.launcher",
    "kiosk_component": "com.example.kiosk/.MainActivity",
    "kiosk_settings_path": "/sdcard/Download/kiosk-settings.json",
    "allowed_keys": ["KEYCODE_HOME"],
    "allowed_apps": ["com.example.player"],
    "allowed_settings": ["global/example_flag"],
}


class Profile(unittest.TestCase):
    def test_valid_profile_builds_and_is_frozen(self) -> None:
        profile = DeviceProfile(**VALID)
        self.assertEqual(profile.kiosk_package, "com.example.kiosk")
        self.assertEqual(profile.allowed_keys, frozenset({"KEYCODE_HOME"}))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            profile.launcher_package = "x.y"  # type: ignore[misc]

    def test_from_mapping_names_a_missing_field(self) -> None:
        for field in VALID:
            data = {k: v for k, v in VALID.items() if k != field}
            with self.assertRaises(TvError) as caught:
                DeviceProfile.from_mapping(data)
            self.assertIn(field, str(caught.exception))

    def test_from_mapping_names_an_unknown_field(self) -> None:
        with self.assertRaises(TvError) as caught:
            DeviceProfile.from_mapping({**VALID, "extra_field": 1})
        self.assertIn("extra_field", str(caught.exception))

    def test_constructor_without_a_field_names_it(self) -> None:
        data = {k: v for k, v in VALID.items() if k != "kiosk_component"}
        with self.assertRaises(TypeError) as caught:
            DeviceProfile(**data)
        self.assertIn("kiosk_component", str(caught.exception))

    def test_empty_text_fields_are_refused_by_name(self) -> None:
        for field in ("launcher_package", "kiosk_component", "kiosk_settings_path"):
            with self.assertRaises(TvError) as caught:
                DeviceProfile(**{**VALID, field: ""})
            self.assertIn(field, str(caught.exception))

    def test_empty_allowlists_are_refused_by_name(self) -> None:
        for empty in ([], (), frozenset()):
            with self.assertRaises(TvError) as caught:
                DeviceProfile(**{**VALID, "allowed_keys": empty})
            self.assertIn("allowed_keys", str(caught.exception))

    def test_empty_apps_and_settings_are_accepted_and_allow_nothing(self) -> None:
        for field in ("allowed_apps", "allowed_settings"):
            for empty in ([], (), frozenset()):
                profile = DeviceProfile(**{**VALID, field: empty})
                self.assertEqual(getattr(profile, field), frozenset())

    def test_none_and_text_are_still_refused_for_apps_and_settings(self) -> None:
        for field in ("allowed_apps", "allowed_settings"):
            for bad in (None, "", b""):
                with self.assertRaises(TvError) as caught:
                    DeviceProfile(**{**VALID, field: bad})
                self.assertIn(field, str(caught.exception))

    def test_a_bare_string_is_not_an_allowlist(self) -> None:
        with self.assertRaises(TvError) as caught:
            DeviceProfile(**{**VALID, "allowed_keys": "KEYCODE_HOME"})
        self.assertIn("allowed_keys", str(caught.exception))

    def test_malformed_values_are_refused_by_name(self) -> None:
        bad = {
            "launcher_package": "nodots",
            "kiosk_component": "com.example.kiosk",
            "kiosk_settings_path": "relative/path.json",
            "allowed_keys": ["KEY HOME"],
            "allowed_apps": ["not a package"],
            "allowed_settings": ["bogus/example_flag"],
        }
        for field, value in bad.items():
            with self.assertRaises(TvError) as caught:
                DeviceProfile(**{**VALID, field: value})
            self.assertIn(field, str(caught.exception))

    def test_unhashable_allowlist_entry_is_refused_by_name(self) -> None:
        with self.assertRaises(TvError) as caught:
            DeviceProfile(**{**VALID, "allowed_keys": [["KEYCODE_HOME"]]})
        self.assertIn("allowed_keys", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
