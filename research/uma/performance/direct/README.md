# T-349 direct address compiler experiment

Run stats.sh stats in the OoT quick lane. stats.sh check only parses Metal. Requires the pinned p4 sources and library image. No game app is built. Keep the generated files in t349/b3/compiler and never load the experimental libraries into gameplay. Their descriptor ABI and mapping assumptions are hypothetical.

Compare stock and p4 directory lookup with two compile-only models on 510c344f compute, 5ad65c0e fragment and b1f06157 vertex. The first two had 100% directory hits in the p5 instrumented samples, as did the vertex shader. A hit proves a covered lookup start only. It cannot prove that subsequent relative loads lie within one logical range.

Both models replace the raw search, cache and second-segment resolution with an address delta read through the map argument. The direct model assumes every access is valid. The range model uses a single interval with an exclusive end. It returns zero for invalid scalar/vector probes and bounds the grouped prefix. It cannot represent holes, aliases or a second mapping. Sparse storage helpers and unrelated shader logic remain. The comparison estimates potential compiler resource savings under these assumptions.

Use identical Mac compilation settings and specialization constants for all four variants per shader. For vertex and fragment use the same companion stages as the prior pair_stats experiment. Inspect register allocation, spills, branches, device loads and instructions. A resource reduction is a reason to test real occupancy. Only a GPU workload can measure achieved occupancy or elapsed time.
