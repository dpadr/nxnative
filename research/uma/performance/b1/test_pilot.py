import unittest
from check import validate,distance

class Pilot(unittest.TestCase):
    def log(self,a):
        w='T349 wrapped=6662651904 limit=9534832640\n' if a!='A' else ''
        return f'T349 arm={a}\n{w}T349 rebuild=1 entries=2 eligible=1 flat={5000000000 if a=="B0" else 0} total=6000000000 overflow=0'
    def test_valid(self):
        for a in ('A','R','B0'):
            self.assertEqual(validate(self.log(a),a)[4],6000000000)
    def test_reject(self):
        s=self.log('B0')
        for bad in (s+' [RED]',s.replace('flat=5000000000','flat=0'),s.replace('overflow=0','overflow=1'),s.replace('limit=9','limit=1'),s.replace('arm=B0','arm=R')):
            with self.assertRaises(ValueError): validate(bad,'B0')
    def test_image(self):
        x=['']*13+['0'*16,'00'*768]
        y=['']*13+['f'*16,'ff'*768]
        self.assertEqual(distance(x,x),(0,0))
        self.assertEqual(distance(x,y),(64,255))
    def test_only_early_stalls(self):
        mark='system memory at frame 1200:'
        line='[dm] [nvn-mtl] [RED] slow residency commit: 199.1 ms (adds 1)\n'
        ok=self.log('R')+'\n'+line+mark
        validate(ok,'R')
        for bad in (ok+'\n'+line,ok.replace('slow residency commit','other'),ok.replace(mark,'')):
            with self.assertRaises(ValueError): validate(bad,'R')
