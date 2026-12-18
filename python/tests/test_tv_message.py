#!/usr/bin/env python3
################################################################################
# File: test_tv_message.py
# Path: {PROJECT_ROOT}/python/tests/test_tv_message.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-18
# Description: Tests for the on-screen message: input limits, the page protocol
#              (colour signals read by pixel), show, watch outcomes and restore.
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


import shlex
import struct
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fake_adb import ANY, cmd, exec_out, fail, make_tv, ok, shell  # noqa: E402
from shadow_utils.tv import NONE, UNKNOWN, TvError  # noqa: E402
from shadow_utils.tv.message import (  # noqa: E402
    DEVICE_PAGE_PATH,
    DISMISSED,
    FAILED,
    LEFT,
    SHOWING,
    TIMED_OUT,
    TV_OFF,
    Before,
    Outcome,
    classify,
    page_html,
)
from shadow_utils.tv.power import ASLEEP, AWAKE  # noqa: E402

COMPONENT = "com.example.kiosk/.MainActivity"
POWER = shell("dumpsys power | grep mWakefulness=")
FRONT = shell("dumpsys activity activities | grep mResumedActivity")
WAKE_KEY = shell("input keyevent KEYCODE_WAKEUP")
HEADER_READ = exec_out("screencap | head -c 12")
PIXEL_READ = exec_out(f"screencap | head -c {12 + (100 * 3840 + 100 + 1) * 4}")
HEADER = struct.pack("<III", 3840, 2160, 1)

SHOWING_RGB = (11, 29, 58, 255)
DISMISSED_RGB = (0, 0, 0, 255)
TIMED_OUT_RGB = (0, 0, 20, 255)


def pixel_steps(rgba):
    body = b"\x00" * ((100 * 3840 + 100) * 4) + bytes(rgba)
    return [(HEADER_READ, ok(HEADER)), (PIXEL_READ, ok(HEADER + body))]


def power_step(word):
    return (POWER, ok(f"  mWakefulness={word}\n"))


def front_step(package):
    text = f"    mResumedActivity: ActivityRecord{{1a2b u0 {package}/.Main t1}}\n"
    return (FRONT, ok(text))


def poll_steps(rgba, package="com.example.kiosk"):
    return [power_step("Awake"), front_step(package), *pixel_steps(rgba)]


class Limits(unittest.TestCase):
    def show_steps(self):
        return [
            (WAKE_KEY, ok()),
            (cmd("push", ANY, DEVICE_PAGE_PATH), ok()),
            (cmd("shell", ANY), ok("Starting: Intent\n")),
            *pixel_steps(SHOWING_RGB),
        ]

    def test_ascii_length_boundaries_are_unchanged(self) -> None:
        tv, fake, _ = make_tv(self.show_steps())
        tv.message.show("x" * 280, 5)
        fake.assert_done()
        tv, fake, _ = make_tv([])
        with self.assertRaises(TvError):
            tv.message.show("x" * 281, 5)
        fake.assert_no_calls()

    def test_text_length_boundaries(self) -> None:
        tv, fake, _ = make_tv(self.show_steps())
        tv.message.show("x" * 280, 5)
        fake.assert_done()
        tv, fake, _ = make_tv([])
        for bad in ("x" * 281, "", "   ", None, 5):
            with self.assertRaises(TvError):
                tv.message.show(bad, 5)  # type: ignore[arg-type]
        fake.assert_no_calls()

    def test_limit_is_counted_in_utf16_units_as_the_page_counts_them(self) -> None:
        # An emoji outside the Basic Multilingual Plane is one code point but two
        # UTF-16 units; the page's .slice(0, 280) counts units.
        emoji = "\U0001F600"
        tv, fake, _ = make_tv(self.show_steps())
        tv.message.show(emoji * 140, 5)
        fake.assert_done()
        tv, fake, _ = make_tv([])
        with self.assertRaises(TvError):
            tv.message.show(emoji * 141, 5)
        fake.assert_no_calls()

    def test_minutes_boundaries(self) -> None:
        for good in (1, 120):
            tv, fake, _ = make_tv(self.show_steps())
            tv.message.show("hi", good)
            fake.assert_done()
        tv, fake, _ = make_tv([])
        for bad in (0, 121, -1, 1.5, "5", None, True):
            with self.assertRaises(TvError):
                tv.message.show("hi", bad)  # type: ignore[arg-type]
        fake.assert_no_calls()


