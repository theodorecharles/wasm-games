// Exercise the generated routines in isolation, without a game entry or
// data files. Matrix44::Dot comes from the checkout's independent C++ path.
#include <mem/cmd_param-inl.h>
#include "data7/args.h"
#include "memory/allocator.h"
#include "midtown.h"
#include "vector7/matrix34.h"
#include "vector7/matrix44.h"
#include "vector7/randmath.h"
#include "vector7/const.h"
#include "vector7/trigmath.h"
#include "arts7/benchstats.h"
#include "mmdyna/isect.h"
#include "mmcityinfo/state.h"
#include "mmnetwork/network.h"
#include "agiworld/quality.h"
#include "agi/cmodel8.h"
#include "agi/cmodelx.h"
#include "agi/palette.h"
#include "agi/rgba.h"
#include "agi/surface.h"
#include "agisw/swrend.h"
#include <cstddef>
#include <cstdio>
#include <cstring>

static_assert(offsetof(mmStatePack, field_142) == 0x142);
static_assert(offsetof(mmStatePack, field_238) == 0x238);
static_assert(offsetof(mmStatePack, Interlaced) == 0x2F4);
static_assert(offsetof(asBenchStats, LCSUpdates) == 0x40);
static_assert(offsetof(mmIntersection, Position) == 0x80);

static bool matches(const Matrix34& lhs, const Matrix34& rhs)
{
    Matrix34 actual;
    actual.Dot(lhs, rhs);
    const Matrix44 expanded(actual);
    Matrix44 copied(expanded);
    if (std::memcmp(&copied, &expanded, 64) || copied.m3.w != 1.0f ||
        copied.m0.w || copied.m1.w || copied.m2.w) return false;
    Matrix44 expected;
    expected.Dot(Matrix44(lhs), Matrix44(rhs));
    float a[16], b[16];
    std::memcpy(a, &copied, sizeof(a));
    std::memcpy(b, &expected, sizeof(b));
    for (int i = 0; i < 16; ++i) {
        if (!std::isfinite(a[i]) || std::abs(a[i] - b[i]) > 1e-5f) return false;
    }
    return true;
}

static bool testRotationSolve()
{
    // The vehicle preview rotates a vector directly. The contact solver
    // recovers the input from the equivalent matrix without translation.
    constexpr Vector3 original {2.25f, -3.5f, 1.125f};
    const Vector3 axes[] {XAXIS, YAXIS, ZAXIS};
    for (int i = 0; i < 3; ++i) {
        for (int n = -64; n <= 64; ++n) {
            const float angle = n / 8.0f;
            Vector3 moved = original;
            moved.Rotate(angle, "xyz"[i]);
            Matrix34 matrix {};
            matrix.m3 = {-20, 7, 14};
            matrix.RotateAbs(axes[i], angle);
            if (MathSpeed == 2 && !n) {
                // RotateAbs special-cases zero to the identity. Vector3::Rotate
                // always samples the table. Its truncated phase is 255 here.
                if (matrix.m0.x != 1 || matrix.m1.y != 1 || matrix.m2.z != 1 ||
                    matrix.m0.y || matrix.m1.z || matrix.m2.x) return false;
                const float s = TRIGMATH_COSTABLE[255];
                if (i == 0) { matrix.m1.z = s; matrix.m2.y = -s; }
                if (i == 1) { matrix.m2.x = s; matrix.m0.z = -s; }
                if (i == 2) { matrix.m0.y = s; matrix.m1.x = -s; }
            }
            const auto result = matrix.SolveSVD(moved);
            if (!(std::abs(result.x - original.x) < 0.0002f &&
                  std::abs(result.y - original.y) < 0.0002f &&
                  std::abs(result.z - original.z) < 0.0002f)) {
                std::printf("Axis %d sample %d mode %d produced %g %g %g\n",
                            i, n, MathSpeed, result.x, result.y, result.z);
                return false;
            }
        }
    }
    const Matrix34 singular {{2,0,0}, {}, {}, {-80,30,40}};
    const auto reduced = singular.SolveSVD({4,0,0});
    return reduced.x == 2 && !reduced.y && !reduced.z;
}

