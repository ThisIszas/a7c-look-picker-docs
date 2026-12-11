# -*- coding: utf-8 -*-
"""Regression test for the focus bracket number formatter.

The formatter lives in a freestanding ARM source file that cannot run on the
host, but the bug it had (a wrong shift in the division by reciprocal) broke
the camera on real hardware, so the arithmetic is checked here:

  * the shift used with 0xCCCCCCCD must be 35 (32 makes the quotient eight
    times too big, the remainder negative and the loop unbounded),
  * the loop must be bounded (tmp[12] can hold ten digits at most),
  * the algorithm must reproduce str(v) for a wide range of values.
"""
import pathlib
import re
import sys
import unittest

SRC = pathlib.Path(__file__).resolve().parents[1] / "src/mods/focus_bracket/a7c_fb_sony_backend.c"


def read_source():
    text = SRC.read_text(encoding="utf-8")
    m = re.search(r"static uint32_t fb_u32_str\(uint32_t v, char \*out\)(.*?)\n\}", text, re.S)
    assert m, "fb_u32_str not found in %s" % SRC
    return m.group(1)


class FocusBracketNumberFormat(unittest.TestCase):
    def setUp(self):
        self.body = read_source()

    def test_shift_is_35(self):
        shifts = re.findall(r"0xCCCCCCCDull\) >> (\d+)", self.body)
        self.assertTrue(shifts, "the reciprocal constant is not used any more")
        self.assertEqual(shifts, ["35"], "the reciprocal shift must be 35")

    def test_loop_is_bounded(self):
        self.assertRegex(self.body, r"n < 10u", "the digit loop must be bounded")
        self.assertRegex(self.body, r"char tmp\[12\]", "the scratch buffer must stay tmp[12]")

    def test_algorithm_matches_str(self):
        shift = int(re.search(r"0xCCCCCCCDull\) >> (\d+)", self.body).group(1))

        def fmt(v):
            if v == 0:
                return "0"
            tmp = []
            n = 0
            while v and n < 10:
                q = (v * 0xCCCCCCCD) >> shift
                r = v - q * 10
                tmp.append(chr(ord("0") + r))
                v = q
                n += 1
            return "".join(reversed(tmp))

        values = list(range(0, 50000)) + [10 ** i for i in range(1, 10)]
        values += [2 ** 32 - 1, 2 ** 31, 3000, 30000, 65535, 65536]
        for v in values:
            self.assertEqual(fmt(v), str(v), "value %d" % v)


if __name__ == "__main__":
    unittest.main()
