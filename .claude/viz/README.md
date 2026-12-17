# Visuals (drafts, 2026-11-10, Hashbrown)

Two self-contained pages (inline SVG/JS, no CDN, light and dark). Open them in a browser.

## oot-frame-progress.html — where OoT's frame goes on the M2 Air

- **Pipeline strip:** Switch guest → host submit thread → shader chain → Metal encoders → M2 GPU, with every lever we have measured or planned placed on the stage it acts on (✓ win, ○ no gain, ◆ open; dashed = estimate). Click a lever to find it on the frame.
- **One frame to scale (0–42 ms):** CPU submit thread (30–36 M cycles ÷ clock), GPU busy by pass family (GPUPROF, 66 frames, LKG), GPU idle by cause (Metal System Trace shares, scaled to GPUPROF's ~8 ms: estimate), goal 16.7 ms, milestones 25/20, and the frame marker. Toggle **play clock ~3 GHz (GPU-bound)** vs **dip ~2 GHz (CPU-bound)**.
- **Path to 16.7:** today's 29.45 ms minus each open GPU-side lever's estimated range. It lands at ~24–27 ms, leaving 7–10 ms with no lever yet (as Saffron's review says).
- **Best build by date:** a small side panel. Its points come from different conditions, so read it as a trend only.
- **Where the work goes, on the same frame:** upstream commits on main since 2026-10-12 and open PRs, and our commits, worktrees, OoT queue jobs and Results board rows, each sorted into the frame part it targets (CPU submit, pacing/feed, GPU scene, mesh, compute, post, GPU idle/boundaries, memory, then measurement, support, apps and unclassified). It uses the timeline's colours, and each part's measured gains sit under its name. Solid = the text has a performance word. A toggle limits upstream to OoT. Keyword regexes sort the items (first match wins), and the hand labels in `frame_work_overrides.tsv` override them. Every upstream item the rules tagged as perf (204 commits, 81 PRs), all of our own commits and trees, the queue jobs (by tag regex) and the misfiled Results board rows are labelled by hand. The non-perf items in each part still come from the regexes. Our ports of upstream PRs are left out of "ours".
- **Table:** every change on the dashboard's Results board, with its status and whether it was measured.

Data: `progress_data.json`, curated by hand from `.claude/oot-dashboard.md` (Results board), `.claude/oot-render-architecture.md`, `notes/oot-frame-profile.md`, `.claude/saffron-review.md` and `.claude/builds.md`. Each number is marked `m` (measured) or `e` (estimate). Update it when the board changes.

## repo-heatmap.html — where repo work goes, upstream vs our team

- Upstream by subsystem per week: commits landed, lines changed, PRs opened, issues opened. Rows are `pr_areas.py`'s labels, with the shader chain (`dmsh_chain.FILES`) and game profiles split out.
- Upstream vs ours over the same days, each column as a share of its own total, plus a diverging column (our own-work share minus upstream's commit share).
- Our team by owner and by day, with our own work and ports of upstream PRs shown apart.
- Games: profile commits per week, open PRs and issues by game label, and our files.
- The hottest upstream files of the last 14 days, and which of our owners touch each one.

"Ours" means every commit beyond origin/main on a team branch or worktree, counted once. A commit shared by several branches goes to the branch whose tip is nearest it, so the cut chain counts as Paprika's. Each worktree's uncommitted changes count too. A commit counts as a port when its subject says `+ upstream`, `Merge #n`, `PR #n` or "port". Uncommitted changes in the detached build trees count as ports. Owners come from branch and folder names (`OWNERS` in the script). Branches fetched from upstream PRs (`pr/…`, `pr1614`) are left out.

## Regenerate

```bash
git -C /Users/d/GitHub/nxnative fetch origin
python3 heatmap_gather.py      # → heatmap_data.json (git + gh; read-only on the repo)
python3 frame_work_gather.py   # → frame_work_data.json (git, gh, the OoT queue folder, the dashboard)
python3 make_viz.py            # → oot-frame-progress.html, repo-heatmap.html
```

Files: `heatmap_gather.py`, `frame_work_gather.py` + `frame_work_overrides.tsv`, `make_viz.py`, `progress_data.json`, `*_template.html` (the pages, with their data inlined at `/*__DATA__*/null`).