int main()
{
    const Matrix34 identity {{1,0,0}, {0,1,0}, {0,0,1}, {0,0,0}};
    const Matrix34 transform {{0,1,0}, {-1,0,0}, {0,0,1}, {-2,4,6}};
    const Matrix44 expanded(transform);
    if (expanded.m0.y != 1 || expanded.m1.x != -1 || expanded.m2.z != 1 ||
        expanded.m3.x != -2 || expanded.m3.y != 4 || expanded.m3.z != 6) return 1;
    if (!matches(identity, transform) || !matches(transform, identity)) return 2;
    for (int sample = -64; sample <= 64; ++sample) {
        const float t = sample / 17.0f;
        const Matrix34 motion {{t, 3.5f, -1}, {-2, 0, t}, {2, t, -3}, {t, -4.75f, 7}};
        if (!matches(transform, motion) || !matches(motion, transform) || !matches(motion, motion)) return 3;
    }
    asBenchStats before {}, after {};
    before.LCSUpdates = 5;
    before.field_4C = 9;
    before.UpdateTime = 11.0f;
    after.Current(&before);
    if (before.LCSUpdates || before.field_4C || before.UpdateTime != 11 ||
        after.LCSUpdates != 5 || after.field_4C != 9) return 4;
    after.field_34 = 123;
    after.Reset();
    if (after.LCSUpdates || after.field_4C || after.field_34 != 123) return 5;
    before.field_4 = 9;
    before.field_18 = 10;
    before.UpdateTime = 0.25f;
    before.field_30 = 0.5f;
    after.Average(&before, 1.5f, 4);
    if (after.field_0 != 3 || after.field_4 != 2 || after.field_18 != 3 ||
        after.UpdateTime != 62.5f || after.field_30 != 125 || after.field_34 != 123) return 20;
    after.Average(&before, 1, 0);
    if (after.field_0 != 1 || after.field_4 != 9 || after.UpdateTime != 250) return 21;
    if (NETMGR.InSession() || NETMGR.InLobby() || NETMGR.IsHost()) return 22;
    NETMGR.Deallocate();
    NETMGR.Logout();
    NETMGR.Deallocate();
    if (NETMGR.InSession() || NETMGR.InLobby() || NETMGR.IsHost()) return 23;
    if (ORIGIN.x || ORIGIN.y || ORIGIN.z || XAXIS.x != 1 || YAXIS.y != 1 || ZAXIS.z != 1) return 24;
    Matrix34 turn = transform;
    for (MathSpeed = 0; MathSpeed <= 2; ++MathSpeed) {
        if (!testRotationSolve()) return 30;
        turn.RotateAbs(ZAXIS, 1.57079632679f);
        // The original fastest mode truncates to a 1/1024-turn table.
        const float expectedCos = MathSpeed == 2 ? TRIGMATH_COSTABLE[255] : 0;
        constexpr float error = 0.00002f;
        if (std::abs(turn.m0.x - expectedCos) > error || std::abs(turn.m0.y - 1) > error ||
            std::abs(turn.m1.x + 1) > error || turn.m3.x != -2 || turn.m3.y != 4) {
            std::printf("Rotation mode %d produced %g %g %g at %g %g\n",
                MathSpeed, turn.m0.x, turn.m0.y, turn.m1.x, turn.m3.x, turn.m3.y);
            return 25;
        }
        turn.RotateAbs(ORIGIN, 0);
        if (turn.m0.x != 1 || turn.m1.y != 1 || turn.m2.z != 1 || turn.m3.z != 6) return 26;
    }
    MathSpeed = 0;
    alignas(u32) u8 pixels[48] {};
    agiSurfaceDesc surface {};
    surface.Pitch = -16;
    surface.Surface = pixels + 32;
    const agiRgba sample {0xe3, 0x91, 0x37, 0xa6};
    struct Format { agiColorModel* model; u32 packed; };
    const Format formats[] = {
        {&ColorModelRGB555, 0x7246}, {&ColorModelRGB555_Rev, 0x1a5c},
        {&ColorModelRGB565, 0xe486}, {&ColorModelRGB565_Rev, 0x349c},
        {&ColorModelRGB888, 0xe39137}, {&ColorModelRGB888_Rev, 0x3791e3},
        {&ColorModelRGBA5551, 0xf246}, {&ColorModelRGBA4444, 0xae93},
        {&ColorModelARGB, 0xa6e39137}, {&ColorModelABGR, 0xa63791e3}
    };
    for (const auto& [model, packed] : formats) {
        if (model->GetColor(sample) != packed || model->FindColor(sample) != packed) return 27;
        model->SetPixel(&surface, 1, 1, packed);
        if (model->GetPixel(&surface, 1, 1) != packed || model->Filter(packed, packed, packed, packed) != packed)
            return 28;
    }
    agiColorModel8 indexed(&agiPal);
    if (indexed.GetColor(sample) != 1 || indexed.GetColor(sample) != 1 || agiPal.ColorCount != 2) return 29;
    mmIntersection hit;
    if (hit.HitPoly || hit.field_AC || hit.Position.x || hit.Normal.z) return 6;
    hit.Type = 3;
    hit.Position.x = 9;
    hit.Reset();
    if (hit.Position.x || hit.Type != 3) return 7;
    mmEdgeBodyIsect edge;
    static_assert(offsetof(mmEdgeBodyIsect, Flags) == 0 && offsetof(mmEdgeBodyIsect, Start) == 4);
    static_assert(offsetof(mmEdgeBodyIsect, field_F0) == 240 && sizeof(edge) == 244);
    u8 marker = 1;
    edge.Flags = -1;
    edge.Start = {1, -2, 3};
    edge.field_F0 = &marker;
    edge.Reset();
    if (edge.Flags || edge.field_F0 || edge.Start.x != 1 || edge.Start.y != -2 || edge.Start.z != 3) return 8;
    if (gRandSeed != 1 || LogRandomCalls || MMSTATE.AudFlags || MMSTATE.CurrentCar) return 9;
    MMSTATE.SetDefaults();
    if (MMSTATE.GameState != mmGameState::Menus || MMSTATE.GameMode != mmGameMode::Cruise ||
        MMSTATE.AudFlags != 0x267 || MMSTATE.DisableAI || MMSTATE.HasMidtownCD ||
        !MMSTATE.AutoTransmission || !MMSTATE.ShowPositions || MMSTATE.Interlaced) return 10;
    Matrix34 inverse, product, transposed;
    inverse.FastInverse(transform);
    product.Dot(transform, inverse);
    if (product.m0.x != 1 || product.m1.y != 1 || product.m2.z != 1 ||
        product.m3.x || product.m3.y || product.m3.z) return 11;
    transposed.Transpose(transform);
    if (transposed.m0.y != -1 || transposed.m1.x != 1 || transposed.m3.x != -2) return 12;
    product.Dot3x3(transform, transposed);
    if (product.m0.x != 1 || product.m1.y != 1 || product.m2.z != 1) return 13;
    product.Scale(2, 3, 4);
    product.Scale(0.5f);
    if (product.m0.x != 1 || product.m1.y != 1.5f || product.m2.z != 2) return 14;
    Matrix44 unit;
    unit.Identity();
    if (unit.m0.x != 1 || unit.m1.y != 1 || unit.m2.z != 1 || unit.m3.w != 1 ||
        unit.m0.z || unit.m3.x) return 15;
    if (swFbWidth != 320 || swFbHeight != 200 || agiRQ.FarClip != 800 ||
        !agiRQ.EnvMap || agiRQ.TextureQuality != AGI_QUALITY_HIGH) return 16;
    const auto baseline = CURHEAP->GetHeapUsed();
    for (int i = 0; i < 64; ++i) {
        ArgSet flags;
        const char* args[] = {"engine", "-v", "first", "-v", "second", "-video", "third"};
        flags.ParseArgs(7, args);
        if (!flags['v'] || std::strcmp(flags['v']->sValues[0], "second")) return 17;
    }
    if (CURHEAP->GetHeapUsed() != baseline) return 18;
    char exe[] = "engine", noUi[] = "-noui", keyboard[] = "-keyboard", car[] = "-v", name[] = "fixture";
    char ambient[] = "-ambient", circuit[] = "-circuit", count[] = "8", scale[] = "-damagescale";
    char* args[] = {exe, car, name, noUi, ambient, count, circuit, keyboard, scale};
    GBArgs.ParseArgs(9, const_cast<const char**>(args));
    if (!MMSTATE.ParseStateArgs(9, args) || MMSTATE.InputType != mmInputType::Keyboard ||
        MMSTATE.GameState != mmGameState::Drive || MMSTATE.GameMode != mmGameMode::Cruise ||
        std::strcmp(MMSTATE.CarName, name) || MMSTATE.AmbientCount != 8 || GlobalDamageScale != 1.45f) return 19;
    std::puts("1161 vehicle preview rotations and contact solver round trips plus three singular systems passed");
    std::puts("389 matrix comparisons, axis rotations, 11 color models, statistics, offline state and launch options passed");
    return 0;
}
