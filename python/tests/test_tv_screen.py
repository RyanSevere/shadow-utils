#!/usr/bin/env python3
################################################################################
# File: test_tv_screen.py
# Path: {PROJECT_ROOT}/python/tests/test_tv_screen.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: Tests for the screen reads: the size from the 12-byte screencap
#              header, never wm size, and single RGBA pixels with bounds checks.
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


import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fake_adb import exec_out, fail, make_tv, ok  # noqa: E402
from shadow_utils.tv import UNKNOWN, TvError  # noqa: E402

HEADER_READ = exec_out("screencap | head -c 12")


def header(width=3840, height=2160, fmt=1):
    return struct.pack("<III", width, height, fmt)


def pixel_read(width, x, y):
    return exec_out(f"screencap | head -c {12 + (y * width + x + 1) * 4}")


def pixel_bytes(width, x, y, rgba, fmt=1, height=2160):
    body = b"\x00" * ((y * width + x) * 4) + bytes(rgba)
    return header(width, height, fmt) + body


class Size(unittest.TestCase):
    def test_reads_the_header_not_wm_size(self) -> None:
        tv, fake, _ = make_tv([(HEADER_READ, ok(header(3840, 2160)))])
        reading = tv.screen.size()
        self.assertEqual(reading.value, (3840, 2160))
        fake.assert_done()
        self.assertNotIn("wm size", " ".join(fake.calls[0]))

    def test_short_header_is_unknown(self) -> None:
        tv, _, _ = make_tv([(HEADER_READ, ok(b"\x01\x02\x03"))])
        reading = tv.screen.size()
        self.assertIs(reading.value, UNKNOWN)
        self.assertNotEqual(reading.reason, "")

    def test_implausible_header_is_unknown(self) -> None:
        for raw in (header(0, 0), header(3840, 0), header(10**9, 2160), b"hello world!"):
            tv, _, _ = make_tv([(HEADER_READ, ok(raw))])
            self.assertIs(tv.screen.size().value, UNKNOWN, raw)

    def test_failure_and_timeout_are_unknown(self) -> None:
        for reply in (fail(1, b"", "device offline"), TvError("timed out after 5s"), ok("text")):
            tv, _, _ = make_tv([(HEADER_READ, reply)])
            self.assertIs(tv.screen.size().value, UNKNOWN)


class Pixel(unittest.TestCase):
    def test_reads_one_rgba_pixel(self) -> None:
        tv, fake, _ = make_tv(
            [
                (HEADER_READ, ok(header(3840, 2160))),
                (pixel_read(3840, 100, 100), ok(pixel_bytes(3840, 100, 100, (11, 29, 58, 255)))),
            ]
        )
        self.assertEqual(tv.screen.pixel(100, 100).value, (11, 29, 58, 255))
        fake.assert_done()

    def test_offset_uses_the_real_width_from_the_header(self) -> None:
        tv, _, _ = make_tv(
            [
                (HEADER_READ, ok(header(1920, 1080))),
                (pixel_read(1920, 5, 2), ok(pixel_bytes(1920, 5, 2, (1, 2, 3, 4), height=1080))),
            ]
        )
        self.assertEqual(tv.screen.pixel(5, 2).value, (1, 2, 3, 4))

    def test_outside_the_framebuffer_is_refused_before_reading_pixels(self) -> None:
        tv, fake, _ = make_tv([(HEADER_READ, ok(header(3840, 2160)))])
        with self.assertRaises(TvError):
            tv.screen.pixel(3840, 0)
        self.assertEqual(len(fake.calls), 1)
        tv, fake, _ = make_tv([(HEADER_READ, ok(header(3840, 2160)))])
        with self.assertRaises(TvError):
            tv.screen.pixel(0, 2160)

    def test_negative_or_non_integer_coordinates_are_refused_before_adb(self) -> None:
        tv, fake, _ = make_tv([])
        for x, y in ((-1, 0), (0, -1), (1.5, 0), ("1", 0), (True, 0)):
            with self.assertRaises(TvError):
                tv.screen.pixel(x, y)  # type: ignore[arg-type]
        fake.assert_no_calls()

    def test_unreadable_size_makes_the_pixel_unknown(self) -> None:
        tv, _, _ = make_tv([(HEADER_READ, fail(1, b"", "offline"))])
        reading = tv.screen.pixel(100, 100)
        self.assertIs(reading.value, UNKNOWN)
        self.assertNotEqual(reading.reason, "")

    def test_truncated_pixel_data_is_unknown(self) -> None:
        tv, _, _ = make_tv(
            [
                (HEADER_READ, ok(header(3840, 2160))),
                (pixel_read(3840, 100, 100), ok(header(3840, 2160) + b"\x00" * 10)),
            ]
        )
        self.assertIs(tv.screen.pixel(100, 100).value, UNKNOWN)

    def test_unsupported_pixel_format_is_unknown(self) -> None:
        tv, _, _ = make_tv(
            [
                (HEADER_READ, ok(header(3840, 2160, fmt=4))),
            ]
        )
        reading = tv.screen.pixel(100, 100)
        self.assertIs(reading.value, UNKNOWN)
        self.assertIn("format", reading.reason)

    def test_failed_pixel_read_is_unknown(self) -> None:
        tv, _, _ = make_tv(
            [
                (HEADER_READ, ok(header(3840, 2160))),
                (pixel_read(3840, 100, 100), TvError("timed out after 5s")),
            ]
        )
        self.assertIs(tv.screen.pixel(100, 100).value, UNKNOWN)


if __name__ == "__main__":
    unittest.main()
