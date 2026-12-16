# T-349 p7 Kokiri direct UMA timing experiment

Use build.sh p7 then play.sh p7 via the OoT queue, from the p6 scratch checkout. The pilot uses 5ad65c0e and b1f06157. All other shaders keep their original behavior. Keep the p7 libraries and host private to the work directory.

* A uses the stock shader sources on the wrapped B1 host.
* V uses the stock reads and separately checks each word, vector and group at the raw helper entry before the register cache. A whole flat page proves containment when the entire requested width fits. Other requests check the exact sorted map. Errors mark sticky flags for outside heap, unmapped, different delta and split. Check for activity in all six classes at 1850, 1950 and 2050 and require the two later snapshots to agree. A failed check prevents B from starting.
* B uses the direct compiler source with a physical heap extent test. It selects a 32-byte zero block outside the heap and has no raw directory, logical lookup, translation cache or slow call. This physical limit is the only remaining per-access guard. Compare actual compiler counters against the unchecked compiler model before interpreting timing.

A separate validation run is evidence for this stationary route only. Mapping and data may vary between runs. B does not implement arbitrary logical holes, aliases or splits. The zero block prevents physical overrun but cannot establish semantic correctness. Never ship this experiment or use it as a general mapping policy. Verify images and host binding evidence. First warm A, audit V, then warm B and time ABBA on separate copies of the warmed archives. Report GPU span, estimated cycles, activity, clock, draw count and joined passes. Matched render passes can include other shaders. These measurements do not give achieved occupancy.
