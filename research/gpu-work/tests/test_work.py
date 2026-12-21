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

    def test_bytes(self):
        import bandwidth
        a = "attachment 1 42 c 1 0 0 16 8 2 4 70 4 0 1 3"
        b = "attachment 2 42 c 1 0 0 16 8 2 4 70 4 1 2 2"
        c = "attachment 3 45 d 0 0 0 1 1 1 1 999 0 0 1 1"
        result = bandwidth.analyze([a, b, c] + ["copy 1 0 2 8 64"]*2)
        self.assertEqual(result["bytes"], dict(load=1024, store=1024, resolve=512,
                         buffer_read=128, buffer_write=128, repeat_copy_payload=64))
        self.assertEqual(result["unknown"], [c])
        self.assertEqual(result["store_candidates"][0]["bytes"], 1024)

    def test_window(self):
        from capture import records
        data = ["frame 17\n", "end 17\n", "samples 1 2 3\n"]
        self.assertEqual(list(records(data)), data[2:])
        for bad in (data[:1], data[1:], data+["index 1\n"], data+["samples 4"]):
            with self.assertRaises(ValueError):
                list(records(bad))

    def test_reject_untrustworthy_captures(self):
        import capture
        first = ["frame 7\n"]
        last = ["end 7\n"]
        valid = first + ["copy 1 0 2 0 4\n"] + last
        for case in (first + valid, valid + ["failed\n"], first + last,
                     first + ["copy 1\n"] + last, first + ["bogus\n"] + last):
            with self.assertRaises(ValueError):
                list(capture.records(case))
        with self.assertRaises(ValueError):
            list(capture.records(valid, {"index"}))
        self.assertEqual(list(capture.records(valid, {"copy"})), valid[1:2])

    def test_combined_capture(self):
        import capture
        import bandwidth
        import geometry
        import visibility
        lines = """frame 17
attachment 1 42 c 0 0 0 16 16 1 1 70 4 0 2 1
index 1 2 vs fs 4 0 0 1 2 3 000001000200
query 1 2 vs fs 0 pending
end 17
samples 1 2 256
""".splitlines(keepends=True)
        self.assertEqual(bandwidth.analyze(capture.records(lines))["bytes"]["store"], 1024)
        self.assertEqual(list(geometry.analyze(capture.records(lines)))[0][4:6], (3, 3))
        self.assertEqual(list(visibility.analyze(capture.records(lines)))[0][-1], 256)

    def test_visibility_coverage(self):
        import visibility
        rows = list(visibility.analyze(["query 1 2 v f 1 pending", "samples 1 2 0",
                                       "query 2 3 a b 0 unavailable"]))
        counts = visibility.coverage(rows, [("2", "3", "a", "b", 200)])
        self.assertEqual((counts["draws"], counts["measured"], counts["zero"]), (2, 1, 1))
        self.assertEqual((counts["refs"], counts["measured_refs"]), (200, 0))
        with self.assertRaises(ValueError):
            visibility.coverage(rows, [("2", "3", "wrong", "b", 200)])
        for invalid in ("-1", "18446744073709551616"):
            with self.assertRaises(ValueError):
                list(visibility.analyze(["query 1 2 v f 0 pending", "samples 1 2 "+invalid]))

    def test_visibility_targets(self):
        import contextlib
        import io
        import visibility
        complete = [("1", "2", "abcd", "1234", "1", 0)]
        partial = complete + [("1", "3", "other", "other", "0", "unavailable")]
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(visibility.report(complete, [], ["ab", "12"]))
            self.assertFalse(visibility.report(complete, [], ["ab", "missing"]))
            self.assertFalse(visibility.report(partial, [], ["ab"]))
            self.assertFalse(visibility.report([], [], []))
