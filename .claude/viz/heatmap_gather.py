#!/usr/bin/env python3
"""Gather the data for repo-heatmap.html (read-only on the repository).

Upstream: commits on origin/main (by subsystem and by game profile, per ISO week), pull requests opened per week by their
area/game labels (gh), the open PR and issue backlog by label. Ours: every team worktree and branch (git diff of its
working tree against its merge base with origin/main, so uncommitted ports count too), by subsystem and by owner.

Usage: python3 heatmap_gather.py [--repo DIR] [--out heatmap_data.json] [--no-gh]
Run `git fetch origin` first; this script never fetches, checks out or writes into the repository.
"""
import argparse, collections, datetime as dt, json, os, pathlib, re, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent

# Rows: first match wins. Mirrors dm/tools/pr_areas.py's labels, with the shader chain split out of nvn/tools and the
# game profiles kept apart from docs (a profile's README.md would otherwise count as docs).
AREAS = [
    ('shader chain', None),  # filled from dmsh_chain.FILES
    ('rewriter', r'dm/tools/(patch_nso|sdk_patches|nso_)|dm/games/[^/]+/patches\.py$'),
    ('packing', r'scripts/build_ipa_from_nsp\.py$|dm/tools/nx_extract/|dm/ios/tools/build_ipa\.sh$|dm/mac/pack_app\.py$|dm/gfx/tools/shader_split\.py$'),
    ('mac', r'dm/mac/|dm/host/front_mac\.m$'),
    ('ios', r'dm/ios/'),
    ('host', r'dm/host/'),
    ('nvn', r'dm/gfx/(nvn|tests)/'),
    ('vulkan', r'dm/gfx/vk/'),
    ('opengl', r'dm/gfx/gl/'),
    ('textures', r'dm/gfx/tex/'),
    ('gfx other', r'dm/gfx/'),
    ('game profiles', r'dm/games/'),
    ('tools', r'dm/tools/|scripts/'),
    ('docs', r'docs/|.*\.md$'),
    ('ci', r'\.github/'),
    ('other', r''),
]
LABEL_TO_AREA = {'host': 'host', 'nvn': 'nvn', 'vulkan': 'vulkan', 'opengl': 'opengl', 'textures': 'textures', 'rewriter': 'rewriter',
                 'packing': 'packing', 'ios': 'ios', 'mac': 'mac', 'tools': 'tools', 'docs': 'docs', 'ci': 'ci', 'shader chain': 'shader chain'}

# Team owners, from branch names and worktree folders (the coordinator's naming).
OWNERS = [
    ('Paprika', r'paprika|buildSFrd|buildSF$|/nxnative-pr2002'),
    ('Salt', r'salt|buildBurn|buildHp|buildSFlc|buildHc$'),
    ('Cumin', r'cumin|raw-lookup-noinline|vc2|buildMC|buildP$'),
    ('Pepper', r'pepper|capture-frame-queues|capq|switch-trace|buildGB|buildCap|buildDet'),
    ('Butter', r'butter|/sr-|sr-perf|buildSR|tspad|sr-gpu|srdocs|sr1319'),
    ('Saffron', r'saffron'),
    ('Coordinator builds', r'build|hostE|oot/host|oot-gpu|oot-port|/nxnative-oot$'),
    ('You / other local', r''),
]


def git(repo, *a, check=True):
    r = subprocess.run(['git', '-C', str(repo), *a], capture_output=True, text=True)
    if check and r.returncode: raise SystemExit(f'git {" ".join(a)}: {r.stderr.strip()}')
    return r.stdout


def week(d):  # Monday of the ISO week
    d = dt.date.fromisoformat(d[:10])
    return (d - dt.timedelta(days=d.weekday())).isoformat()


def chain_files(repo):   # dmsh_chain.FILES as origin/main has it: run its FILES assignments only
    src = git(repo, 'show', 'origin/main:dm/gfx/tools/dmsh_chain.py')
    stmts = re.findall(r"^FILES \+?= .*?(?=^\S)", src, re.S | re.M)
    ns = {}
    for st in stmts: exec(st, {}, ns)
    return {os.path.normpath('dm/gfx/' + f) for f in ns.get('FILES', [])} | {'dm/gfx/nvn/dmsh_chain.h'}


