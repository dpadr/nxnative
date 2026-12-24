# Profile Shader Tooling

Experimental shader-lowering and overlay-generation tools built during the OoT (`0400486024DEC000`) ceiling-profile research:

- **[`transform_lever1.py`](transform_lever1.py):** Automated precision-domain narrowing (`half` + `fast::` lighting accumulators, material unpacks, Fresnel/SH/fog) while preserving FP32 world/view positions, depth/shadow UVs, GGX `denom_seed_vars`, and cubemap `rsqrt` seeds. Used to establish the automated Lever 1 baseline (`-10%` to `-26%` offline, `-0.6 ms/f` live) before bespoke engine-aware lowering (`-41%` to `-54%` offline).
- **[`build_bpc_overlay.py`](build_bpc_overlay.py):** Tier C1 (`DM_EXP_DRAW_COALESCE`) pulling-shader overlay generator. Transforms existing vertex-pulling shaders (`_bp`) into coalesced `_bpc.metallib` variants (`main0_c` / `main0_c_z`) that unpack `(rec_id << 20) | raw_vid` from a stitched `uint32` index buffer and index per-draw argument-buffer slabs and `dm_vlayout` descriptors while preserving exact `gl_VertexID`, `gl_BaseVertex`, `gl_InstanceID`, and `gl_BaseInstance`.
