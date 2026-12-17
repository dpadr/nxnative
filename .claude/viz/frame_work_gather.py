#!/usr/bin/env python3
"""Map work onto the parts of OoT's frame (for oot-frame-progress.html's "Work by frame part" section). Read-only.

Upstream: commits on origin/main since START (subject + paths) and open pull requests (title + labels, via gh).
Ours: the team's commits and worktree changes (heatmap_gather.team_work), OoT run-queue jobs (tag + command line),
and the dashboard's Results board rows (change + result + verdict).

Each item goes to the FIRST frame part whose rule matches its text (lower-cased), so parts add up; with no rule it is
'not frame perf / unclassified'. An item is 'perf' when its text also has a performance word (PERF); the rest are
correctness or support work that touches the same part. The rules are written into the JSON and shown on the page.

Usage: python3 frame_work_gather.py [--repo DIR] [--work DIR] [--out frame_work_data.json] [--no-gh]
"""
import argparse, collections, datetime as dt, json, pathlib, re, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import heatmap_gather as hg   # noqa: E402

START = '2026-10-12'
OOT = '0400486024DEC000'
# (part id, label, regex) — first match wins; keep the specific ones above the broad ones
RULES = [
    ('memory', 'Memory / paging', r'memory|paging|swap(-| )?(ins?|outs?|ped)?\b|footprint|working set|resident|evict|texture release|tex_release|allocator|alloc_max|pool chunk|watchdog sized|out of (gpu )?memory|purgeab|mip skip|leak'),
    ('pacing', 'Frame pacing / feed', r'frame (lag|pacing|step|ratio|gen)|pacing|\bpresent(s|ation)?\b|vsync|display link|present_link|encode[- ]?(ahead|late)|late frames?|fps_hold|fps_target|cadence|hitch|stutter|end-of-frame|framegen|frame gen|interpolat|\blag\b|fclag|\bfg(build|cap|gen)'),
    ('idle', 'GPU idle / boundaries', r'barrier|encoder|command buffer|command segment|render pass(es)? (end|split|merge|overlap)|pass (merge|split|end|count|boundar)|passes overlap|boundar|overlap|segment|\bidle\b|\bgap|seam|hoist|reorder|frame graph|mtk.?split|cut_idle|scoped|clears? wait|chunks into one|pass merge|\bmg(ab|build)|\bbar\b|fcscoped|fclc|\blc(build|o2)'),
    ('compute', 'Compute', r'compute|dispatch|\bkernel'),
    ('mesh', 'Mesh / foliage', r'\bmesh|task shader|task stage|meshlet|foliage|grass|object stage'),
    ('post', 'Post / upscale', r'upscal|metalfx|ndsr|ndve|bloom|tonemap|\bfsr\b|post[- ]process|render scale|dynamic resolution|movie|av1|video'),
    ('submit', 'CPU submit / translation', r'submit|\bcpu\b|cycles|instructions a|translat(e|ion) (thread|cost|time)|replay|lookup|uniform|descriptor|argument|view cache|texture view|\bvc2?\b|bindless handle|per draw|draw call|(submit|encode|replay|uniform copy) thread|enc_thread|mutex|-o2|\bo2\b|lkmemo|lkab|lkbuild|argkeep|cpu2|cpurun|repeat probe'),
    ('scene', 'GPU scene passes', r'fragment|pixel|occupancy|early (fragment|z|depth)|depth|\btile|attachment|load/store|store action|msaa|raster|shadow|prepass|\bdraws?\b|opaque|transparen|decal|main pass|scene pass|shader cost|hmma|hfma|alu|knockout|lean|\bko\b|window.crop'),
    ('measure', 'Measurement / harness', r'gpuprof|profil|trace|xctrace|harness|a/b|\bab\b|abpair|\bburn|soak|canary|bisect|probe|counter|benchmark|seambench|\bhud\b|gate|manifest|capture|timestamp|measure|regress'),
]
PERF = r'faster|slower|\bslow|\d(\.\d+)? ?ms\b|perf\b|performance|\bcost|cheap|cycles|stall|hitch|overhead|speed ?up|throughput|fewer|\breuse|latency|gpu time|\bidle|gpu busy|saves? |gain|frame time|cpu-bound|gpu-bound|starv|in parallel|overlap|budget|p50|p95'
SUPPORT = re.compile(r'plays on|plays at|plays through|plays from|runs on the|reaches|game profile|profile and note|profile [0-9a-f]{16}|provisional profile|\bboots?\b|bring-?up|twin profile|title id|\(0[14]00[0-9a-f]{12}|no longer (draws|crashes|hangs|turns)|rewriter|\btests? |\bmerge pull request|^merge ')
APPS = re.compile(r'(docs/|readme|\.github/|dm/ios/|dm/mac/|scripts/|dm/tools/nx_extract/|dm/gfx/tools/shader_split|dm/tools/(patch_nso|sdk_patches|nso_))', re.I)
PARTS = [r[0] for r in RULES] + ['support', 'apps', 'other']
OVERRIDES = HERE / 'frame_work_overrides.tsv'   # hand labels: they win over the rules (see the file's header)


