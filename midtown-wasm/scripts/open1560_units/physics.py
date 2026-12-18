"""Standalone physics passes translated from the pinned Open1560 assembly.

Mover storage and the existing gather/registration functions are private to
phys.cpp. Extend that translation unit rather than reproducing its definition
of mmPhysMover or hardcoding the historical 128-mover limit. Engine fields
are used by name, since ARTS_STANDALONE removes development-only members.
"""

from hashlib import sha256


def _replace(original, anchor, replacement):
    if original.count(anchor) != 1:
        raise ValueError(f"Unexpected Open1560 physics source at {anchor!r}")
    return original.replace(anchor, replacement)


def _physics_header(original):
    return _replace(original, "    static const i32 MAX_ACTIVE_ROOMS = 64;", """\
    friend class mmPhysExec;
    void RefreshPlayerColliders();
    void ResolveMover(i32 index, bool skip_attached_terrain, bool player_pass);
    static const i32 MAX_ACTIVE_ROOMS = 64;""")


def _base_camera(original):
    return _replace(original, "    b16 Active;", """\
    friend class mmViewCS;
    friend class mmPlayer;
    friend class TransitionCS;
    b16 Active;""")


def _view_header(original):
    # SetWideFOV, ToggleDash, SetCurrentCam and the view constructor use
    # offsets +88, +A8, +B0 and +BC in the original 32-bit camera.
    original = _replace(original, '#include "arts7/linear.h"', '#include "arts7/linear.h"\n#include "data7/callback.h"')
    original = _replace(original, "class CarCamCS;", "class BaseCamCS;\nclass CarCamCS;")
    return _replace(original, "    u8 gap88[0x38];", """\
    i32 WideFov;
    i16 TransitionMode;
    f32 TransitionDuration;
    Callback TransitionCallback;
    BaseCamCS* CurrentCamera;
    BaseCamCS* TargetCamera;
    BaseCamCS* TransitionCamera;
    i32 field_B4;
    i32 TransitionLocked;
    asCamera* Camera;""")


def _physics_source(original):
    if original.count("struct mmPhysMover\n{") != 1 or original.count("void mmPhysExec::Update()") != 1:
        raise ValueError("Unexpected Open1560 mover implementation")
    return original + "\n\n" + _STEPS + _COLLISIONS