def make_classifier(repo):
    chain = chain_files(repo)
    rx = [(n, re.compile(p)) for n, p in AREAS if p is not None]
    def area(p):
        if p in chain or p.startswith('dm/third_party/ryujinx/'): return 'shader chain'
        for n, r in rx:
            if r.match(p): return n
        return 'other'
    return area


def game_names(repo):
    t = git(repo, 'show', 'origin/main:dm/games/README.md')
    return dict((i, n) for n, i in re.findall(r'^\| \[([^\]]+)\]\(([0-9A-F]{16})/README\.md\)', t, re.M))


def upstream_commits(repo, area):
    out = git(repo, 'log', 'origin/main', '--numstat', '--format=C %H %ad %s', '--date=short')
    commits, cur = [], None
    for line in out.splitlines():
        if line.startswith('C '):
            _, h, d, *s = line.split(' ', 3) + ['']
            cur = {'h': h[:10], 'd': d, 's': (s[0] if s else '')[:140], 'files': {}}
            commits.append(cur)
        elif line.strip() and cur is not None:
            a, b, p = line.split('\t', 2)
            if '=>' in p: p = re.sub(r'\{[^{}]*=> ([^{}]*)\}', r'\1', p).replace('//', '/'); p = p.split(' => ')[-1]
            n = (int(a) if a.isdigit() else 0) + (int(b) if b.isdigit() else 0)
            cur['files'][p] = n
    by_area = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))   # area → week → [commits, lines]
    by_game = collections.defaultdict(lambda: collections.defaultdict(int))              # game → week → commits
    by_area_day = collections.defaultdict(lambda: collections.defaultdict(int))          # area → day → commits (last 3 weeks)
    files_recent = collections.Counter()
    last = max(c['d'] for c in commits)
    cutoff = (dt.date.fromisoformat(last) - dt.timedelta(days=14)).isoformat()
    for c in commits:
        w = week(c['d']); seen = set()
        for p, n in c['files'].items():
            a = area(p); by_area[a][w][1] += n
            if a not in seen:
                by_area[a][w][0] += 1; seen.add(a)
                if c['d'] >= (dt.date.fromisoformat(last) - dt.timedelta(days=20)).isoformat(): by_area_day[a][c['d']] += 1
            if c['d'] >= cutoff: files_recent[p] += 1
        for g in {m.group(1) for p in c['files'] if (m := re.match(r'dm/games/([0-9A-F]{16})/', p))}:
            by_game[g][w] += 1
    return commits, by_area, by_game, files_recent, last, by_area_day


def gh_json(repo, kind, fields):
    r = subprocess.run(['gh', kind, 'list', '--state', 'all', '--limit', '5000', '--json', fields], cwd=repo, capture_output=True, text=True)
    if r.returncode: print(f'[warn] gh {kind} list failed: {r.stderr.strip()}', file=sys.stderr); return []
    return json.loads(r.stdout)


PORT_RX = re.compile(r'^Merge |\+ ?upstream|\bport(s|ed)?\b|cherry-pick|\bPR #\d+|^(OoT )?\S+: \+ ', re.I)


