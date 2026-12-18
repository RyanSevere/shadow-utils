#!/usr/bin/env python3
################################################################################
# File: test_tv_settings.py
# Path: {PROJECT_ROOT}/python/tests/test_tv_settings.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-18
# Description: Tests for Android settings: null is UNSET, an unreadable value is
#              UNKNOWN, and put and delete are limited to the profile's list.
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
from shadow_utils.tv import UNKNOWN, UNSET, TvError  # noqa: E402

GET = shell("settings get global example_flag")


class Get(unittest.TestCase):
    def test_value(self) -> None:
        tv, _, _ = make_tv([(GET, ok("1\n"))])
        reading = tv.settings.get("global", "example_flag")
        self.assertEqual(reading.value, "1")
        self.assertEqual(reading.reason, "")

    def test_null_is_unset(self) -> None:
        tv, _, _ = make_tv([(GET, ok("null\n"))])
        self.assertIs(tv.settings.get("global", "example_flag").value, UNSET)

    def test_empty_garbage_failure_and_timeout_are_unknown(self) -> None:
        replies = (
            ok(""),
            ok("line one\nline two\n"),
            fail(1, "", "Error: nope"),
            TvError("timed out after 5s"),
        )
        for reply in replies:
            tv, _, _ = make_tv([(GET, reply)])
            reading = tv.settings.get("global", "example_flag")
            self.assertIs(reading.value, UNKNOWN)
            self.assertNotEqual(reading.reason, "")

    def test_garbage_reason_carries_the_raw_output(self) -> None:
        tv, _, _ = make_tv([(GET, ok("line one\nline two\n"))])
        self.assertIn("line two", tv.settings.get("global", "example_flag").reason)

    def test_bad_namespace_or_key_is_refused_before_adb(self) -> None:
        tv, fake, _ = make_tv([])
        for namespace, key in (("bogus", "k"), ("global", ""), ("global", "a b"), ("global", "a;b")):
            with self.assertRaises(TvError):
                tv.settings.get(namespace, key)
        fake.assert_no_calls()

    def test_get_is_not_limited_to_the_allowlist(self) -> None:
        tv, fake, _ = make_tv([(shell("settings get secure other_key"), ok("x\n"))])
        self.assertEqual(tv.settings.get("secure", "other_key").value, "x")
        fake.assert_done()


class PutAndDelete(unittest.TestCase):
    def test_put_allowed(self) -> None:
        tv, fake, _ = make_tv([(shell("settings put global example_flag 1"), ok())])
        tv.settings.put("global", "example_flag", "1")
        fake.assert_done()

    def test_put_quotes_the_value(self) -> None:
        tv, fake, _ = make_tv([(shell("settings put system example_timeout 'a b; c'"), ok())])
        tv.settings.put("system", "example_timeout", "a b; c")
        fake.assert_done()

    def test_put_and_delete_outside_the_allowlist_are_refused_before_adb(self) -> None:
        tv, fake, _ = make_tv([])
        with self.assertRaises(TvError):
            tv.settings.put("global", "other_key", "1")
        with self.assertRaises(TvError):
            tv.settings.put("secure", "example_flag", "1")
        with self.assertRaises(TvError):
            tv.settings.delete("global", "other_key")
        fake.assert_no_calls()

    def test_empty_allowlist_refuses_put_and_delete_before_adb(self) -> None:
        profile = dataclasses.replace(example_profile(), allowed_settings=[])
        tv, fake, _ = make_tv([], profile=profile)
        with self.assertRaises(TvError):
            tv.settings.put("global", "example_flag", "1")
        with self.assertRaises(TvError):
            tv.settings.delete("global", "example_flag")
        fake.assert_no_calls()

    def test_put_refuses_empty_or_multiline_values(self) -> None:
        tv, fake, _ = make_tv([])
        for bad in ("", "a\nb", None, 3):
            with self.assertRaises(TvError):
                tv.settings.put("global", "example_flag", bad)  # type: ignore[arg-type]
        fake.assert_no_calls()

    def test_delete_allowed(self) -> None:
        tv, fake, _ = make_tv([(shell("settings delete global example_flag"), ok("1\n"))])
        tv.settings.delete("global", "example_flag")
        fake.assert_done()

    def test_failed_write_raises(self) -> None:
        tv, _, _ = make_tv([(shell("settings put global example_flag 1"), fail(1, "", "denied"))])
        with self.assertRaises(TvError) as caught:
            tv.settings.put("global", "example_flag", "1")
        self.assertIn("denied", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
