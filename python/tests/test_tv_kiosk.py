#!/usr/bin/env python3
################################################################################
# File: test_tv_kiosk.py
# Path: {PROJECT_ROOT}/python/tests/test_tv_kiosk.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: Tests for the kiosk browser control: loading a URL through the
#              profile's component, bringing it forward, and pushing its settings
#              file, restarting it and checking it is in front.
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

from fake_adb import ANY, cmd, fail, make_tv, ok, shell  # noqa: E402
from shadow_utils.tv import TvError  # noqa: E402

COMPONENT = "com.example.kiosk/.MainActivity"
FRONT = shell("dumpsys activity activities | grep mResumedActivity")
KIOSK_FRONT = ok(f"    mResumedActivity: ActivityRecord{{1a2b u0 {COMPONENT} t1}}\n")
LAUNCHER_FRONT = ok("    mResumedActivity: ActivityRecord{1a2b u0 com.example.launcher/.Home t1}\n")
STARTED = ok(f"Starting: Intent {{ cmp={COMPONENT} }}\n")


class LoadUrl(unittest.TestCase):
    def test_sends_view_intent_to_the_profile_component(self) -> None:
        url = "http://example.test/page"
        command = f"am start -a android.intent.action.VIEW -d {url} -n {COMPONENT}"
        tv, fake, _ = make_tv([(shell(command), STARTED)])
        tv.kiosk.load_url(url)
        fake.assert_done()

    def test_url_with_shell_characters_is_quoted(self) -> None:
        url = "file:///sdcard/p.html?t=a%20b&m=5"
        command = f"am start -a android.intent.action.VIEW -d '{url}' -n {COMPONENT}"
        tv, fake, _ = make_tv([(shell(command), STARTED)])
        tv.kiosk.load_url(url)
        fake.assert_done()

    def test_error_text_with_exit_zero_is_a_failure(self) -> None:
        reply = ok("Error: Activity class {com.example.kiosk/.MainActivity} does not exist.\n")
        tv, _, _ = make_tv([(ANY_AM, reply)])
        with self.assertRaises(TvError):
            tv.kiosk.load_url("http://example.test/")

    def test_bad_urls_are_refused_before_adb(self) -> None:
        tv, fake, _ = make_tv([])
        for bad in ("", "javascript:alert(1)", "http://x\ny", "ftp://example.test/", None, 5):
            with self.assertRaises(TvError):
                tv.kiosk.load_url(bad)  # type: ignore[arg-type]
        fake.assert_no_calls()

    def test_non_zero_exit_raises(self) -> None:
        tv, _, _ = make_tv([(ANY_AM, fail(1, "", "died"))])
        with self.assertRaises(TvError):
            tv.kiosk.load_url("http://example.test/")


ANY_AM = cmd("shell", ANY)


class ToFront(unittest.TestCase):
    def test_starts_the_component(self) -> None:
        tv, fake, _ = make_tv([(shell(f"am start -n {COMPONENT}"), STARTED)])
        tv.kiosk.to_front()
        fake.assert_done()


class PushSettings(unittest.TestCase):
    JSON = '{"example": "value"}'

    def script(self, fronts):
        steps = [
            (cmd("push", ANY, "/sdcard/Download/kiosk-settings.json"), ok("1 file pushed\n")),
            (shell("am force-stop com.example.kiosk"), ok()),
            (shell(f"am start -n {COMPONENT}"), STARTED),
        ]
        return steps + [(FRONT, front) for front in fronts]

    def test_pushes_restarts_and_confirms_the_kiosk_is_in_front(self) -> None:
        tv, fake, _ = make_tv(self.script([KIOSK_FRONT]))
        tv.kiosk.push_settings(self.JSON)
        fake.assert_done()
        self.assertEqual(
            fake.pushed["/sdcard/Download/kiosk-settings.json"], self.JSON.encode("utf-8")
        )

    def test_waits_for_the_kiosk_to_come_forward(self) -> None:
        tv, fake, clock = make_tv(self.script([LAUNCHER_FRONT, KIOSK_FRONT]))
        tv.kiosk.push_settings(self.JSON)
        fake.assert_done()
        self.assertEqual(clock.sleeps, [1.0])

    def test_raises_when_the_kiosk_never_comes_forward(self) -> None:
        tv, fake, _ = make_tv(self.script([LAUNCHER_FRONT] * 3))
        with self.assertRaises(TvError):
            tv.kiosk.push_settings(self.JSON, wait=2)
        fake.assert_done()

    def test_unreadable_front_is_not_taken_as_in_front(self) -> None:
        tv, _, _ = make_tv(self.script([ok("garbage")] * 3))
        with self.assertRaises(TvError):
            tv.kiosk.push_settings(self.JSON, wait=2)

    def test_invalid_json_is_refused_before_adb(self) -> None:
        tv, fake, _ = make_tv([])
        for bad in ("", "{not json", None, 5):
            with self.assertRaises(TvError):
                tv.kiosk.push_settings(bad)  # type: ignore[arg-type]
        fake.assert_no_calls()

    def test_failed_push_raises_and_does_not_restart(self) -> None:
        steps = [(cmd("push", ANY, "/sdcard/Download/kiosk-settings.json"), fail(1, "", "no space"))]
        tv, fake, _ = make_tv(steps)
        with self.assertRaises(TvError):
            tv.kiosk.push_settings(self.JSON)
        self.assertEqual(len(fake.calls), 1)


if __name__ == "__main__":
    unittest.main()
