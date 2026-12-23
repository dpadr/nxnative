import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from windows import count, read


class WindowTests(unittest.TestCase):
    def test_cells(self):
        self.assertEqual(count([[(0,16),(1,16)],[(15,17)],[],[(16,32)]],16),
                         (3,2,2,3,3))

    def test_bindings(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/'run.env').write_text('DM_NVN_PASSDUMP_ALL=1')
            (folder/'game.log').write_text("""memory pool 0x1000+2432 MB: in chunks
[pass] F2400 B 8 st0 cb reg0 addr=0x10 size=16
[pass] F2400 B 8 st5 sbufp reg1 dummy addr=0x80 size=8
[pass] F2400 B 8 st5 sbufp reg2 real addr=0x40 size=4
[pass] F2400 v 9 a0{vb=0x20/8} a1{vb=0x20/8}
[pass] F2401 B 9 st0 cb reg0 addr=0x80 size=32
""")
            pools, groups = read(folder,False)
            self.assertEqual(pools,{(4096,2432)})
            self.assertEqual(groups,[{(16,32),(64,68)}])
            self.assertEqual(read(folder,True)[1],groups+[{(32,40)}])


if __name__=='__main__':
    unittest.main()