def load_overrides(path=OVERRIDES):
    ov = {'id': {}, 'queue': [], 'result': []}
    if not path.is_file(): return ov
    for line in path.read_text().splitlines():
        if not line.strip() or line.startswith('# ') or line.startswith('id\t'): continue
        f = line.split('\t') + ['', '', '']
        key, part, perf, note = f[0], f[1], f[2] == '1', f[3]
        assert part in PARTS, f'{path.name}: unknown part {part!r} in {line!r}'
        if key.startswith('queue:'): ov['queue'].append((re.compile(key[6:], re.I), part, perf))
        elif key.startswith('result:'): ov['result'].append((key[7:], part, perf))
        else: ov['id'][key] = (part, perf)
    return ov


OV = load_overrides()


def apply_id(it, key):
    if key in OV['id']:
        it['part'], it['perf'] = OV['id'][key]; it['hand'] = True
    return it
RX = [(p, re.compile(rx)) for p, _, rx in RULES]
PERF_RX = re.compile(PERF)


def classify(text, paths=()):
    t = text.lower()
    part, perf = next((p for p, r in RX if r.search(t)), None), bool(PERF_RX.search(t))
    if SUPPORT.search(t) and not perf: return 'support', False     # game support / correctness, even when it names a frame part
    if part: return part, perf
    if paths and all(APPS.match(p) for p in paths): return 'apps', perf
    if paths and all(p.startswith('dm/games/') for p in paths): return 'support', perf
    return 'other', perf


def upstream_commits(repo):
    out = hg.git(repo, 'log', 'origin/main', f'--since={START}', '--numstat', '--format=C %H %ad %s', '--date=short')
    items, cur = [], None
    for line in out.splitlines():
        if line.startswith('C '):
            _, h, d, *s = line.split(' ', 3) + ['']
            cur = {'id': h[:10], 'date': d, 'text': s[0] if s else '', 'lines': 0, 'paths': []}; items.append(cur)
        elif line.strip() and cur:
            a, b, p = (line.split('\t', 2) + ['', ''])[:3]
            cur['lines'] += (int(a) if a.isdigit() else 0) + (int(b) if b.isdigit() else 0); cur['paths'].append(p)
    for c in items:
        c['oot'] = bool(re.search(r'ocarina|\boot\b', c['text'], re.I)) or any(p.startswith(f'dm/games/{OOT}/') for p in c['paths'])
        c['part'], c['perf'] = classify(c['text'], c['paths'])
        apply_id(c, c['id'])
        del c['paths']
    return items


def upstream_prs(repo):
    r = subprocess.run(['gh', 'pr', 'list', '--state', 'open', '--limit', '3000', '--json', 'number,title,labels,createdAt,additions,deletions'],
                       cwd=repo, capture_output=True, text=True)
    if r.returncode: print(f'[warn] gh: {r.stderr.strip()}', file=sys.stderr); return []
    items = []
    for p in json.loads(r.stdout):
        labels = [l['name'] for l in p['labels']]
        part, perf = classify(p['title'])
        items.append({'id': f"#{p['number']}", 'date': p['createdAt'][:10], 'text': p['title'], 'lines': p['additions'] + p['deletions'],
                      'oot': f'game: {OOT}' in labels or bool(re.search(r'ocarina|\boot\b', p['title'], re.I)), 'part': part, 'perf': perf})
        apply_id(items[-1], f"#{p['number']}")
    return items


def ours_work(repo):
    items = []
    for w in hg.team_work(repo, hg.make_classifier(repo)):
        text = w['subject'] or w['what']
        part, perf = classify(text)
        items.append({'id': w['what'], 'date': w['date'], 'text': text[:160], 'owner': w['owner'], 'kind': w['kind'],
                      'oot': w['owner'] not in ('Butter', 'You / other local') or OOT in w['games'], 'part': part, 'perf': perf})
        last = w['what'].split()[-1]
        apply_id(items[-1], last if re.fullmatch(r'[0-9a-f]{8}', last) else 'tree:' + w['what'].split()[0])
    return items


def queue_jobs(work):
    items = []
    q = pathlib.Path(work) / 'queue'
    for state in ('done', 'failed', 'running', 'pending'):
        for f in sorted((q / state).glob('*.job')):
            txt = f.read_text(errors='replace')
            meta = dict(re.findall(r'^# (\w+): (.*)$', txt, re.M))
            body = ' '.join(l for l in txt.splitlines() if not l.startswith('#'))
            envs = ' '.join(re.findall(r'DM_[A-Z0-9_]+', body))
            apps = ' '.join(re.findall(r'OoT\\? ([\w.\-\\]+)\.app', body))
            text = f"{meta.get('tag', f.stem)} {meta.get('kind', '')} {envs} {apps}"
            part, perf = classify(meta.get('tag', '') + ' ' + envs)
            if part in ('other', 'support'): part, perf = classify(text)
            if part in ('other', 'support') and meta.get('kind') == 'build': part = 'apps'
            tag, hand, perf = meta.get('tag', f.stem).lower(), False, True
            for rx, p_, pf in OV['queue']:
                if rx.search(tag): part, perf, hand = p_, pf, True; break
            items.append({'id': f.stem, 'date': meta.get('submitted', '')[:10], 'text': text[:160], 'owner': meta.get('owner', ''),
                          'state': state, 'oot': not tag.startswith('sr'), 'part': part, 'perf': perf, 'hand': hand})
    return items


