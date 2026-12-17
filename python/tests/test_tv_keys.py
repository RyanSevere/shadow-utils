#!/usr/bin/env python3
################################################################################
# File: test_tv_keys.py
# Path: {PROJECT_ROOT}/python/tests/test_tv_keys.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: Tests for key presses: allowlist only, and a refused key never
#              reaches adb.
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


import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fake_adb import fail, make_tv, ok, shell  # noqa: E402
from shadow_utils.tv import TvError  # noqa: E402


class Keys(unittest.TestCase):
    def test_allowed_key_is_sent(self) -> None:
        tv, fake, _ = make_tv([(shell("input keyevent KEYCODE_DPAD_UP"), ok())])
        tv.keys.press("KEYCODE_DPAD_UP")
        fake.assert_done()

    def test_key_outside_the_allowlist_is_refused_before_adb(self) -> None:
        tv, fake, _ = make_tv([])
        with self.assertRaises(TvError) as caught:
            tv.keys.press("KEYCODE_POWER")
        self.assertIn("KEYCODE_POWER", str(caught.exception))
        fake.assert_no_calls()

    def test_injection_attempts_and_wrong_types_are_refused(self) -> None:
        tv, fake, _ = make_tv([])
        for bad in ("KEYCODE_DPAD_UP; reboot", "", None, 3, ["KEYCODE_DPAD_UP"]):
            with self.assertRaises(TvError):
                tv.keys.press(bad)  # type: ignore[arg-type]
        fake.assert_no_calls()

    def test_failed_press_raises(self) -> None:
        tv, _, _ = make_tv([(shell("input keyevent KEYCODE_VOLUME_UP"), fail(255, "", "no input"))])
        with self.assertRaises(TvError) as caught:
            tv.keys.press("KEYCODE_VOLUME_UP")
        self.assertEqual(caught.exception.returncode, 255)


if __name__ == "__main__":
    unittest.main()
