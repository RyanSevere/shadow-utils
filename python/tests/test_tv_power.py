#!/usr/bin/env python3
################################################################################
# File: test_tv_power.py
# Path: {PROJECT_ROOT}/python/tests/test_tv_power.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: Tests for power: state reads, wake, and the checked sleep that
#              re-reads, retries once and then raises.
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
from shadow_utils.tv import UNKNOWN, TvError  # noqa: E402
from shadow_utils.tv.power import ASLEEP, AWAKE  # noqa: E402

READ = shell("dumpsys power | grep mWakefulness=")
SLEEP_KEY = shell("input keyevent KEYCODE_SLEEP")
WAKE_KEY = shell("input keyevent KEYCODE_WAKEUP")


def wakefulness(word):
    return ok(f"  mWakefulness={word}\n")


class State(unittest.TestCase):
    def test_awake_asleep_and_dozing(self) -> None:
        for word, want in (("Awake", AWAKE), ("Asleep", ASLEEP), ("Dozing", ASLEEP)):
            tv, fake, _ = make_tv([(READ, wakefulness(word))])
            reading = tv.power.state()
            self.assertIs(reading.value, want)
            self.assertEqual(reading.reason, "")
            fake.assert_done()

    def test_garbage_is_unknown_with_the_raw_output(self) -> None:
        tv, _, _ = make_tv([(READ, ok("mWakefulness=Dreaming\n"))])
        reading = tv.power.state()
        self.assertIs(reading.value, UNKNOWN)
        self.assertIn("Dreaming", reading.reason)
        tv, _, _ = make_tv([(READ, ok("total nonsense"))])
        reading = tv.power.state()
        self.assertIs(reading.value, UNKNOWN)
        self.assertIn("total nonsense", reading.reason)

    def test_empty_output_is_unknown(self) -> None:
        tv, _, _ = make_tv([(READ, ok(""))])
        self.assertIs(tv.power.state().value, UNKNOWN)

    def test_non_zero_exit_is_unknown(self) -> None:
        tv, _, _ = make_tv([(READ, fail(1, "", "error: device offline"))])
        reading = tv.power.state()
        self.assertIs(reading.value, UNKNOWN)
        self.assertIn("device offline", reading.reason)

    def test_timeout_and_missing_adb_are_unknown(self) -> None:
        for error in (TvError("timed out after 5s"), TvError("adb binary not found")):
            tv, _, _ = make_tv([(READ, error)])
            self.assertIs(tv.power.state().value, UNKNOWN)


class Wake(unittest.TestCase):
    def test_wake_sends_the_wakeup_key(self) -> None:
        tv, fake, _ = make_tv([(WAKE_KEY, ok())])
        tv.power.wake()
        fake.assert_done()

    def test_wake_failure_raises(self) -> None:
        tv, _, _ = make_tv([(WAKE_KEY, fail(1, "", "closed"))])
        with self.assertRaises(TvError):
            tv.power.wake()


class Sleep(unittest.TestCase):
    def test_already_asleep_presses_no_key(self) -> None:
        tv, fake, _ = make_tv([(READ, wakefulness("Asleep"))])
        tv.power.sleep()
        fake.assert_done()
        self.assertEqual(len(fake.calls), 1)

    def test_awake_then_asleep_after_the_wait(self) -> None:
        tv, fake, clock = make_tv(
            [(READ, wakefulness("Awake")), (SLEEP_KEY, ok()), (READ, wakefulness("Asleep"))]
        )
        tv.power.sleep(wait=3)
        fake.assert_done()
        self.assertEqual(clock.sleeps, [3])

    def test_retries_once_then_succeeds(self) -> None:
        tv, fake, clock = make_tv(
            [
                (READ, wakefulness("Awake")),
                (SLEEP_KEY, ok()),
                (READ, wakefulness("Awake")),
                (SLEEP_KEY, ok()),
                (READ, wakefulness("Asleep")),
            ]
        )
        tv.power.sleep(wait=2)
        fake.assert_done()
        self.assertEqual(clock.sleeps, [2, 2])

    def test_still_awake_after_the_retry_raises(self) -> None:
        tv, fake, _ = make_tv(
            [
                (READ, wakefulness("Awake")),
                (SLEEP_KEY, ok()),
                (READ, wakefulness("Awake")),
                (SLEEP_KEY, ok()),
                (READ, wakefulness("Awake")),
            ]
        )
        with self.assertRaises(TvError):
            tv.power.sleep(wait=1)
        fake.assert_done()

    def test_unreadable_after_the_retry_raises_not_returns(self) -> None:
        tv, _, _ = make_tv(
            [
                (READ, wakefulness("Awake")),
                (SLEEP_KEY, ok()),
                (READ, ok("garbage")),
                (SLEEP_KEY, ok()),
                (READ, ok("garbage")),
            ]
        )
        with self.assertRaises(TvError):
            tv.power.sleep(wait=1)

    def test_negative_wait_is_refused_before_adb(self) -> None:
        tv, fake, _ = make_tv([])
        with self.assertRaises(TvError):
            tv.power.sleep(wait=-1)
        fake.assert_no_calls()


if __name__ == "__main__":
    unittest.main()
