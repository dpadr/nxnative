# Donkey Kong Bananza (040074A01BF12000): the rewriter's patches of this game's own builds. dm/tools/patch_nso.py loads every profile's patches.py and applies those of a module's NSO
# build ID; CUTS, OBS and FRAME_STEP as described there ("Registered patches"). Patches of Nintendo SDK module builds are in dm/tools/sdk_patches.py
from nso_asm import ADRP, B


def frame_step(ctx):
    # v458752 main: render scale only (state +0x10, float written by the loader: DM_RENDER_SCALE, 1.0 by default); no frame-step stubs, so the game keeps its own interval logic.
    # main+0x78fdc sizes the 3D views: a float scale pair from the settings at +0x1b0 / +0x1b4 (loaded at main+0x79024; 0.8 docked of a 2880x1620 base, 1.0 handheld of 1920x1080)
    # times each view's integer base size (main+0x790a4 .. main+0x790d0, stored at view +0x770 / +0x774). The stub multiplies the pair by the factor, so the game's own dynamic
    # resolution still works under it. x10 is written again at main+0x79034 before it is read; s17 is caller-saved and not set in the function before the site (it calls main+0x7e64c
    # just before), so neither is live. 1.0 multiplies by one: the original sizes
    ctx.site(0x79024, '00b141bd01b541bd')
    start = ctx.here()
    for w in (0xbd41b100,   # ldr s0,[x8,#0x1b0]  (original)
              0xbd41b501):  # ldr s1,[x8,#0x1b4]  (original)
        ctx.emit(w)
    ctx.emit(ADRP(10, ctx.here(), ctx.state))
    for w in (0xbd401151,   # ldr s17,[x10,#0x10] render scale
              0x1e202228,   # fcmp s17,#0.0
              0x5400006d,   # b.le skip (+12)     not set
              0x1e310800,   # fmul s0,s0,s17
              0x1e310821):  # fmul s1,s1,s17
        ctx.emit(w)
    ctx.emit(B(ctx.here(), 0x7902c))   # skip: back after the loads
    ctx.put(0x79024, [B(0x79024, start), 0xd503201f], "3D view scale x the host render scale (1.0 = original)"); ctx.render_scale = 1


FRAME_STEP = {'e25c90c1c136638885659fd55bf8a03b': frame_step}

# How general each patch is and could be (dm/tools/docs_patches.py "Binding", listed in docs/agents/game-patches.md): what, its binding now, the loosest it could have (goal),
# purpose, why; blocked or kept: why the gap stays open (cannot close yet, or left open on purpose); checked: what was checked on game files (else a judgement)
BINDING = [
    {'what': 'render scale', 'now': 'build', 'goal': 'game', 'purpose': 'frame rate',
     'why': "the game's own view-size function",
     'blocked': 'frame-step stubs have no function-matched form yet'},
]
