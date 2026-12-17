# Splatoon Raiders (0400380020056000): the rewriter's patches of this game's own builds. dm/tools/patch_nso.py loads every profile's patches.py and applies those of a module's NSO
# build ID; CUTS, OBS and FRAME_STEP as described there ("Registered patches"). Patches of Nintendo SDK module builds are in dm/tools/sdk_patches.py
from nso_asm import ADRP, B


def frame_step(ctx):
    # v65536 main: render scale only (state +0x10, float written by the loader: DM_RENDER_SCALE, 1.0 by default); no frame-step stubs, so the game keeps its own interval logic.
    # main+0x3419660 sizes each 3D view: the viewport (2560x1440 docked, 1920x1080 handheld) x the view's scale at view +0x51a8 / +0x51ac (view stride 0x5258; 0.667 docked
    # in the first level, 1.0 in the dock dialogue) x an optional multiplier (main+0x34196f4), clamped to 8..32768 and floored to the view's alignment. The stub takes the scale
    # pair the original loads at main+0x34196c4 and multiplies it by the factor. x10 is written again before it is read on both paths after the load (main+0x34196d0, main+0x3419714)
    # and the function never uses s17, so both are free. 1.0 multiplies by one: the original sizes
    ctx.site(0x34196c0, '4a010b8b4005402d')
    start = ctx.here()
    for w in (0x8b0b014a,   # add x10,x10,x11     (original)
              0x2d400540):  # ldp s0,s1,[x10]     (original)
        ctx.emit(w)
    ctx.emit(ADRP(10, ctx.here(), ctx.state))
    for w in (0xbd401151,   # ldr s17,[x10,#0x10] render scale
              0x1e202228,   # fcmp s17,#0.0
              0x5400006d,   # b.le skip (+12)     not set
              0x1e310800,   # fmul s0,s0,s17
              0x1e310821):  # fmul s1,s1,s17
        ctx.emit(w)
    ctx.emit(B(ctx.here(), 0x34196c8))   # skip: back after the load
    ctx.put(0x34196c0, [B(0x34196c0, start), 0xd503201f], "3D view scale x the host render scale (1.0 = original)"); ctx.render_scale = 1


FRAME_STEP = {'663c2e087a083f05307f229dfc4042d5': frame_step}

# How general each patch is and could be (dm/tools/docs_patches.py "Binding", listed in docs/agents/game-patches.md): what, its binding now, the loosest it could have (goal),
# purpose, why; blocked or kept: why the gap stays open (cannot close yet, or left open on purpose); checked: what was checked on game files (else a judgement)
BINDING = [
    {'what': 'render scale', 'now': 'build', 'goal': 'game', 'purpose': 'frame rate',
     'why': "the game's own view-size function",
     'blocked': 'frame-step stubs have no function-matched form yet'},
]
