# Per-Game & Per-Engine Optimization Profiles (Research)

Research track exploring the **true single-game performance ceiling** on Apple Silicon when we step beyond general, bit-exact, all-game upstream constraints — and then asking how much of that ceiling generalizes across **engine groups** or can be **synthesized automatically** from runtime/offline captures.

> **Status:** Active research (Milestone 1: OoT `0400486024DEC000` minimal-hotset shader ceiling). Upstream `nxnative` integration design is deliberately deferred until we establish how large the ceiling actually is on one game.

## Why This Track Exists

General upstream work in `nxnative` must preserve bit-exact semantics, zero regressions across every supported title, and low maintenance surface. Shipped games, however, are largely static: updates are infrequent and rarely alter a title's shader architecture, frame graph, or command-stream structure.

That opens a research question:
1. **What is the real ceiling on one game** if we optimize specifically for its shaders, frame structure, and command stream?
2. **How much of that ceiling transfers to an entire engine group** (e.g. Nintendo's `agl` / `Model.Product`, Unreal, RE Engine) with minimal per-game keying — potentially capturing 90%+ of the benefit without per-game hand-tuning?
3. **Can we automate profile construction** by analyzing a game's shader library, passdumps, and command-stream traces to synthesize an optimal profile?

## The Three-System Coupling Model

A game's rendering pipeline spans three systems with asymmetric coupling:

| System | Coupling | Role in Phased Research |
|---|---|---|
| **1. Shaders** | **Loosely coupled** to frame & command stream | **Milestone 1:** Highest-leverage starting point. Can be rewritten/relaxed and tested independently via loose side-lib overlays without changing the host. |
| **2. Frame Construction** (passes, attachments, barriers, queries) | **Tightly coupled** to command stream; lightly coupled to shaders | **Milestone 2 (coupled with Command Stream):** Pass merges, attachment lifetimes, and occlusion-query handling directly reshape what the command stream emits. |
| **3. Command Stream / Replay Thread** | **Tightly coupled** to frame construction | **Milestone 2 (the hard wall check):** Once shader wins bring GPU busy near `16.7 ms` (or when running on a thermally throttled M2 Air CPU), the replay thread becomes the binding constraint. Establishing its true floor tells us whether incremental replay work suffices or whether a deeper frame-to-command-stream translator is required. |

In an ideal rewrite, all three systems would be co-designed together. Our **reduced, phased architecture** decouples **Milestone 1 (Shaders)** from **Milestone 2 (Frame + Command Stream)** so we get hard ceiling numbers quickly before committing to any deep architectural rewrite.

## Methodology: Minimal Hotset First

Rather than chasing the long tail of thousands of shaders up front:
- **Start with a minimal hotset across 1–2 representative areas** (e.g. OoT's ~11 `Model.Product.110` main pixel shaders in Castle Town, which capture the bulk of fragment busy time — targeting ~80–90% of the shader ceiling quickly).
- **Use loose side-lib overlays** (zero 36k-shader full rebuilds) + offline AGX register/cliff and PSNR/spike gates (`fsbench`) before live in-game A/Bs.
- **Keep GPU-bound when measuring shader headroom:** if handheld hits the replay-thread or thermal wall early, use docked resolution (or unthrottled parked A/B) to isolate shader ceiling, then confront the replay thread directly in Milestone 2.

## Directory Layout

- [architecture/](architecture/README.md) — Generalization ideas: engine-group profiles and automated profile synthesis from captures/corpus data.
- [engines/](engines/README.md) — Pinboard for engine-level findings (shader idioms, frame-graph patterns, command-stream patterns, and games sharing each engine).
- Per-game experiments (e.g. `oot/`) — Added as prototypes graduate from scratch into reproducible toolkit studies.
