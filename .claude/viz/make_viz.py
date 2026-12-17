#!/usr/bin/env python3
"""Build the two pages from their data: progress_data.json → oot-frame-progress.html, heatmap_data.json → repo-heatmap.html.
Refresh the heat map's data first with heatmap_gather.py (after `git fetch origin`); progress_data.json is edited by hand
from the OoT dashboard's Results board."""
import json, pathlib
HERE = pathlib.Path(__file__).resolve().parent
for data, tpl, out in [('progress_data.json', 'progress_template.html', 'oot-frame-progress.html'),
                       ('heatmap_data.json', 'heatmap_template.html', 'repo-heatmap.html')]:
    if not (HERE / data).is_file() or not (HERE / tpl).is_file(): print(f'skip {out}: missing {data} or {tpl}'); continue
    blob = json.dumps(json.loads((HERE / data).read_text()), separators=(',', ':')).replace('</', '<\\/')
    page = (HERE / tpl).read_text().replace('/*__DATA__*/null', blob)
    if '/*__WORK__*/null' in page and (HERE / 'frame_work_data.json').is_file():   # the progress page's "work by frame part" section
        page = page.replace('/*__WORK__*/null', json.dumps(json.loads((HERE / 'frame_work_data.json').read_text()), separators=(',', ':')).replace('</', '<\\/'))
    (HERE / out).write_text(page)
    print(HERE / out)