class Page(unittest.TestCase):
    def test_page_goes_where_the_kiosk_can_read_it_without_storage_permission(self) -> None:
        # A kiosk browser opens a file:// page under /data/local/tmp/ with no
        # storage permission; a page under /sdcard needs that permission.
        self.assertTrue(DEVICE_PAGE_PATH.startswith("/data/local/tmp/"), DEVICE_PAGE_PATH)

    def test_page_ships_as_package_data_and_holds_the_protocol(self) -> None:
        html = page_html()
        for colour in ("#0b1d3a", "#c2410c", "#000014"):
            self.assertIn(colour, html)
        self.assertIn("textContent", html)
        self.assertIn("280", html)
        self.assertNotIn("innerHTML", html)
        self.assertNotIn("console.log", html)

    def test_classify_rules(self) -> None:
        self.assertEqual(classify(SHOWING_RGB), SHOWING)
        self.assertEqual(classify((194, 65, 12, 255)), SHOWING)
        self.assertEqual(classify(TIMED_OUT_RGB), TIMED_OUT)
        self.assertEqual(classify(DISMISSED_RGB), DISMISSED)
        self.assertEqual(classify((0, 0, 9, 255)), DISMISSED)
        self.assertEqual(classify((10, 10, 10, 255)), TIMED_OUT)
        self.assertEqual(classify((10, 10, 11, 255)), SHOWING)


class Show(unittest.TestCase):
    TEXT = 'He said "hi" & left 100% <b>café</b> — ok'

    def test_flow_and_percent_encoding(self) -> None:
        steps = [
            (WAKE_KEY, ok()),
            (cmd("push", ANY, DEVICE_PAGE_PATH), ok("1 file pushed\n")),
            (cmd("shell", ANY), ok("Starting: Intent\n")),
            *pixel_steps(SHOWING_RGB),
        ]
        tv, fake, _ = make_tv(steps)
        tv.message.show(self.TEXT, 7)
        fake.assert_done()
        self.assertEqual(fake.pushed[DEVICE_PAGE_PATH], page_html().encode("utf-8"))
        words = shlex.split(fake.calls[2][4])
        self.assertEqual(words[:3], ["am", "start", "-a"])
        self.assertEqual(words[words.index("-n") + 1], COMPONENT)
        url = words[words.index("-d") + 1]
        self.assertTrue(url.startswith("file://" + DEVICE_PAGE_PATH + "?"))
        for raw in ('"', "&hi", "<", " ", "é"):
            self.assertNotIn(raw, url.split("?", 1)[1].split("&m=")[0])
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["t"], [self.TEXT])
        self.assertEqual(query["m"], ["7"])

    def test_not_confirmed_showing_raises(self) -> None:
        steps = [
            (WAKE_KEY, ok()),
            (cmd("push", ANY, DEVICE_PAGE_PATH), ok()),
            (cmd("shell", ANY), ok("Starting: Intent\n")),
            *pixel_steps(DISMISSED_RGB),
            *pixel_steps(DISMISSED_RGB),
            *pixel_steps(DISMISSED_RGB),
        ]
        tv, fake, _ = make_tv(steps)
        with self.assertRaises(TvError):
            tv.message.show("hi", 5, confirm_wait=2, poll=1)
        fake.assert_done()

    def test_unreadable_screen_does_not_confirm(self) -> None:
        steps = [
            (WAKE_KEY, ok()),
            (cmd("push", ANY, DEVICE_PAGE_PATH), ok()),
            (cmd("shell", ANY), ok("Starting: Intent\n")),
            *[(HEADER_READ, fail(1, b"", "offline"))] * 3,
        ]
        tv, _, _ = make_tv(steps)
        with self.assertRaises(TvError):
            tv.message.show("hi", 5, confirm_wait=2, poll=1)

    def test_a_failed_wake_raises_before_anything_else(self) -> None:
        tv, fake, _ = make_tv([(WAKE_KEY, fail(1, "", "closed"))])
        with self.assertRaises(TvError):
            tv.message.show("hi", 5)
        self.assertEqual(len(fake.calls), 1)


