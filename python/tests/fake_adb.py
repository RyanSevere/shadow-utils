#!/usr/bin/env python3
################################################################################
# File: fake_adb.py
# Path: {PROJECT_ROOT}/python/tests/fake_adb.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: A scripted fake adb runner for the tv tests. It replies from a
#              script of (expected argv, reply) pairs, records every call, raises
#              on an unexpected command, and refuses any call without a positive
#              timeout. Also holds the example device profile and a fake clock.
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
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SERIAL = "tv.example:5555"
ADB = "adb"
ANY = object()


@dataclass(frozen=True)
class Reply:
    returncode: int = 0
    stdout: object = ""
    stderr: str = ""


def ok(stdout="", stderr=""):
    return Reply(0, stdout, stderr)


def fail(returncode=1, stdout="", stderr=""):
    return Reply(returncode, stdout, stderr)


def cmd(*tail):
    """The argv of a device command: adb -s <serial> <tail>."""
    return [ADB, "-s", SERIAL, *tail]


def shell(command):
    return cmd("shell", command)


def exec_out(command):
    return cmd("exec-out", command)


class FakeAdb:
    """An injectable runner. Calls must follow the script, in order."""

    def __init__(self, script=()):
        self.script = list(script)
        self.calls = []
        self.timeouts = []
        self.pushed = {}

    def __call__(self, argv, timeout):
        if (
            timeout is None
            or isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or timeout <= 0
        ):
            raise AssertionError(f"adb call without a positive timeout: {argv!r} {timeout!r}")
        self.calls.append(list(argv))
        self.timeouts.append(timeout)
        if not self.script:
            raise AssertionError(f"unexpected adb command, script is empty: {argv!r}")
        expected, reply = self.script.pop(0)
        if len(expected) != len(argv) or any(
            want is not ANY and want != got for want, got in zip(expected, argv)
        ):
            raise AssertionError(f"unexpected adb command: {argv!r}, wanted {expected!r}")
        if len(argv) > 5 and argv[3] == "push" and Path(argv[4]).is_file():
            self.pushed[argv[5]] = Path(argv[4]).read_bytes()
        if isinstance(reply, BaseException):
            raise reply
        return reply

    def assert_done(self):
        if self.script:
            raise AssertionError(f"script not used up: {self.script!r}")

    def assert_no_calls(self):
        if self.calls:
            raise AssertionError(f"adb was called: {self.calls!r}")


class FakeClock:
    """Injectable sleep and clock; sleeping moves the clock, nothing waits."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def example_profile():
    from shadow_utils.tv import DeviceProfile

    return DeviceProfile(
        launcher_package="com.example.launcher",
        kiosk_component="com.example.kiosk/.MainActivity",
        kiosk_settings_path="/sdcard/Download/kiosk-settings.json",
        allowed_keys=["KEYCODE_DPAD_UP", "KEYCODE_DPAD_DOWN", "KEYCODE_VOLUME_UP", "KEYCODE_MEDIA_PLAY_PAUSE"],
        allowed_apps=["com.example.player", "com.example.launcher"],
        allowed_settings=["global/example_flag", "system/example_timeout"],
    )


def make_tv(script=(), profile=None):
    """Returns (tv, fake_adb, fake_clock)."""
    from shadow_utils.tv import Adb, Tv

    fake = FakeAdb(script)
    clock = FakeClock()
    adb = Adb(SERIAL, runner=fake, timeout=5.0)
    tv = Tv(adb, profile or example_profile(), sleep=clock.sleep, clock=clock.clock)
    return tv, fake, clock
