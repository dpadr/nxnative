# The function constants fsbench must use to match the game (FSBENCH_FC / PAIR_FC). One copy, with the why: fsbench_fc.py beside it.
# Usage: source <toolkit>/research/fsbench/fsbench_fc.sh; FSBENCH_FC=$IN_GAME_FC fsbench ...
HOST_COMMIT=a7d528c76
HOST_CHAIN=704fe5a1b6bd
IN_GAME_FC=216=1,217=0,218=1,219=1,221=0,223=1,236=0    # steady-state host FC parity (nvn_mtl.m + dmsh_chain.h at a7d528c76)
FALLBACK_FC=216=1               # the unspecialized fallback only; say so in the output if you use it