class Watch(unittest.TestCase):
    def test_dismissed(self) -> None:
        tv, fake, _ = make_tv(poll_steps(SHOWING_RGB) + poll_steps(DISMISSED_RGB))
        seen = []
        outcome = tv.message.watch(5, poll=2, on_poll=seen.append)
        self.assertEqual(outcome.kind, DISMISSED)
        self.assertEqual([o.kind for o in seen], [SHOWING])
        fake.assert_done()

    def test_timed_out(self) -> None:
        tv, _, _ = make_tv(poll_steps(TIMED_OUT_RGB))
        self.assertEqual(tv.message.watch(5).kind, TIMED_OUT)

    def test_tv_off(self) -> None:
        tv, fake, _ = make_tv([power_step("Asleep")])
        self.assertEqual(tv.message.watch(5).kind, TV_OFF)
        fake.assert_done()

    def test_dozing_counts_as_tv_off(self) -> None:
        tv, _, _ = make_tv([power_step("Dozing")])
        self.assertEqual(tv.message.watch(5).kind, TV_OFF)

    def test_left_when_another_app_is_in_front(self) -> None:
        tv, fake, _ = make_tv([power_step("Awake"), front_step("com.example.player")])
        outcome = tv.message.watch(5)
        self.assertEqual(outcome.kind, LEFT)
        self.assertIn("com.example.player", outcome.reason)
        fake.assert_done()

    def test_nothing_in_front_while_awake_is_left(self) -> None:
        tv, _, _ = make_tv([power_step("Awake"), (FRONT, fail(1, "", ""))])
        self.assertEqual(tv.message.watch(5).kind, LEFT)

    def test_repeated_unreadable_reads_fail(self) -> None:
        tv, fake, clock = make_tv([(POWER, ok("garbage")), (POWER, ok("garbage"))])
        outcome = tv.message.watch(5, poll=3, max_unknown=2)
        self.assertEqual(outcome.kind, FAILED)
        self.assertIn("garbage", outcome.reason)
        self.assertEqual(clock.sleeps, [3])
        fake.assert_done()

    def test_a_good_poll_resets_the_unknown_count(self) -> None:
        steps = [
            (POWER, ok("garbage")),
            *poll_steps(SHOWING_RGB),
            (POWER, ok("garbage")),
            *poll_steps(DISMISSED_RGB),
        ]
        tv, fake, _ = make_tv(steps)
        self.assertEqual(tv.message.watch(5, max_unknown=2).kind, DISMISSED)
        fake.assert_done()

    def test_unreadable_pixel_counts_as_unknown_not_dismissed(self) -> None:
        steps = [
            power_step("Awake"),
            front_step("com.example.kiosk"),
            (HEADER_READ, fail(1, b"", "offline")),
        ]
        tv, _, _ = make_tv(steps)
        outcome = tv.message.watch(5, max_unknown=1)
        self.assertEqual(outcome.kind, FAILED)

    def test_still_showing_past_the_deadline_fails(self) -> None:
        tv, fake, _ = make_tv(poll_steps(SHOWING_RGB) + poll_steps(SHOWING_RGB))
        outcome = tv.message.watch(1, poll=60, grace=0)
        self.assertEqual(outcome.kind, FAILED)
        self.assertIn("deadline", outcome.reason)
        fake.assert_done()

    def test_replaced_is_never_produced(self) -> None:
        kinds = {DISMISSED, TIMED_OUT, TV_OFF, LEFT, FAILED, SHOWING}
        self.assertNotIn("replaced", kinds)

    def test_bad_arguments_are_refused_before_adb(self) -> None:
        tv, fake, _ = make_tv([])
        for kwargs in ({"minutes": 0}, {"minutes": 5, "poll": 0}, {"minutes": 5, "max_unknown": 0}):
            with self.assertRaises(TvError):
                tv.message.watch(**kwargs)
        fake.assert_no_calls()


