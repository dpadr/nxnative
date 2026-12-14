#!/usr/bin/env python3
# T-348: insert DumpRawCalls (after the rewrite loop) + GtsContext.FnName into a copy of GlobalToStorage.cs (research build only).
# apply_rawcalls.py <GlobalToStorage.cs> <RawCallDump.cs.txt>
import sys
p, mp = sys.argv[1], sys.argv[2]
s = open(p).read(); m = open(mp).read()
a = ("                        else\n                        {\n                            node = nextNode;\n                        }\n"
     "                    }\n                }\n            }\n        }\n\n        private static bool IsGlobalMemory(")
assert s.count(a) == 1, s.count(a)
s = s.replace(a, a.replace("            }\n        }\n\n        private static bool IsGlobalMemory(",
                           "            }\n            DumpRawCalls(gtsContext, blocks);   // T-348 research dump\n        }\n\n" + m + "\n        private static bool IsGlobalMemory("))
b = "            public int AddRawVectorFunction(int count, Function function)"
assert s.count(b) == 1
s = s.replace(b, "            public string FnName(int id) { try { return _hfm.GetFunction(id)?.Name; } catch { return null; } }   // T-348\n\n" + b)
if "using System.Linq;" not in s:
    s = "using System.Linq;\n" + s
open(p, "w").write(s)
print("patched")
