#!/usr/bin/env python3
################################################################################
# File: test_tv_adb.py
# Path: {PROJECT_ROOT}/python/tests/test_tv_adb.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: Tests for the adb wrapper: connect judged on its output text, a
#              timeout on every call, -s on every command, non-zero shell exits
#              as errors, and the default runner's failure mapping.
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


import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fake_adb import ADB, SERIAL, FakeAdb, cmd, exec_out, fail, ok, shell  # noqa: E402
from shadow_utils.tv import Adb, TvError  # noqa: E402
from shadow_utils.tv.adb import subprocess_runner  # noqa: E402


def adb_with(script):
    fake = FakeAdb(script)
    return Adb(SERIAL, runner=fake, timeout=5.0), fake


class Connect(unittest.TestCase):
    def test_connected_is_success(self) -> None:
        adb, fake = adb_with([([ADB, "connect", SERIAL], ok(f"connected to {SERIAL}\n"))])
        adb.connect()
        fake.assert_done()

    def test_already_connected_is_success(self) -> None:
        adb, _ = adb_with([([ADB, "connect", SERIAL], ok(f"already connected to {SERIAL}\n"))])
        adb.connect()

    def test_cannot_connect_with_exit_zero_is_a_failure(self) -> None:
        text = f"cannot connect to {SERIAL}: A connection attempt failed (10060)\n"
        adb, _ = adb_with([([ADB, "connect", SERIAL], ok(text))])
        with self.assertRaises(TvError) as caught:
            adb.connect()
        self.assertIn("cannot connect", str(caught.exception))
        self.assertEqual(caught.exception.returncode, 0)

    def test_empty_output_is_a_failure(self) -> None:
        adb, _ = adb_with([([ADB, "connect", SERIAL], ok(""))])
        with self.assertRaises(TvError):
            adb.connect()


class Shell(unittest.TestCase):
    def test_every_command_carries_the_serial_and_a_timeout(self) -> None:
        adb, fake = adb_with([(shell("echo hi"), ok("hi\n"))])
        self.assertEqual(adb.shell("echo hi"), "hi\n")
        self.assertEqual(fake.calls[0][:3], [ADB, "-s", SERIAL])
        self.assertEqual(fake.timeouts, [5.0])

    def test_per_call_timeout_overrides_the_default(self) -> None:
        adb, fake = adb_with([(shell("true"), ok())])
        adb.shell("true", timeout=2)
        self.assertEqual(fake.timeouts, [2])

    def test_non_positive_timeout_is_refused_before_the_runner(self) -> None:
        adb, fake = adb_with([])
        for bad in (0, -1, True):
            with self.assertRaises(TvError):
                adb.shell("true", timeout=bad)
        fake.assert_no_calls()

    def test_non_positive_default_timeout_is_refused(self) -> None:
        for bad in (0, -3, None, "5"):
            with self.assertRaises(TvError):
                Adb(SERIAL, runner=FakeAdb(), timeout=bad)

    def test_non_zero_exit_raises_naming_command_code_and_output(self) -> None:
        adb, _ = adb_with([(shell("false"), fail(1, "", "boom"))])
        with self.assertRaises(TvError) as caught:
            adb.shell("false")
        error = caught.exception
        self.assertEqual(error.returncode, 1)
        self.assertIn("false", error.command)
        self.assertIn("boom", error.output)
        text = str(error)
        self.assertIn("1", text)
        self.assertIn("boom", text)

    def test_the_fake_refuses_a_call_without_a_timeout(self) -> None:
        with self.assertRaises(AssertionError):
            FakeAdb([(["x"], ok())])(["x"], None)
        with self.assertRaises(AssertionError):
            FakeAdb([(["x"], ok())])(["x"], 0)

    def test_unexpected_command_raises_in_the_fake(self) -> None:
        adb, _ = adb_with([(shell("a"), ok())])
        with self.assertRaises(AssertionError):
            adb.shell("b")

    def test_invalid_serial_is_refused(self) -> None:
        for bad in ("", " ", "a b", "x;y", None):
            with self.assertRaises(TvError):
                Adb(bad, runner=FakeAdb())


class ExecOutAndPush(unittest.TestCase):
    def test_exec_out_returns_bytes(self) -> None:
        adb, _ = adb_with([(exec_out("screencap"), ok(b"\x00\x01\xff"))])
        self.assertEqual(adb.exec_out("screencap"), b"\x00\x01\xff")

    def test_exec_out_refuses_text_output(self) -> None:
        adb, _ = adb_with([(exec_out("screencap"), ok("text"))])
        with self.assertRaises(TvError):
            adb.exec_out("screencap")

    def test_push_argv_and_failure(self) -> None:
        adb, fake = adb_with([(cmd("push", "/tmp/a", "/sdcard/a"), ok())])
        adb.push("/tmp/a", "/sdcard/a")
        fake.assert_done()
        adb, _ = adb_with([(cmd("push", "/tmp/a", "/sdcard/a"), fail(1, "", "no space"))])
        with self.assertRaises(TvError) as caught:
            adb.push("/tmp/a", "/sdcard/a")
        self.assertIn("no space", str(caught.exception))


class DefaultRunner(unittest.TestCase):
    def test_wraps_subprocess_run_with_a_timeout(self) -> None:
        with mock.patch("shadow_utils.tv.adb.subprocess.run") as run:
            subprocess_runner([ADB, "devices"], 7)
        args, kwargs = run.call_args
        self.assertEqual(args[0], [ADB, "devices"])
        self.assertEqual(kwargs["timeout"], 7)
        self.assertTrue(kwargs["capture_output"])
        self.assertTrue(kwargs["text"])

    def test_exec_out_is_captured_as_bytes(self) -> None:
        with mock.patch("shadow_utils.tv.adb.subprocess.run") as run:
            subprocess_runner(cmd("exec-out", "screencap"), 7)
        self.assertFalse(run.call_args.kwargs["text"])

    def test_missing_binary_becomes_tv_error(self) -> None:
        with mock.patch("shadow_utils.tv.adb.subprocess.run", side_effect=FileNotFoundError("adb")):
            with self.assertRaises(TvError) as caught:
                subprocess_runner([ADB, "devices"], 7)
        self.assertIn("not found", str(caught.exception))

    def test_timeout_becomes_tv_error(self) -> None:
        expired = subprocess.TimeoutExpired([ADB], 7)
        with mock.patch("shadow_utils.tv.adb.subprocess.run", side_effect=expired):
            with self.assertRaises(TvError) as caught:
                subprocess_runner([ADB, "devices"], 7)
        self.assertIn("timed out", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
