#!/usr/bin/env python3
################################################################################
# File: test_tv_apps.py
# Path: {PROJECT_ROOT}/python/tests/test_tv_apps.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-18
# Description: Tests for apps: the front package, NONE while asleep, the installed
#              list, and open limited to the profile's allowlist.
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

from fake_adb import example_profile, fail, make_tv, ok, shell  # noqa: E402
from shadow_utils.tv import NONE, UNKNOWN, TvError  # noqa: E402

FRONT = shell("dumpsys activity activities | grep mResumedActivity")
LIST = shell("pm list packages")
OPEN = shell("monkey -p com.example.player -c android.intent.category.LAUNCHER 1")
OPEN_TV = shell("monkey -p com.example.player -c android.intent.category.LEANBACK_LAUNCHER 1")
NO_ACTIVITY = "** No activities found to run, monkey aborted.\n"
REAL = "    mResumedActivity: ActivityRecord{36a383d u0 com.example.launcher/.ui.HomeActivity t3767}\n"


class Front(unittest.TestCase):
    def test_package_between_user_and_slash(self) -> None:
        tv, _, _ = make_tv([(FRONT, ok(REAL))])
        reading = tv.apps.front()
        self.assertEqual(reading.value, "com.example.launcher")
        self.assertEqual(reading.reason, "")

    def test_no_match_is_none_not_unknown(self) -> None:
        tv, _, _ = make_tv([(FRONT, fail(1, "", ""))])
        self.assertIs(tv.apps.front().value, NONE)

    def test_garbage_is_unknown_with_the_raw_output(self) -> None:
        tv, _, _ = make_tv([(FRONT, ok("mResumedActivity: something odd\n"))])
        reading = tv.apps.front()
        self.assertIs(reading.value, UNKNOWN)
        self.assertIn("something odd", reading.reason)

    def test_non_zero_exit_with_output_is_unknown(self) -> None:
        tv, _, _ = make_tv([(FRONT, fail(1, "", "error: device offline"))])
        self.assertIs(tv.apps.front().value, UNKNOWN)

    def test_other_exit_code_is_unknown(self) -> None:
        tv, _, _ = make_tv([(FRONT, fail(255, "", ""))])
        self.assertIs(tv.apps.front().value, UNKNOWN)

    def test_timeout_is_unknown(self) -> None:
        tv, _, _ = make_tv([(FRONT, TvError("timed out after 5s"))])
        self.assertIs(tv.apps.front().value, UNKNOWN)

    def test_empty_output_with_exit_zero_is_unknown(self) -> None:
        tv, _, _ = make_tv([(FRONT, ok(""))])
        self.assertIs(tv.apps.front().value, UNKNOWN)


class Installed(unittest.TestCase):
    def test_lists_packages(self) -> None:
        tv, _, _ = make_tv([(LIST, ok("package:com.example.a\r\npackage:com.example.b\r\n"))])
        self.assertEqual(
            tv.apps.installed().value, frozenset({"com.example.a", "com.example.b"})
        )

    def test_empty_garbage_and_failures_are_unknown(self) -> None:
        for reply in (ok(""), ok("nonsense"), fail(1, "", "x"), TvError("timed out")):
            tv, _, _ = make_tv([(LIST, reply)])
            self.assertIs(tv.apps.installed().value, UNKNOWN)


class Open(unittest.TestCase):
    def test_tv_only_app_opens_with_one_call(self) -> None:
        tv, fake, _ = make_tv([(OPEN_TV, ok("Events injected: 1\n"))])
        tv.apps.open("com.example.player")
        fake.assert_done()

    def test_phone_only_app_opens_after_the_tv_category_finds_nothing(self) -> None:
        tv, fake, _ = make_tv([(OPEN_TV, ok(NO_ACTIVITY)), (OPEN, ok("Events injected: 1\n"))])
        tv.apps.open("com.example.player")
        fake.assert_done()

    def test_no_activities_with_non_zero_exit_moves_on(self) -> None:
        steps = [(OPEN_TV, fail(252, NO_ACTIVITY, "")), (OPEN, ok("Events injected: 1\n"))]
        tv, fake, _ = make_tv(steps)
        tv.apps.open("com.example.player")
        fake.assert_done()

    def test_neither_category_raises_with_the_second_command(self) -> None:
        tv, _, _ = make_tv([(OPEN_TV, ok(NO_ACTIVITY)), (OPEN, ok(NO_ACTIVITY))])
        with self.assertRaises(TvError) as caught:
            tv.apps.open("com.example.player")
        self.assertIn("android.intent.category.LAUNCHER", caught.exception.command)
        self.assertNotIn("LEANBACK", caught.exception.command)
        self.assertIn("monkey aborted", caught.exception.output)

    def test_connection_failure_on_the_first_call_is_not_retried(self) -> None:
        tv, fake, _ = make_tv([(OPEN_TV, TvError("timed out after 5s"))])
        with self.assertRaises(TvError):
            tv.apps.open("com.example.player")
        fake.assert_done()

    def test_other_failure_on_the_first_call_raises_at_once(self) -> None:
        tv, fake, _ = make_tv([(OPEN_TV, fail(1, "", "boom"))])
        with self.assertRaises(TvError):
            tv.apps.open("com.example.player")
        fake.assert_done()

    def test_app_outside_the_allowlist_is_refused_before_adb(self) -> None:
        tv, fake, _ = make_tv([])
        for bad in ("com.example.other", "com.example.player; reboot", "", None):
            with self.assertRaises(TvError):
                tv.apps.open(bad)  # type: ignore[arg-type]
        fake.assert_no_calls()

    def test_empty_allowlist_refuses_every_app_before_adb(self) -> None:
        profile = dataclasses.replace(example_profile(), allowed_apps=[])
        tv, fake, _ = make_tv([], profile=profile)
        with self.assertRaises(TvError):
            tv.apps.open("com.example.player")
        fake.assert_no_calls()

    def test_monkey_abort_is_an_error(self) -> None:
        tv, _, _ = make_tv([(OPEN_TV, ok("** monkey aborted due to error.\n"))])
        with self.assertRaises(TvError):
            tv.apps.open("com.example.player")

    def test_failed_open_raises(self) -> None:
        tv, _, _ = make_tv([(OPEN_TV, fail(1, "", "boom"))])
        with self.assertRaises(TvError):
            tv.apps.open("com.example.player")

    def test_no_install_or_package_management_api(self) -> None:
        tv, _, _ = make_tv([])
        for name in ("install", "uninstall", "enable", "disable"):
            self.assertFalse(hasattr(tv.apps, name), name)


if __name__ == "__main__":
    unittest.main()
