"""The function constants fsbench must use to match what the game runs (FSBENCH_FC / PAIR_FC).

One copy: import IN_GAME_FC from here (Python) or source fsbench_fc.sh beside it (shell); never hardcode an FC string.

Why (12-09, T-317/T-323): on current main the host specializes every pipeline on the common non-sparse path with
  216 = 1  dm_border_off      (DMSH_BORDER_FC)
  218 = 1  dm_pool_mark_off   (DMSH_POOL_MARK_FC)
  219 = 1  dm_sparse_off      (DMSH_SPARSE_OFF_FC; also turns T-317's storage-buffer length tests off)
(dm/gfx/nvn/nvn_mtl.m: the pair/archive specialization, "dm_sparse_off = true for the common non-sparse path",
and fn4_spec_desc; the FC numbers are in dm/gfx/nvn/dmsh_abi.h). Stats taken with 216=1 alone keep the pool-mark
and sparse/length-test code the game removes: on 45 OoT pixel shaders that overstated main by ~43 % instructions
(176 k vs 123 k) and flipped T-317's result from -6 % to +2.8 %.

Only the unspecialized fallback (a pipeline compiled before its key is known) runs with 218/219 = 0; use
FALLBACK_FC only when that path is what you are measuring, and say so in the output.
Re-check this file when nvn_mtl.m's specialization changes (grep DMSH_*_FC in nvn_mtl.m).
"""
HOST_COMMIT = "a7d528c76"
HOST_CHAIN = "704fe5a1b6bd"
IN_GAME_FC = "216=1,217=0,218=1,219=1,221=0,223=1,236=0"
FALLBACK_FC = "216=1"
