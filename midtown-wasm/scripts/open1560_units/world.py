"""Open1560 render pass reset and development library checks."""

import re


def generate(assembly):
    for marker in ("?Update@asRenderWeb@@UAEXXZ PROC PUBLIC", "?CheckLibraries@@YAXXZ PROC PUBLIC",
                   "?LibOutOfDate@@YAHPAD0@Z PROC PUBLIC", "?ZREAD@@3HA dd 1", "?ZWRITE@@3HA dd 1",
                   "?ScreenClearY@@3MA dd 0447A0000r", "?EnableSubClip@@3HA dd 1",
                   "?ShadowZBias@@3MA dd 3CCCCCCDh", "?Front2Back@@3HA dd ?", "sym_6A8E9C dd ?"):
        if marker not in assembly:
            raise ValueError(f"Changed render pass setup: {marker}")
    checks = []
    for key in ("6568FC", "65690C", "65691C", "65692C", "65693C", "65694C"):
        match = re.search(rf"^asc_{key} db '(mtl/[a-z]+\.[a-z]+)',0$", assembly, re.M)
        if not match:
            raise ValueError(f"Expected material library path {key}")
        checks.append(match[1])
    pairs = "\n".join(f'        {{"{dst}", "{src}"}},' for dst, src in zip(checks[::2], checks[1::2]))
    return SOURCE.replace("@CHECKS@", pairs)


SOURCE = r'''// Translated from the pinned GPL-3.0 Open1560 sources.
#include "agi/getdlp.h"
#include "agi/rsys.h"
#include "agi/viewport.h"
#include "agisw/swrend.h"
#include "agiworld/quality.h"
#include "arts7/camera.h"
#include "data7/global.h"
#include "data7/quitf.h"
#include "mmcity/cullcity.h"

i32 ZREAD = 1;
i32 ZWRITE = 1;
i32 EnableSubClip = 1;
i32 Front2Back;
f32 ScreenClearY = 1000.0f;
f32 ShadowZBias = 0.025f;
i32 mm1TexturedSky;

void asRenderWeb::Update()
{
    PtxCount = CurrentPass = NumSubPortals[0] = NumSubPortals[1] = 0;
    mm1TexturedSky = (agiCurState.GetSoftwareRendering() & swIsInterlaced) | agiRQ.TexturedSky;
    auto* camera = CullCity()->Camera;
    i32 flags = mm1TexturedSky && camera->camera_.m3.y < ScreenClearY ? 0 : AGI_VIEW_CLEAR_TARGET;
    if (ZREAD) flags |= AGI_VIEW_CLEAR_ZBUFFER;
    if (swIsInterlaced) flags |= AGI_VIEW_CLEAR_TARGET;
    camera->clear_flags_ = flags;
    camera->viewport_->Activate();
    asPortalWeb::Update();
}

void CheckLibraries()
{
    if (!DevelopmentMode) return;
    // LibOutOfDate swaps the arguments before calling OutOfDate(dst,src).
    // Preserve those checks. A browser has no host converter or shell.
    struct Pair { char dst[32], src[32]; } libraries[] = {
@CHECKS@
    };
    for (auto& entry : libraries)
        if (OutOfDate(entry.dst, entry.src))
            Quitf("Stale development library %s. Rebuild with geo2dlp before launching.", entry.dst);
}
'''
