from heap_ranges import classify, G
import unittest

class Bounds(unittest.TestCase):
    def test_endpoints(self):
        heap = G
        alias = 10*G
        spans = [(heap,heap+1),(7*G-4,7*G),(7*G,7*G+4),
                 (7*G-4,7*G+4),(alias,alias+4),(heap-4,heap+4)]
        self.assertEqual(classify([spans,spans],heap,6*G,alias),
                         {'heap':set(spans[:2]),'crossing':{spans[3],spans[5]},
                          'other':{spans[2]},'alias':{spans[4]}})

if __name__=='__main__':
    unittest.main()