def results_board(dashboard):
    md = pathlib.Path(dashboard).read_text()
    sec = md.split('## Results board', 1)[1]
    items = []
    for row in re.findall(r'^\| (\d\d-\d\d) \| (.*?) \| (.*?) \| (.*?) \|$', sec, re.M):
        date, change, result, verdict = row
        clean = lambda s: re.sub(r'\*\*|\[|\]\([^)]*\)', '', s)
        part, perf = classify(clean(change) + ' ' + clean(result))
        v = clean(verdict).lower()
        status = 'win' if re.search(r'^\**\s*(win|keep|pass)|\bwin\b|passes the gate|slightly positive', v) else \
                 'null' if re.search(r'no gain|noise|drop|dead|broken|false positive|no measurable|no difference|none adopted|not lkg', v) else 'info'
        items.append({'id': date + ' ' + clean(change)[:60], 'date': '2026-' + date, 'text': clean(change)[:160], 'result': clean(result)[:220],
                      'verdict': clean(verdict)[:200], 'status': status, 'oot': True, 'part': part, 'perf': True})
        for pre, p_, pf in OV['result']:
            if clean(change).startswith(pre): items[-1].update(part=p_, perf=pf, hand=True); break
    return items


def summarize(items, lines=False):
    s = {p: {'n': 0, 'perf': 0, 'lines': 0, 'oot': 0, 'oot_perf': 0} for p in PARTS}
    for it in items:
        d = s[it['part']]; d['n'] += 1; d['perf'] += it['perf']; d['lines'] += it.get('lines', 0) if lines else 0
        d['oot'] += it['oot']; d['oot_perf'] += it['oot'] and it['perf']
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo', default=str(HERE.parents[1]))
    ap.add_argument('--work', default='/Users/d/Games/OOT/0400486024DEC000-work')
    ap.add_argument('--dashboard', default=str(HERE.parent / 'oot-dashboard.md'))
    ap.add_argument('--out', default=str(HERE / 'frame_work_data.json'))
    ap.add_argument('--no-gh', action='store_true')
    a = ap.parse_args()
    repo = pathlib.Path(a.repo)
    ours = ours_work(repo)
    src = {'commits': upstream_commits(repo), 'prs': [] if a.no_gh else upstream_prs(repo),
           'ours': [o for o in ours if o['kind'] == 'own'], 'ours_ports': [o for o in ours if o['kind'] == 'port'],
           'queue': queue_jobs(a.work), 'results': results_board(a.dashboard)}
    hand = {k: sum(1 for it in v if it.get('hand')) for k, v in src.items()}
    perf_unlabelled = {k: sum(1 for it in v if it['perf'] and not it.get('hand')) for k, v in src.items()}
    def examples(items):
        ex = collections.defaultdict(list)
        for it in items:
            if len(ex[it['part']]) < 6 and (it['perf'] or it['part'] == 'other'): ex[it['part']].append(it['text'][:110])
        return ex
    data = {'generated': dt.datetime.now().isoformat(timespec='minutes'), 'since': START,
            'rules': [{'id': p, 'label': l, 'regex': rx} for p, l, rx in RULES] + [
                {'id': 'support', 'label': 'Game support / correctness', 'regex': 'checked first, wins when the text has no perf word: ' + SUPPORT.pattern + ' ; or every path under dm/games/'},
                {'id': 'apps', 'label': 'Builds, packing, apps, docs', 'regex': 'no part rule matched and every path matches ' + APPS.pattern + ' ; queue: build jobs'},
                {'id': 'other', 'label': 'Unclassified', 'regex': '(no rule matched)'}],
            'perf_regex': PERF,
            'sum': {k: summarize(v, lines=k in ('commits', 'prs')) for k, v in src.items()},
            'examples': {k: examples(v) for k, v in src.items()},
            'results': src['results'],
            'queue_states': dict(collections.Counter(j['state'] for j in src['queue'])),
            'totals': {k: len(v) for k, v in src.items()}, 'hand': hand, 'perf_unlabelled': perf_unlabelled}
    pathlib.Path(a.out).write_text(json.dumps(data, indent=1))
    for k, v in data['sum'].items():
        print(k, {p: (d['n'], d['perf']) for p, d in v.items()})
    print('hand-labelled', hand, 'perf not hand-labelled', perf_unlabelled)


if __name__ == '__main__':
    main()
