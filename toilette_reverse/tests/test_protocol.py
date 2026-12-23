"""Tests for the frame builders and the completeness of the code table.

Run with:  python3 -m unittest discover -s tests -v
"""

import unittest
from pathlib import Path

from toilet_re import protocol as p
from toilet_re.capture import LogicCapture
from toilet_re.nrf24 import analyse
from toilet_re.spi import timeline

CAPTURES = Path(__file__).resolve().parent.parent / "captures"


class FrameBuilderTest(unittest.TestCase):
    """Builders must reproduce frames that were observed on the bus."""

    def test_observed_frames(self) -> None:
        cases = {
            p.stop(): "30 00 00 00 ff 2d",
            p.po_dusche(3, 1, 2): "30 31 12 43 ff 2d",
            p.po_dusche(4): "30 41 22 63 ff 2d",
            p.lady_dusche(0): "30 02 22 24 ff 2d",
            p.foehn(): "30 04 23 27 ff 2d",
            p.foehn(4): "30 04 43 47 ff 2d",
            p.set_value(1, 5): "30 16 05 1b ff 2d",
            p.set_value(0, 0): "30 06 00 06 ff 2d",
            p.set_value(2, 3): "30 26 03 29 ff 2d",
            p.staerke(3): "30 15 03 18 ff 2d",
            p.position(): "30 36 00 36 ff 2d",
            p.skalierung(): "30 46 02 48 ff 2d",
            p.person(2): "30 1a 01 1b ff 2d",
            p.absaugung(True): "30 4a 01 4b ff 2d",
            p.licht(2): "30 5a 02 5c ff 2d",
        }
        for frame, expected in cases.items():
            self.assertEqual(frame.hex(" "), expected)

    def test_identify(self) -> None:
        self.assertEqual(p.identify(p.po_dusche(5, 3, 1)), "po_dusche")
        self.assertEqual(p.identify(p.lady_dusche(0)), "lady_dusche")
        self.assertEqual(p.identify(p.foehn()), "foehn")
        self.assertEqual(p.identify(p.set_value(2, 4)), "seat_temp")
        self.assertEqual(p.identify(p.water_temperature(1)), "water_temp")
        self.assertEqual(p.identify(p.skalierung(3)), "skalierung")
        self.assertEqual(p.identify(p.person(1)), "person")
        self.assertEqual(p.identify(p.build_frame(0x77, 0x01)), "unbekannt_77")
        self.assertIsNone(p.identify(bytes.fromhex("3131124300ff")))  # bad header
        # Second remote: other remote ID, same commands
        self.assertEqual(p.identify(bytes.fromhex("305a005a04ff")), "licht")
        self.assertIsNone(p.identify(bytes.fromhex("303112 44ff2d".replace(" ", ""))))  # bad sum

    def test_every_known_code_is_identified(self) -> None:
        for code in p.KNOWN_CODES:
            name = p.identify(code.frame)
            self.assertIsNotNone(name, code)
            self.assertFalse(name.startswith("unbekannt"), code)

    def test_range_checks(self) -> None:
        with self.assertRaises(ValueError):
            p.po_dusche(6)
        with self.assertRaises(ValueError):
            p.set_value(5, 1)
        with self.assertRaises(ValueError):
            p.licht(4)
        with self.assertRaises(ValueError):
            p.foehn(2, 6)

    def test_second_remote_frames(self) -> None:
        """Frames received from the second remote (remote ID 04 ff)."""
        rid = b"\x04\xff"
        cases = {
            p.build_frame(0x04, 0x24, rid): "30 04 24 28 04 ff",  # Föhn, fan temp 4
            p.build_frame(0x41, 0x43, rid): "30 41 43 84 04 ff",  # Po: water 4, Skal 4, Pos 3
        }
        for frame, expected in cases.items():
            self.assertEqual(frame.hex(" "), expected)
        self.assertEqual(p.foehn(2, 4)[:4], bytes.fromhex("30042428"))
        self.assertEqual(p.po_dusche(4, 4, 3)[:4], bytes.fromhex("30414384"))


@unittest.skipUnless(CAPTURES.is_dir(), "no captures directory")
class CodeTableCompletenessTest(unittest.TestCase):
    """Every frame ever captured must be listed in KNOWN_CODES."""

    def test_all_captured_frames_are_known(self) -> None:
        known = {code.frame for code in p.KNOWN_CODES}
        unknown: dict[bytes, str] = {}
        for path in sorted(CAPTURES.glob("*.npz")):
            for tx in analyse(timeline(LogicCapture.load(path))).transmissions:
                if tx.payload not in known:
                    unknown.setdefault(tx.payload, path.name)
        self.assertFalse(
            unknown,
            "frames missing in KNOWN_CODES: "
            + ", ".join(f"{f.hex(' ')} ({n})" for f, n in unknown.items()),
        )


if __name__ == "__main__":
    unittest.main()
