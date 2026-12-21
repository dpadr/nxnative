from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import geometry


class Work(unittest.TestCase):
    def test_geometry(self):
        row = "index {} {} v f 4 0 {} 2 2 4 {}"
        data = "010002000100ffff"
        lines = [row.format(1, 1, 0, data), row.format(2, 2, 0, data),
                 row.format(2, 3, 1, data), row.format(2, 4, 0, "0200"+data[4:])]
        result = list(geometry.analyze(lines, True))
        self.assertEqual(result[1][-3:], (6, 4, "1"))
        self.assertEqual([r[-1] for r in result], ["-", "1", "-", "-"])
        with self.assertRaises(ValueError):
            list(geometry.analyze([row.format(1, 2, 0, "ff")]))

    def test_visibility(self):
        import visibility
        lines = ["query 1 2 v f 1 pending", "query 1 3 v f 0 unavailable",
                 "query 2 4 v f 0 pending", "samples 2 4 22", "samples 1 2 0"]
        self.assertEqual([r[-1] for r in visibility.analyze(lines)], [0, "unavailable", 22])
        for bad in (lines[:-1], lines[1:], lines + lines):
            with self.assertRaises(ValueError):
                list(visibility.analyze(bad))