class Capture(unittest.TestCase):
    def test_reads_power_and_front(self) -> None:
        tv, _, _ = make_tv([power_step("Awake"), front_step("com.example.player")])
        before = tv.message.capture(kiosk_url="http://example.test/x")
        self.assertEqual(before, Before(AWAKE, "com.example.player", "http://example.test/x"))

    def test_unreadable_state_is_kept_as_unknown(self) -> None:
        tv, _, _ = make_tv([(POWER, ok("garbage")), (FRONT, ok("garbage"))])
        before = tv.message.capture()
        self.assertIs(before.power, UNKNOWN)
        self.assertIs(before.front, UNKNOWN)


class Restore(unittest.TestCase):
    HOME = shell("input keyevent KEYCODE_HOME")

    def test_does_nothing_after_tv_off_or_left(self) -> None:
        for kind in (TV_OFF, LEFT):
            tv, fake, _ = make_tv([])
            acted = tv.message.restore(Before(AWAKE, "com.example.player"), Outcome(kind))
            self.assertFalse(acted)
            fake.assert_no_calls()

    def test_asleep_goes_back_to_sleep_checked(self) -> None:
        steps = [
            power_step("Awake"),
            (shell("input keyevent KEYCODE_SLEEP"), ok()),
            power_step("Asleep"),
        ]
        tv, fake, _ = make_tv(steps)
        self.assertTrue(tv.message.restore(Before(ASLEEP, NONE), Outcome(DISMISSED)))
        fake.assert_done()

    def test_asleep_that_stays_awake_raises(self) -> None:
        steps = [
            power_step("Awake"),
            (shell("input keyevent KEYCODE_SLEEP"), ok()),
            power_step("Awake"),
            (shell("input keyevent KEYCODE_SLEEP"), ok()),
            power_step("Awake"),
        ]
        tv, _, _ = make_tv(steps)
        with self.assertRaises(TvError):
            tv.message.restore(Before(ASLEEP, NONE), Outcome(TIMED_OUT))

    def test_another_app_is_reopened(self) -> None:
        launch = shell("monkey -p com.example.player -c android.intent.category.LEANBACK_LAUNCHER 1")
        tv, fake, _ = make_tv([(launch, ok("Events injected: 1\n"))])
        tv.message.restore(Before(AWAKE, "com.example.player"), Outcome(DISMISSED))
        fake.assert_done()

    def test_home_screen_goes_home(self) -> None:
        tv, fake, _ = make_tv([(self.HOME, ok())])
        tv.message.restore(Before(AWAKE, "com.example.launcher"), Outcome(DISMISSED))
        fake.assert_done()

    def test_kiosk_goes_back_to_its_previous_page(self) -> None:
        url = "http://example.test/dash"
        command = f"am start -a android.intent.action.VIEW -d {url} -n {COMPONENT}"
        tv, fake, _ = make_tv([(shell(command), ok("Starting: Intent\n"))])
        tv.message.restore(Before(AWAKE, "com.example.kiosk", url), Outcome(DISMISSED))
        fake.assert_done()

    def test_kiosk_without_a_recorded_page_is_refused(self) -> None:
        tv, fake, _ = make_tv([])
        with self.assertRaises(TvError):
            tv.message.restore(Before(AWAKE, "com.example.kiosk"), Outcome(DISMISSED))
        fake.assert_no_calls()

    def test_unknown_before_state_is_refused_not_guessed(self) -> None:
        tv, fake, _ = make_tv([])
        for before in (Before(UNKNOWN, NONE), Before(AWAKE, UNKNOWN)):
            with self.assertRaises(TvError):
                tv.message.restore(before, Outcome(DISMISSED))
        fake.assert_no_calls()

    def test_app_outside_the_allowlist_is_refused(self) -> None:
        tv, fake, _ = make_tv([])
        with self.assertRaises(TvError):
            tv.message.restore(Before(AWAKE, "com.example.other"), Outcome(DISMISSED))
        fake.assert_no_calls()


if __name__ == "__main__":
    unittest.main()
