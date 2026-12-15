import unittest
from layout import merge, size


class Coverage(unittest.TestCase):
    def test_union(self):
        self.assertEqual(merge([(12,20),(2,12),(4,5),(12,20),(25,30)]),[(2,20),(25,30)])
        self.assertEqual(size([]),0)

    def test_pages(self):
        self.assertEqual(size([(0,1),(10,16),(16,17),(100,101)],16),48)
        self.assertEqual(size([(0,16)],16),16)

    def test_over_32_bits(self):
        n=1<<36
        self.assertEqual(size([(n-1,n+1)],16384),32768)
        with self.assertRaises(ValueError):
            merge([(8,7)])
