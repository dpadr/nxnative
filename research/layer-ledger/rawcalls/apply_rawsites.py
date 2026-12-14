#!/usr/bin/env python3
# T-348: insert DumpRawSites into a copy of GlobalToStorage.cs (research build only). apply_rawsites.py <GlobalToStorage.cs> <RawSiteDump.cs.txt>
import sys
p, mp = sys.argv[1], sys.argv[2]
s = open(p).read(); m = open(mp).read()
a = "gtsContext.TwoEntryRawCache = CountRawLookupSites(gtsContext, blocks) >= 2;"
assert s.count(a) == 1
s = s.replace(a, a + "\n            DumpRawSites(gtsContext, blocks);   // T-348 research dump")
b = "        private static int CountRawLookupSites("
assert s.count(b) == 1
s = s.replace(b, m + "\n" + b)
if "using System.Linq;" not in s:
    s = "using System.Linq;\n" + s
open(p, "w").write(s)
print("patched")
