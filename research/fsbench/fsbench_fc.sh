# The function constants fsbench must use to match the game (FSBENCH_FC / PAIR_FC). One copy, with the why: fsbench_fc.py beside it.
# Usage: source <toolkit>/research/fsbench/fsbench_fc.sh; FSBENCH_FC=$IN_GAME_FC fsbench ...
IN_GAME_FC=216=1,218=1,219=1    # border off, pool mark off, sparse off: main's specialization on the common non-sparse path (nvn_mtl.m)
FALLBACK_FC=216=1               # the unspecialized fallback only; say so in the output if you use it