PORTS = {
    "mmphysics/phys.h": ("e0e9c4a134d7928c0322673b397b2a5f812798bae9fadb770faf9f45658218e6", _physics_header),
    "mmphysics/phys.cpp": ("d88ca30174f3c438d3fedaa588a8147f22e86f93c3ae95c31f7209e8e2f51c68", _physics_source),
    "mmcamcs/basecamcs.h": ("ee28b3e279ada5720e9260dcced6c62d4f740812a7ab952a4cb630d47e8fb0c9", _base_camera),
    "mmcamcs/viewcs.h": ("3b8dc1433441569caac3a64512342e4925b8f27264613a105da8dc8b4ea56527", _view_header),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 physics assembly")
    return _DEPENDENCIES


_DEPENDENCIES = r"""// Generated from the pinned GPL-3.0 Open1560 sources.
#include "data7/cache.h"
#include "data7/hash.h"
#include "mmcamcs/basecamcs.h"
#include "mmcamcs/viewcs.h"
#include "mmcity/cellrend.h"
#include "mmcity/cullcity.h"
#include "mmdyna/bndtmpl.h"
#include "mmdyna/isect.h"
#include <cstdint>

#if defined(ARTS_DEV_BUILD) || !defined(ARTS_STANDALONE)
#error The Open1560 physics translation targets the standalone build only.
#endif
static_assert(sizeof(void*) == 4 && sizeof(Matrix34) == 48);
static_assert(sizeof(mmIntersection) == 0xb0);
static_assert(sizeof(mmViewCS) == sizeof(asLinearCS) + 0x38);

// sym_77EEE8, the same table used by the bound loader and Release.
// ConstString owns the key buffer. Remove the entry before freeing it.
HashTable mmBoundTemplates(128, "mmBoundTemplate");

mmCullCity* mmCullCity::Instance {};
i32 mmBoundTemplate::MaxPerBucket {};
i32 mmBoundTemplate::NumIndexs {};
u16* mmBoundTemplate::ConstructionTable {};
i32 mmBoundTemplate::DrawGrid {};
i32 mmBoundTemplate::WinID {};

void mmViewCS::Update()
{
    CurrentCamera->Update();
    Matrix = CurrentCamera->camera_;
    asLinearCS::Update();
}

i16 mmCullCity::GetRoomFlags(i16 id)
{
    asPortalCell* cell = RenderWeb.GetCell(id);
    return cell ? static_cast<mmCellRenderer*>(cell->CellRenderer)->RoomFlags : 0;
}

i16 mmCullCity::GetHitId(Vector3& position)
{
    asPortalCell* cell = RenderWeb.GetStartCell(position, nullptr, nullptr);
    return cell ? static_cast<i16>(cell->CellIndex) : 0;
}

void mmIntersection::InitSegment(const Vector3& from, const Vector3& to, mmBoundTemplate* bound,
    i32 type, i32 flags)
{
    InitTransformedSegment(from, to, bound, type, flags);
    Min = LocalMin;
    Max = LocalMax;
}

void mmIntersection::InitTransformedSegment(const Vector3& from, const Vector3& to, mmBoundTemplate* bound,
    i32 type, i32 flags)
{
    Type = type;
    field_4 = flags;
    BoundTemplate = bound;
    field_70 = 0;
    field_7C = field_74 = field_6C = 0.0f;
    LocalMin = from;
    LocalMax = to;
    Size = LocalMax - LocalMin;
    MagnitudeSqr = Size.Mag2();
}

void mmIntersection::InitTransformedSphere(const Vector3& center, f32 radius, mmBoundTemplate* bound, i32 type)
{
    Type = type;
    BoundTemplate = bound;
    LocalCenter = Center = center;
    Radius = radius;
    RadiusSqr = radius * radius;
    field_70 = 0;
    field_7C = field_74 = 0.0f;
}

void mmIntersection::Transform(const Matrix34* transform)
{
    if (Type == 5 || Type == 6)
    {
        if (transform)
            LocalCenter.Dot(Center, *transform);
        else
            LocalCenter = Center;
        return;
    }

    if (transform)
    {
        LocalMin.Dot(Min, *transform);
        LocalMax.Dot(Max, *transform);
    }
    else
    {
        LocalMin = Min;
        LocalMax = Max;
    }
    Size = LocalMax - LocalMin;
}

mmBoundTemplate::mmBoundTemplate()
    : RefCount {}, Handle {}, PageState {}, Center {}, Radius {}, RadiusSqr {},
      BBMin {}, BBMax {}, NumVerts {}, NumPolys {}, Verts {}, Polygons {},
      NumHotVerts1 {}, NumHotVerts2 {}, NumEdges {}, HotVerts {}, EdgeVerts1 {},
      EdgeVerts2 {}, EdgePlaneNs {}, EdgePlaneDs {}, XDim {}, YDim {}, ZDim {},
      RowOffsets {}, BucketOffsets {}, RowBuckets {}, FixedHeights {}, XScale {}, ZScale {}, Flags {}, field_AC {}
{
    MaxPerBucket = NumIndexs = DrawGrid = WinID = 0;
    ConstructionTable = nullptr;
}

mmBoundTemplate::~mmBoundTemplate()
{
    if (Name)
    {
        mmBoundTemplates.Delete(Name.get());
        Name.reset();
    }

    // Paged storage belongs to DataCache. Development mode allocates
    // the individual geometry arrays through the engine allocation hooks.
    if (DevelopmentMode)
    {
        ::operator delete(FixedHeights);
        ::operator delete(RowBuckets);
        ::operator delete(RowOffsets);
        ::operator delete(BucketOffsets);
        ::operator delete(Polygons);
        ::operator delete(Verts);
        ::operator delete(EdgeVerts1);
        ::operator delete(EdgeVerts2);
        ::operator delete(EdgePlaneNs);
        ::operator delete(EdgePlaneDs);
    }
}

namespace {
void validateBound(std::uintptr_t address, const char* operation)
{
    if (!address)
        Quitf("'%s' on NULL ptr", operation);
    if (address == 0xcdcdcdcdu)
        Quitf("'%s' on uninitialized ptr (0xCD).", operation);
    if (address == 0xddddddddu)
        Quitf("'%s' on deleted ptr (0xDD).", operation);
}
}

void mmBoundTemplate::ValidatePtr(char* operation)
{
    validateBound(reinterpret_cast<std::uintptr_t>(this), operation);
}

void mmBoundTemplate::AddRef()
{
    validateBound(reinterpret_cast<std::uintptr_t>(this), "AddRef");
    ++RefCount;
}

i32 mmBoundTemplate::Release()
{
    validateBound(reinterpret_cast<std::uintptr_t>(this), "Release");
    const auto left = --RefCount;
    if (!left)
        delete this;
    return static_cast<i32>(left);
}

i32 mmBoundTemplate::LockIfResident()
{
    return PageState > 1 && (!Handle || CACHE.Lock(&Handle));
}

void mmBoundTemplate::Unlock()
{
    if (Handle)
        CACHE.Unlock(Handle);
}
"""


_STEPS = r"""// Physics dispatch and frame bookkeeping, game.asm 265653-267123.
// Standalone has no physics_bank_open_, debug drawing or PGRAPH pages.
#include "agiworld/meshset.h"
#include "arts7/cullmgr.h"
#include "data7/timer.h"
#include "mmcamcs/viewcs.h"
#include "mmcityinfo/state.h"
#include "mmphysics/bound.h"
#include <limits>

// Standalone b32 may be bool, so the disabled array need not be 128 bytes.
static_assert(sizeof(mmPhysMover) == 0x114 + MAX_COLLIDABLES_PER_ENTRY * sizeof(b32));
static_assert(sizeof(mmEdgeBodyIsect) == 0xf4);

namespace {
void clearMovers(bool clear_flags)
{
    for (auto& mover : Movers)
    {
        mover.NumMovers = mover.NumColliders = 0;
        for (auto& disabled : mover.DisabledColliders)
            disabled = false;
        if (clear_flags)
            mover.Flags = 0;
    }
    MoverCount = 0;
}

double instanceRadius(mmInstance* instance)
{
    auto* mesh = instance->GetMeshSet(INST_LOD_HIGH, 0);
    return mesh ? static_cast<double>(mesh->Radius) * instance->GetScale() : 0.0;
}

bool overlappingMovers(const Vector3& a, const Vector3& b, f32 first, f32 second)
{
    // game.asm loc_4D513B uses binary32 spills for one factor of x, y
    // and radius, but keeps both copies of z on the floating point stack.
    const double x = static_cast<double>(a.x) - b.x;
    const double y = static_cast<double>(a.y) - b.y;
    const double z = static_cast<double>(a.z) - b.z;
    const double radius = static_cast<double>(first) + second;
    return radius * static_cast<f32>(radius) >= y * static_cast<f32>(y) + z * z + x * static_cast<f32>(x);
}

i16 otherRoom(const asPortalEdge& edge, i16 room)
{
    return static_cast<i16>((edge.Cell1->CellIndex == room ? edge.Cell2 : edge.Cell1)->CellIndex);
}

double portalDistance(const asPortalEdge& edge, const Vector3& pos)
{
    const auto& p = edge.Plane;
    return std::abs(static_cast<double>(p.x) * pos.x + static_cast<double>(p.y) * pos.y +
        static_cast<double>(p.z) * pos.z + p.w);
}
}

void mmPhysicsMGR::Init(asInertialCS* ics, mmViewCS* view)
{
    ObjectsChain = &CullCity()->ObjectsChain;
    if (ics && view)
    {
        PlayerICS = ics;
        PlayerVCS = view;
    }
    HitIdBound = CullCity()->HitIdBound;
    Reset();
}

void mmPhysicsMGR::Shutdown()
{
    HitIdBound = nullptr;
}

void mmPhysicsMGR::Reset()
{
    clearMovers(false);
    NumActiveRooms = 0;
    asNode::Reset();
}

void mmPhysicsMGR::Cull()
{
    // The pinned patch resets MoverCount on paused frames too.
    clearMovers(true);
}

void mmPhysicsMGR::UpdatePaused()
{
    if (PlayerVCS)
        PlayerVCS->Update();
    CullMgr()->DeclareCullable(this);
    CullMgr()->DeclarePrint(this);
}

i32 mmPhysicsMGR::ClosestNeighboringCullRoom(i32 index)
{
    const auto room = Movers[index].Instance->ChainId;
    auto* cell = CullCity()->RenderWeb.GetCell(room);
    i16 nearest = -1;
    f32 best = std::numeric_limits<f32>::infinity();
    for (auto* link = cell ? cell->Edges : nullptr; link; link = link->Next)
    {
        const auto candidate = otherRoom(*link->Edge, room);
        const f32 distance = static_cast<f32>(portalDistance(*link->Edge, MoverPositions[index]));
        const auto flags = CullCity()->GetRoomFlags(candidate);
        if (distance < 2.0f * MoverRadiuses[index] && distance < best && !(flags & ROOM_FLAG_4))
        {
            best = distance;
            nearest = candidate;
        }
    }
    return nearest;
}

void mmPhysicsMGR::Update()
{
    Timer timer;
    NumActiveRooms = NumBounds = 0;
    for (i32 i = 1; i < MoverCount; ++i)
        Movers[i].Instance->ClearFlags(INST_FLAG_COLLIDED_PLAYER);

    PlayerInst = Movers[0].Instance;
    for (i32 i = 0; i < MoverCount; ++i)
    {
        auto& mover = Movers[i];
        MoverRadiuses[i] = static_cast<f32>(instanceRadius(mover.Instance));
        MoverPositions[i] = mover.Instance->GetPos();
        if ((mover.Flags & (MOVER_FLAG_COLLIDE_MOVERS | MOVER_FLAG_20)) && (i || !PlayerICS))
        {
            const bool terrain = (mover.Flags & MOVER_FLAG_20) != 0;
            if (terrain)
                mover.Flags |= MOVER_FLAG_COLLIDE_MOVERS;
            MoverNeighbours[i] = static_cast<i16>(ClosestNeighboringCullRoom(i));
            GatherCollidables(i, terrain ? INST_FLAG_TERRAIN : 0);
        }
    }

    // Pairs are assigned only to the lower index. The later update pass
    // may extend these lists through NewMover while processing impacts.
    for (i32 i = 0; i < MoverCount; ++i)
    {
        auto& mover = Movers[i];
        if (!(mover.Flags & MOVER_FLAG_COLLIDE_MOVERS))
            continue;
        for (i32 j = i + 1; j < MoverCount; ++j)
        {
            const auto room = Movers[j].Instance->ChainId;
            if (room != mover.Instance->ChainId && room != MoverNeighbours[i])
                continue;
            if (overlappingMovers(MoverPositions[i], MoverPositions[j], MoverRadiuses[i], MoverRadiuses[j]))
                mover.AddMover(&Movers[j]);
        }
    }
    PhysExec.OnlyPlayer = ReduceOversampling != 0;
    OverSample.Update();
    if (ReduceOversampling)
        UpdateEverythingButPlayer();
    CullMgr()->DeclareCullable(this);
    PhysUpdate = timer.Time();
}

void mmPhysicsMGR::RefreshPlayerColliders()
{
    if (PlayerICS)
    {
        MoverPositions[0] = Movers[0].Instance->GetPos();
        Movers[0].NumColliders = 0;
        MoverNeighbours[0] = static_cast<i16>(ClosestNeighboringCullRoom(0));
        GatherCollidables(0, 0);
    }
}

void mmPhysicsMGR::ResolveMover(i32 index, bool skip_attached_terrain, bool player_pass)
{
    auto& mover = Movers[index];
    const bool moving = mover.Instance && mover.Instance->TestFlags(INST_FLAG_100);
    if ((mover.Flags & MOVER_FLAG_COLLIDE_TERRAIN) && !(skip_attached_terrain && (mover.Flags & MOVER_FLAG_PLAYER)))
        CollideTerrain(mover.Instance);

    if (player_pass)
    {
        for (i32 j = 0; j < mover.NumMovers; ++j)
            if (mover.Movers[j]->Flags & MOVER_FLAG_COLLIDE_TERRAIN)
                CollideTerrain(mover.Movers[j]->Instance);
    }
    else if (!(mover.Flags & MOVER_FLAG_COLLIDE_MOVERS))
        return;

    for (i32 j = 0; j < mover.NumMovers; ++j)
    {
        auto* other = mover.Movers[j]->Instance;
        if (!other) // Pinned ignored-mover patch.
            continue;
        const bool dynamic = other->TestFlags(INST_FLAG_100);
        CollideInstances(mover.Instance, other, moving * 2 + dynamic, moving + dynamic * 2);
    }
    for (i32 j = 0; j < mover.NumColliders; ++j)
        if (!mover.DisabledColliders[j])
            CollideInstances(mover.Instance, mover.Colliders[j], moving * 2, moving);
}

void mmPhysExec::DoUpdateAll()
{
    for (i32 i = 0; i < MoverCount; ++i)
        if (Movers[i].Flags & MOVER_FLAG_ACTIVE)
            Movers[i].Entity->Update();
    PHYS.RefreshPlayerColliders();
    for (i32 i = 0; i < MoverCount; ++i)
        if (Movers[i].Flags)
            PHYS.ResolveMover(i, false, false);
    for (i32 i = 0; i < MoverCount; ++i)
        if (Movers[i].Flags & MOVER_FLAG_ACTIVE)
            Movers[i].Entity->PostUpdate();
    if (PHYS.PlayerVCS)
        PHYS.PlayerVCS->Update();
}

void mmPhysExec::DoUpdatePlayerOnly()
{
    auto& player = Movers[0];
    if (player.Flags & MOVER_FLAG_ACTIVE)
        player.Entity->Update();
    for (i32 i = 0; i < player.NumMovers; ++i)
        if (player.Movers[i]->Flags & MOVER_FLAG_ACTIVE)
            player.Movers[i]->Entity->Update();

    PHYS.RefreshPlayerColliders();
    PHYS.ResolveMover(0, false, true);

    if (player.Flags & MOVER_FLAG_ACTIVE)
        player.Entity->PostUpdate();
    for (i32 i = 0; i < player.NumMovers; ++i)
        if (player.Movers[i]->Flags & MOVER_FLAG_ACTIVE)
            player.Movers[i]->Entity->PostUpdate();
    if (PHYS.PlayerVCS)
        PHYS.PlayerVCS->Update();
}

void mmPhysicsMGR::UpdateEverythingButPlayer()
{
    for (i32 i = 0; i < Movers[0].NumMovers; ++i)
        Movers[0].Movers[i]->Flags |= MOVER_FLAG_PLAYER;

    for (i32 i = 1; i < MoverCount; ++i)
        if ((Movers[i].Flags & (MOVER_FLAG_ACTIVE | MOVER_FLAG_PLAYER)) == MOVER_FLAG_ACTIVE)
            Movers[i].Entity->Update();
    for (i32 i = 1; i < MoverCount; ++i)
        if (Movers[i].Flags)
            PHYS.ResolveMover(i, true, false);
    for (i32 i = 1; i < MoverCount; ++i)
        if ((Movers[i].Flags & (MOVER_FLAG_ACTIVE | MOVER_FLAG_PLAYER)) == MOVER_FLAG_ACTIVE)
            Movers[i].Entity->PostUpdate();
}
"""


_COLLISIONS = r"""
// Collision dispatch, game.asm 267262-268470. Edge and impact work goes
// to the engine's narrow-phase routines in mmdyna and mmphysics.
namespace {
mmBoundTemplate* lockRoomBound(i16 id)
{
    auto& web = CullCity()->RenderWeb;
    ArAssert(id != web.MaxCells, "id!=MaxCells");
    if (id < 0 || id >= web.MaxCells)
        return nullptr;
    if (auto* bound = web.Bounds[id].get())
    {
        if (bound->LockIfResident())
            return bound;
        bound->PageIn();
    }
    return nullptr;
}

i16 extraChicagoRoom(i16 id)
{
    switch (id)
    {
    case 0x42c: case 0x4bc: case 0x496: case 0x4da: case 0x4d9: return 13;
    case 0x4de: case 0x596: return 60;
    case 0x400: case 0x45a: case 0x4a0: case 0x49f: return 6;
    default: return 0;
    }
}
}

i32 mmPhysicsMGR::Collide(mmIntersection* isect, i32 type, i16 room, i16)
{
    if (type == PHYS_COLLIDE_HITID)
        return CullCity()->RenderWeb.HitIdBound->Collide(isect);
    if (type != PHYS_COLLIDE_ROOM)
        return 0;
    if (!room)
        room = CullCity()->GetHitId(isect->LocalMin);

    auto& web = CullCity()->RenderWeb;
    auto* bound = web.HasHitIdBound ? lockRoomBound(room) : nullptr;
    i32 result;
    if (bound)
    {
        result = bound->Collide(isect);
        bound->Unlock();
    }
    else
        result = web.HitIdBound->Collide(isect);
    return result | CollideProbe(room, isect, INST_FLAG_TERRAIN);
}

i32 mmPhysicsMGR::CollideLOS(mmIntersection* isect, i32, i16 first, i16 second)
{
    if (!first || !second)
    {
        Errorf("PHYS.Collide : invalid room %d!", first ? 2 : 1);
        return 0;
    }
    i32 result = 0;
    for (auto id : {first, second})
    {
        if (auto* bound = lockRoomBound(id))
        {
            result |= bound->Collide(isect);
            bound->Unlock();
        }
    }
    return result;
}

void mmPhysicsMGR::CollideTerrain(mmInstance* instance)
{
    mmBoundTemplate* local[MAX_ACTIVE_ROOMS];
    i32 count = 0;
    bool missing = false;
    auto includeRoom = [&](i16 room) {
        ArAssert(count != MAX_ACTIVE_ROOMS, "NumLocalBounds!=64");
        if (auto* terrain = lockRoomBound(room))
            local[count++] = terrain;
        else
            missing = true;
    };
    auto unlock = [&] {
        while (count)
            local[--count]->Unlock();
    };

    const auto room = instance->ChainId;
    includeRoom(room);
    auto& web = CullCity()->RenderWeb;
    auto* cell = web.GetCell(room);
    const auto diameter = static_cast<f32>(2 * instanceRadius(instance));
    const auto position = instance->GetPos();
    for (auto* link = cell ? cell->Edges : nullptr; link && !missing; link = link->Next)
        if (portalDistance(*link->Edge, position) < diameter)
            includeRoom(otherRoom(*link->Edge, room));
    if (CHICAGO)
        if (const auto extra = extraChicagoRoom(room))
            includeRoom(extra);

    if (missing || !DrawBounds)
    {
        unlock();
        local[count++] = web.HitIdBound.get();
    }
    auto* shape = instance->GetBound();
    if (!shape)
    {
        Errorf("CollideTerrain: Attempting to collide instance without a bound template");
        unlock();
        return;
    }
    Matrix34 scratch;
    auto transform = instance->ToMatrix(scratch);
    const auto hits = shape->CollideTerrains(local, transform, EBISECTS, MAX_EBISECTS, count);
    if (hits)
    {
        auto* entity = instance->GetEntity();
        if (!entity)
        {
            entity = instance->AttachEntity();
            PHYS.NewMover(instance);
        }
        auto* body = entity->GetBound();
        const auto contacts = FindIntersections(ISECTS, MAX_ISECTS, body, nullptr, shape, nullptr,
            EBISECTS, hits, nullptr, 0);
        for (i32 i = 0; i < contacts; ++i)
            body->Impact(&ISECTS[i], nullptr, 0, 0, 0);
    }
    unlock();
}

i32 mmPhysicsMGR::CollideInstances(mmInstance* first, mmInstance* second, i32 flags, i32)
{
    auto* shape1 = first->GetBound();
    auto* shape2 = second->GetBound();
    if (!shape1 || !shape2)
    {
        Errorf("CollideInstances: Attempting to collide instances without bound templates");
        return 0;
    }
    auto* entity1 = first->GetEntity();
    auto* entity2 = second->GetEntity();
    auto* body1 = entity1 ? entity1->GetBound() : nullptr;
    auto* ics1 = entity1 ? entity1->GetICS() : nullptr;
    const bool attach1 = !entity1;
    Vector3 velocity1 {};
    if (attach1)
        velocity1 = first->GetVelocity();
    auto* body2 = entity2 ? entity2->GetBound() : nullptr;
    auto* ics2 = entity2 ? entity2->GetICS() : nullptr;
    const bool attach2 = !entity2;
    Vector3 velocity2 {};
    if (attach2)
        velocity2 = second->GetVelocity();

    Matrix34 scratch;
    auto world1 = first->ToMatrix(scratch);
    auto world2 = second->ToMatrix(scratch);
    Matrix34 relative;
    relative.Dot(world1, world2.FastInverse());
    const auto hits1 = shape1->Collide(shape2, relative, world1, world2, EBISECTS, MAX_EBISECTS,
        flags & 1, ics1, ics2, &velocity1, &velocity2);
    relative = relative.FastInverse();
    const auto hits2 = shape2->Collide(shape1, relative, world2, world1, EBISECTS + hits1, MAX_EBISECTS - hits1,
        (flags >> 1) & 1, ics2, ics1, &velocity2, &velocity1);
    const auto total = hits1 + hits2;
    if (!total)
        return 0;

    // Both tests in the original mark the second instance.
    if (first == PlayerInst || second == PlayerInst)
        second->SetFlags(INST_FLAG_COLLIDED_PLAYER);
    if (attach1)
    {
        entity1 = first->AttachEntity();
        body1 = entity1 ? entity1->GetBound() : nullptr;
    }
    if (attach2)
    {
        entity2 = second->AttachEntity();
        body2 = entity2 ? entity2->GetBound() : nullptr;
    }
    if (!entity1 || !entity2)
    {
        Warningf("CollideInstances: Attempting to collide 2 non-dynamic objects");
        return 0;
    }
    if (first->TestFlags(INST_FLAG_100))
        body1->AudioId = 9;
    if (second->TestFlags(INST_FLAG_100))
        body2->AudioId = 9;

    i32 count;
    if (hits1)
        count = FindIntersections(ISECTS, MAX_ISECTS, body1, body2, shape1, shape2,
            EBISECTS, hits1, EBISECTS + hits1, hits2);
    else
    {
        count = FindIntersections(ISECTS, MAX_ISECTS, body2, body1, shape2, shape1,
            EBISECTS, hits2, EBISECTS, 0);
        for (i32 i = 0; i < count; ++i)
            ISECTS[i].Normal = -ISECTS[i].Normal;
    }

    if (second->TestFlags(INST_FLAG_UNHIT_BANGER))
    {
        i32 hit = 0;
        for (i32 i = 0; i < count; ++i)
            hit |= body1->Impact(&ISECTS[i], body2, 1, first->Flags, second->Flags);
        if (hit)
            second->Impact(first, &ISECTS[0].Position);
        else
            entity2->DetachMe();
    }
    else
    {
        if (attach1 || attach2) // Pinned fix: call NewMover only once.
            PHYS.NewMover(first, second);
        for (i32 i = 0; i < count; ++i)
            body1->Impact(&ISECTS[i], body2, 0, first->Flags, second->Flags);
    }
    return total;
}
"""