def team_work(repo, area):
    """The team's work: each commit beyond origin/main on a team branch or worktree, counted once (given to the branch whose
    tip is nearest it, so a shared base like the cut chain belongs to whoever made it), plus each worktree's uncommitted changes.
    A commit whose subject says it carries upstream work (+ upstream, PR #n, port) counts as a port; uncommitted changes in the
    detached build trees are ports too (cherry-pick -n of upstream PRs)."""
    heads = []   # (label, ref, where, branch)
    seen = set()
    for blk in git(repo, 'worktree', 'list', '--porcelain').strip().split('\n\n'):
        f = dict((l.split(' ', 1) + [''])[:2] for l in blk.splitlines())
        path, br = f.get('worktree', ''), f.get('branch', '').replace('refs/heads/', '')
        if path == str(repo) or path.startswith('/private/') or '/regress/' in path or 'prunable' in f or not os.path.isdir(path): continue
        seen.add(br); heads.append((os.path.basename(path), 'HEAD', path, br))
    for line in git(repo, 'for-each-ref', '--format=%(refname:short)', 'refs/heads').split():
        if line in seen or line == 'main' or re.match(r'(heads/)?pr[/-]?\d|pr/', line): continue   # fetched upstream PRs are not ours
        heads.append(('(branch)', line, str(repo), line))
    def owner_of(label, br): return next(n for n, r in OWNERS if re.search(r, f'{label} {br}'))
    best = {}   # commit → (distance from tip, owner, label, branch)
    commit_info = {}
    for label, ref, where, br in heads:
        out = git(where, 'log', '--first-parent', '--diff-merges=first-parent', '--format=C %H %cd %s', '--date=short', '--numstat', f'origin/main..{ref}', check=False)
        i = -1; cur = None
        for line in out.splitlines():
            if line.startswith('C '):
                _, h, d, *subj = line.split(' ', 3) + ['']
                i += 1; cur = h
                commit_info.setdefault(h, {'d': d, 's': subj[0] if subj else '', 'files': set()})
                o = owner_of(label, br)
                if h not in best or i < best[h][0]: best[h] = (i, o, label, br)
            elif line.strip() and cur:
                p = line.split('\t', 2)[-1]
                if '=>' in p: p = p.split(' => ')[-1].replace('}', '')
                commit_info[cur]['files'].add(p)
    items = []   # {owner, kind, date, files, what}
    for h, (_, o, label, br) in best.items():
        c = commit_info[h]
        items.append({'owner': o, 'kind': 'port' if PORT_RX.search(c['s']) else 'own', 'date': c['d'], 'what': f'{br or label} {h[:8]}',
                      'subject': c['s'][:160], 'files': sorted(c['files'])})
    for label, ref, where, br in heads:   # uncommitted changes
        if ref != 'HEAD': continue
        files = [l.split('\t', 2)[-1] for l in git(where, 'diff', '--numstat', 'HEAD', check=False).splitlines() if l.strip()]
        if not files: continue
        mt = [os.path.getmtime(os.path.join(where, p)) for p in files if os.path.exists(os.path.join(where, p))]
        when = dt.date.fromtimestamp(max(mt)).isoformat() if mt else ''
        o = owner_of(label, br)
        items.append({'owner': o, 'kind': 'port' if (not br and o == 'Coordinator builds') else 'own', 'date': when,
                      'what': f'{label} (uncommitted)', 'subject': '', 'files': sorted(files)})
    for it in items:
        it['areas'] = dict(collections.Counter(area(p) for p in it['files']))
        it['games'] = sorted({m.group(1) for p in it['files'] if (m := re.match(r'dm/games/([0-9A-F]{16})/', p))})
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo', default=str(HERE.parents[1]))
    ap.add_argument('--out', default=str(HERE / 'heatmap_data.json'))
    ap.add_argument('--no-gh', action='store_true', help='skip pull requests and issues')
    a = ap.parse_args()
    repo = pathlib.Path(a.repo)
    area = make_classifier(repo)
    names = game_names(repo)
    commits, by_area, by_game, files_recent, last, by_area_day = upstream_commits(repo, area)
    prs = [] if a.no_gh else gh_json(repo, 'pr', 'number,title,labels,createdAt,closedAt,mergedAt,state,author,isDraft')
    issues = [] if a.no_gh else gh_json(repo, 'issue', 'number,title,labels,createdAt,closedAt,state')

    def by_label(items, open_only=False, day=False):
        ar = collections.defaultdict(lambda: collections.defaultdict(int)); gm = collections.defaultdict(lambda: collections.defaultdict(int))
        for it in items:
            if open_only and it['state'] != 'OPEN': continue
            w = 'open' if open_only else (it['createdAt'][:10] if day else week(it['createdAt']))
            for l in it['labels']:
                n = l['name']
                if n in LABEL_TO_AREA: ar[LABEL_TO_AREA[n]][w] += 1
                elif n.startswith('game: '): gm[n[6:]][w] += 1
        return ar, gm

    pr_area, pr_game = by_label(prs)
    open_pr_area, open_pr_game = by_label(prs, True)
    pr_area_day, _ = by_label(prs, day=True)
    open_is_area, open_is_game = by_label(issues, True)
    is_area, is_game = by_label(issues)
    work = team_work(repo, area)
    agg = lambda key: collections.defaultdict(lambda: collections.defaultdict(set))
    ours_area_owner, ours_area_day, ours_game_owner, ours_area_kind = agg(0), agg(0), agg(0), agg(0)
    ours_files = collections.defaultdict(set)
    for it in work:
        for p in it['files']:
            a_ = area(p)
            ours_area_owner[it['owner']][a_].add(p); ours_area_day[it['date']][a_].add(p); ours_area_kind[it['kind']][a_].add(p)
            ours_files[p].add(it['owner'])
            if m := re.match(r'dm/games/([0-9A-F]{16})/', p): ours_game_owner[it['owner']][m.group(1)].add(p)
    top_files = [{'path': p, 'area': area(p), 'upstream14': n, 'ours': sorted(ours_files.get(p, ()))} for p, n in files_recent.most_common(45)]
    ours_only = collections.Counter()
    for it in work:
        if it['kind'] == 'own':
            for p in it['files']:
                if p not in files_recent: ours_only[p] += 1

    weeks = sorted({w for d in (by_area, pr_area) for a_ in d.values() for w in a_})
    data = {
        'generated': dt.datetime.now().isoformat(timespec='minutes'), 'last_commit': last, 'ncommits': len(commits),
        'nprs': len(prs), 'nissues': len(issues),
        'n_open_prs': sum(p['state'] == 'OPEN' for p in prs), 'n_open_issues': sum(i['state'] == 'OPEN' for i in issues), 'weeks': weeks, 'areas': [n for n, _ in AREAS],
        'game_names': names,
        'upstream_commits': {a_: dict(v) for a_, v in by_area.items()},
        'upstream_commits_day': {a_: dict(v) for a_, v in by_area_day.items()},
        'upstream_game_commits': {g: dict(v) for g, v in by_game.items()},
        'prs_opened_day': {a_: dict(v) for a_, v in pr_area_day.items()},
        'prs_opened': {a_: dict(v) for a_, v in pr_area.items()}, 'prs_opened_game': {g: dict(v) for g, v in pr_game.items()},
        'issues_opened': {a_: dict(v) for a_, v in is_area.items()}, 'issues_opened_game': {g: dict(v) for g, v in is_game.items()},
        'open_prs': {a_: v['open'] for a_, v in open_pr_area.items()}, 'open_prs_game': {g: v['open'] for g, v in open_pr_game.items()},
        'open_issues': {a_: v['open'] for a_, v in open_is_area.items()}, 'open_issues_game': {g: v['open'] for g, v in open_is_game.items()},
        'ours_area_owner': {o: {a_: len(f) for a_, f in v.items()} for o, v in ours_area_owner.items()},
        'ours_area_kind': {o: {a_: len(f) for a_, f in v.items()} for o, v in ours_area_kind.items()},
        'ours_area_day': {d_: {a_: len(f) for a_, f in v.items()} for d_, v in sorted(ours_area_day.items())},
        'ours_game_owner': {o: {g: len(f) for g, f in v.items()} for o, v in ours_game_owner.items()},
        'work': [{k: v for k, v in it.items() if k != 'files'} for it in work],
        'top_files': top_files, 'ours_only_files': [{'path': p, 'area': area(p), 'commits': n} for p, n in ours_only.most_common(20)],
    }
    pathlib.Path(a.out).write_text(json.dumps(data, indent=1))
    print(f'{a.out}: {len(commits)} commits, {len(prs)} PRs, {len(issues)} issues, {len(work)} team commits/trees, weeks {weeks[0]}..{weeks[-1]}')


if __name__ == '__main__':
    main()
