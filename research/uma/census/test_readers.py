from overlap import M,P,merge_pages,bounds,clip
from report import union
import unittest

class TestReaders(unittest.TestCase):
    def test_overlap(self):
        spans=[(P+4,P+8),(2*P,3*P),(P,P+8),(P+4,P+8)]
        self.assertEqual(union(spans),P+8)
        self.assertEqual(merge_pages(spans),[(P,3*P)])
        self.assertEqual(clip(merge_pages(spans),2*P,4*P),P)
    def test_region(self):
        self.assertEqual(bounds([(0,4*M)],[(0,4*M,2*M)]),(4*M,M+P,3*M-P))
        self.assertEqual(bounds([(M,2*M)],[(0,4*M,2*M)]),(M,0,M))
        self.assertEqual(bounds([(0,M)],[]),(0,0,0))
        with self.assertRaises(ValueError):
            bounds([],[(0,M,0),(P,M,0)])
    def test_counts(self):
        from pages import decode
        valid='T349 pages physical page=16384 total=64 incore=32 modified_incore=16 unknown=1'
        self.assertEqual(decode(valid),('physical',(1,0.5,0.25,1/64)))
        for bad in ['missing',valid.replace('incore=32','incore=8'),valid.replace('unknown=1','unknown=36')]:
            with self.assertRaises(ValueError):
                decode(bad)
