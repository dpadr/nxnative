"""Compare full wrap size with the historical guest resident class, MiB."""
import csv
import sys
from pathlib import Path

for name in sys.argv[1:]:
    folder=Path(name)
    with (folder/'memstat.tsv').open() as f:
        rows=list(csv.DictReader((line for line in f if not line.startswith('#')),delimiter='\t'))
    guest=[int(row['guest'].split('/')[1]) for row in rows]
    assert rows and max(guest)>0
    print(folder.name,'samples',len(rows),'max_guest_resident',max(guest),
          'gap_to_6354',6354-max(guest),'max_metal_alloc',max(int(row['metal_alloc']) for row in rows))
