"""Read aggregate evidence only. Run in the OoT work directory."""
from pathlib import Path
import re
import sys

print('capture first_rows max_observed_index extra_rows_if_2432MiB_split_16MiB')
for file in sys.argv[1:]:
    first = large = highest = 0
    for line in Path(file).open(errors='replace'):
        if 'raw global memory:' in line:
            m = re.search(r'pool table of (\d+) ranges',line)
            if m and not first:
                first = int(m[1])
            m = re.search(r'pool table entry (\d+)',line)
            if m:
                highest = max(highest,int(m[1]))
        if 'memory pool' in line and '+2432 MB: in chunks' in line:
            large = 1
    if first and highest:
        print(Path(file).parent.name, first, highest,
              151 if large else '-')
