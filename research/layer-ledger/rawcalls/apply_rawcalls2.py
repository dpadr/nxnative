#!/usr/bin/env python3
# T-348: like apply_rawcalls.py, plus each coalesce group (dmsh_raw_base anchor; block = R0's def block, n = members) in the same id space.
import sys, subprocess, os
p, mp = sys.argv[1], sys.argv[2]
m = open(mp).read()
anchor = '            sb.Append("],\\"other\\":{")'
assert m.count(anchor) == 1
grp = '''            var groups = new Dictionary<RawCoalesceGroup, int>();
            foreach (RawCoalesceMember gm in gtsContext.RawCoalesced.Values) groups[gm.Group] = groups.GetValueOrDefault(gm.Group) + 1;
            foreach (var kv in groups)
            {
                RawCoalesceGroup g = kv.Key;
                int gb = g.R0 != null && defBlock.TryGetValue(g.R0, out int x) ? x : (g.HoistBlock?.Index ?? -2);
                Emit(gb, -1, "Group#" + kv.Value, 9, g.BaseLo, g.BaseHi, g.DynOff, g.DynMask, g.MinOff);
            }
'''
m = m.replace(anchor, grp + anchor)
tmp = mp + '.g'
open(tmp, 'w').write(m)
here = os.path.dirname(os.path.abspath(__file__))
sys.exit(subprocess.call([sys.executable, os.path.join(here, 'apply_rawcalls.py'), p, tmp]))
