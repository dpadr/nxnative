# GPU work measurement plan

Question: after shader and UMA changes, which work can disappear while preserving output? Separate observation from optimization. Use a disposable Mac host build and a short, explicit frame window. Keep captures in each game's work directory. Never time an instrumented run as a production baseline.

## Phase 1 — geometry

Record direct index bytes from CPU-visible shared buffers at encode time, with pass, draw, shader pair, primitive, base vertex and instance range. Reject invalid ranges. Report references, distinct indices per instance and exact cross-pass stream matches. CPU snapshots are provisional for GPU-written buffers. Equal indices alone cannot establish identical transforms or vertex inputs. Check repeated shapes with different content, restart markers and instance boundaries.

## Phase 2 — visibility

Add independent counting slots to render passes without guest queries. Skip conflicting passes and unsupported draws, preserve guest offsets, disable counting after each draw and read only on GPU completion. Join results by pass and draw, including indirect work. Distinguish missing samples from zero. Verify zero and nonzero counts on Metal and unchanged guest queries before trusting game results. Counts cannot establish shader invocations, discard rates or safe removal.

## Phase 3 — bandwidth

Inventory render attachment load, store and resolve requests by subresource, plus explicit copy traffic where observed. Account for mip sizes, sample count, memoryless storage and unknown formats. Flag repeated stores followed by clear or discard as candidates only. Consumers, aliases and compression prevent inferring dead stores or physical DRAM traffic. Check units and unknowns against synthetic cases.

## Phase 4 — validation and recapture

Run offline fixtures per phase. Queue compile and GPU checks through rq. Keep unverified paths experimental. First live target is Castle Town, then Kokiri and PRAGMATA for indirect draws. Compare draw totals, errors, pictures and guest query results against the same build with capture off. Reject incomplete windows. For follow-up optimizations use uninstrumented A/A and A/B on the updated chain, recording stage busy, MAIN to next encoder, frame percentiles, clocks and thermals separately. Historical T-326 timings are hypotheses only.

### Visibility follow-up

1. Rank passes by known indexed references in zero-sample draws. Require complete query coverage and separate indirect draws. Join the same run's pass dump by frame and pass to inspect attachments, initial state, state changes and later sampled reads.
2. Repeat at different frames. Compare attachment layouts and shader mix across captures because absolute pass numbers change.
3. Measure normal execution separately with encoder labels and Metal System Trace. Treat matching encoder intervals as inclusive costs. A zero query cannot establish that clears, stores, stencil changes, side effects or guest counters can be removed.

### In-game elimination experiment

1. Intersect direct indexed draw signatures from repeated fully measured zero-sample groups. Exclude any signature with a positive or unavailable observation anywhere in the supplied frames. Require matching shaders, topology, base vertex and instance, instance count, index width and count. These signatures cannot prove equivalence of geometry, transforms or visibility.
2. In an isolated diagnostic build only, alternate control and skip blocks within one stationary run. Both arms perform the same lookup with visibility probes off. Restrict skips to the observed depth state and target dimensions. Log counts and references per frame. Inspect screenshots across transitions and reject new errors.
3. Compare block medians after excluding transition and screenshot frames. Report frame and GPU times separately and check repeatability. This estimates the effect of omitting the matched draws in the tested scene only. Never use the signature list for production culling.
