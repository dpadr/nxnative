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
