"""Open1560 portal visibility queries, approach roads and pedestrian dispatch."""
from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 street graph assembly")
    return _SOURCE


_SOURCE = r'''
#include "agi/viewport.h"
#include "arts7/cullmgr.h"
#include "arts7/camera.h"
#include "dyna7/gfx.h"
#include "mmai/aiPedestrian.h"
#include "mmai/aipedaudiomanager.h"
#include "mmaudio/manager.h"
#include "mmaudio/sound.h"
#include "mmcityinfo/state.h"
#include "mmai/aiIntersection.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/arraylist.h"
#include "mmcity/cullcity.h"
#include "vector7/const.h"
#include <algorithm>
#include <memory>

// game.asm 186758–186923. Save and restore the active view. During
// the visibility walk Update must not enqueue render work.
i32 asPortalWeb::BuildVisibilityList(Matrix34& camera, asPortalCell** cells, i32 capacity, f32 distance)
{
    CurrentPass = 0;
    Matrix34 view;
    view.FastInverse(camera);
    auto& params = Viewport()->GetParams();
    const auto saved = params;
    params.Camera = camera;
    params.View = view;
    params.ModelView.Dot(params.World, params.View);
    ++agiViewParameters::MtxSerial;
    params.Perspective(90, 1, 1, distance);
    auto* cull = CULLMGR;
    CULLMGR = nullptr;
    Update();
    CULLMGR = cull;
    const i32 count = NumSubPortals[0];
    if (count > capacity) Abortf(__assertFailed, "C:\\mm\\src\\mmcity\\portal.c", 193, "SP[0] <= maxOut");
    for (i32 i = 0; i < count; ++i) cells[i] = Portals[0][i].Cell;
    params = saved;
    CurrentPass = 0;
    NumSubPortals[0] = 1;
    return count;
}

namespace {
// game.asm 186926–187033. Rotate the observer in eighth turns, keeping
// the first occurrence of each cell, including across adjacent views.
template<class Query>
i32 visibilitySweep(const Vector3& position, asPortalCell** cells, i32 capacity, Query query)
{
    if (capacity <= 0) return 0;
    auto scratch = std::make_unique<asPortalCell*[]>(capacity);
    i32 stored = 0;
    for (f32 angle = 0; angle < 0x1.921fb6p+2f; angle += 0x1.921fb6p-1f)
    {
        Matrix34 camera;
        camera.Identity();
        camera.m3 = position;
        camera.m3.y += 1.f;
        camera.Rotate(YAXIS, angle);
        const i32 count = query(camera, scratch.get());
        for (i32 i = 0; i < count; ++i)
        {
            auto* cell = scratch[i];
            if (std::find(cells, cells + stored, cell) != cells + stored) continue;
            cells[stored++] = cell;
            if (stored >= capacity) Abortf(__assertFailed, "C:\\mm\\src\\mmcity\\portal.c", 223, "stored < maxOut");
        }
    }
    return stored;
}
}

i32 asPortalWeb::BuildVisibilityList(Vector3& position, asPortalCell** cells, i32 capacity, f32 distance)
{
    return visibilitySweep(position, cells, capacity, [&](Matrix34& camera, asPortalCell** visible) {
        return BuildVisibilityList(camera, visible, capacity, distance);
    });
}

namespace {
// game.asm 65362–66345. The two source-map builders differ only in
// visibility radius and destination. Keep the ordering of sink, source,
// and then the first direct intersection when a cell has both kinds.
template<class Map, class Web, class Add>
void buildApproachRoads(Map& map, Web& web, CArrayList*& roads, f32 distance, Add add)
{
    delete[] roads;
    roads = new CArrayList[web.MaxCells];
    asPortalCell* visible[300];
    asPortalCell* neighbors[80];
    for (i32 room = 0; room < web.MaxCells; ++room)
    {
        auto* cell = web.GetCell(room);
        if (!cell) continue;
        bool useNeighbors = true;
        for (i32 i = 0; i < cell->NumPtlPaths; ++i)
        {
            auto& link = *cell->PtlPaths[i];
            if (link.Type == 2 || map.Path(link.PathId)->NumSidewalks) useNeighbors = false;
        }

        auto visit = [&](aiIntersection* junction) {
            auto eye = junction->Pos;
            i32 count = web.BuildVisibilityList(eye, visible, 300, distance);
            add(&roads[room], junction->Id, visible, count);
        };
        auto collect = [&](asPortalCell* from, bool nearby) {
            for (i32 i = 0; i < from->NumPtlPaths; ++i)
            {
                auto& link = *from->PtlPaths[i];
                if (link.Type == 1)
                {
                    auto* path = map.Path(link.PathId);
                    visit(nearby ? path->Sink : map.Intersections[path->Sink->Id]);
                    visit(nearby ? path->Source : map.Intersections[path->Source->Id]);
                }
                else if (link.Type == 2)
                {
                    visit(map.Intersections[link.PathId]);
                    if (!nearby) break;
                }
            }
        };

        if (!useNeighbors)
        {
            collect(cell, false);
            continue;
        }
        i32 count = web.GetCellNeighbors(room, neighbors, 80);
        if (count <= 0) continue;
        const auto first = neighbors[0]->CellIndex;
        bool same = true;
        for (i32 i = 1; i < count; ++i)
            if (neighbors[i]->CellIndex != first) { same = false; break; }
        if (same) count = web.GetCellNeighbors(first, neighbors, 80);
        for (i32 i = 0; i < count; ++i) collect(neighbors[i], true);
    }
}

// game.asm 66348–66414.
template<class Contains>
void appendVisibleRoads(CArrayList& roads, asPortalCell** cells, i32 count, Contains contains)
{
    for (i32 i = 0; i < count; ++i)
    {
        auto& cell = *cells[i];
        for (i32 index = 0; index < cell.NumPtlPaths; ++index)
        {
            auto& link = *cell.PtlPaths[index];
            if (link.Type == 1 && !contains(link.PathId)) roads.Append(link.PathId);
        }
    }
}
}

void aiMap::CreateAmbAppRoadMap()
{
    buildApproachRoads(*this, CullCity()->RenderWeb, AmbientRoads, 250.f,
        [&](CArrayList* roads, i32 id, asPortalCell** cells, i32 count) {
            AddIntToAppRoadMap(roads, id, 0, cells, count);
        });
}

void aiMap::CreatePedAppRoadMap()
{
    buildApproachRoads(*this, CullCity()->RenderWeb, PedRoads, 50.f,
        [&](CArrayList* roads, i32 id, asPortalCell** cells, i32 count) {
            AddIntToAppRoadMap(roads, id, 0, cells, count);
        });
}

void aiMap::AddIntToAppRoadMap(CArrayList* roads, i32, f32, asPortalCell** cells, i32 count)
{
    appendVisibleRoads(*roads, cells, count, [&](i32 id) { return FindRoad(roads, id); });
}

// game.asm 72274–72349.
void aiPath::StopDestinationSources(b32 stop)
{
    for (i32 i = 0; i < Sink->NumSourcePaths; ++i)
    {
        auto* path = Sink->SourcePath(i);
        if (path->IntersectionType == 0 || path->IntersectionType == 1) path->AllwaysStop(stop);
    }
}

#ifndef ARTS_DEV_BUILD
// DrawLabelf is provided by effects.cpp in standalone builds.
ARTS_IMPORT void DrawLabelf(Vector3&, aconst char*, ...);
#endif

// game.asm 94261–94329.
void aiPedestrian::DrawDebug()
{
    Vector3 label = Matrix.m3;
    label.y += 4.f;
    DrawLabelf(label, "%d"_xconst, i32(Id));
    label.y += .25f;
    DrawLabelf(label, "%d"_xconst, i32(Segment));
    DrawColor(ColPurple);
    Vector3 start = Matrix.m3, end = Target;
    start.y += .3f;
    end.y += .3f;
    DrawLine(start, end);
}

namespace pedMotion {
extern i16 pedestrianVoiceA, pedestrianVoiceB;
}

// game.asm 94332–94625. Each quarter-second interval belongs to one
// of two variants. In cruise, skip the last index used by that variant.
namespace {
i16 pedestrianVoiceIndex(f32& elapsed, u8 variant, bool race, i16& previous)
{
    if (elapsed < 0.f || elapsed > 1.5f) return -1;
    i16 slot = 0;
    while (slot < 5 && elapsed > (slot + 1) * .25f) ++slot;
    if (variant != (slot & 1)) return -1;
    elapsed = slot < 2 ? 1.5f : elapsed + .2f;
    if (race) return i16(variant);
    if (previous == slot) slot += slot < 4 ? 2 : -2;
    previous = slot;
    return slot;
}
}

i16 aiPedestrian::GetRoamVoiceIndex()
{
    auto& previous = field_10 ? pedMotion::pedestrianVoiceB : pedMotion::pedestrianVoiceA;
    return pedestrianVoiceIndex(AIPEDAUDMGRPTR->Elapsed, field_10, false, previous);
}

i16 aiPedestrian::GetRaceVoiceIndex()
{
    auto& previous = field_10 ? pedMotion::pedestrianVoiceB : pedMotion::pedestrianVoiceA;
    return pedestrianVoiceIndex(AIPEDAUDMGRPTR->Elapsed, field_10, true, previous);
}

// game.asm 93884–94088. Startup supplies the distance and attenuation
// statics. Playback and slot ownership stay with the audio managers.
f32 aiPedestrian::s_fAudioVolume = .92f;

void aiPedestrian::PlayVoice(i16)
{
    if (AIPEDAUDMGRPTR->Capacity <= 0 || Distance >= s_fAudioMaxDistance) return;
    if (SoundIndex == -1)
    {
        if (Voice) Errorf("m_pVoiceSound not null before adding to aipedaudiomanager");
        SoundIndex = AIPEDAUDMGRPTR->Add(this);
        if (SoundIndex == -1) return;
    }
    const i16 index = MMSTATE.GameMode == mmGameMode::Cruise && !MMSTATE.NetworkStatus
        ? GetRoamVoiceIndex() : GetRaceVoiceIndex();
    if (index == -1) return;
    Voice->ActiveSound = index;
    if (!Voice->IsPlaying(0))
    {
        Voice->SetPlayPosition(0);
        Voice->PlayOnce(-1, -1);
    }
}

void aiPedestrian::CalculateAudioPanning()
{
    Vector3 local;
    local.Dot(Matrix.m3, CullCity()->Camera->GetCameraMatrix()->Inverse());
    Pan = local.x / Distance * .2f;
}

void aiPedestrian::UpdateAudio()
{
    if (SoundIndex == -1) Errorf("aiPedestrian::UpdateAudio error index number is -1");
    if (!Voice->IsPlaying(0) || Distance >= s_fAudioMaxDistance)
    {
        AIPEDAUDMGRPTR->Remove(this, SoundIndex);
        return;
    }
    field_34 = (s_fAudioMaxDistance - Distance) * s_fAttenuationMult;
    const f32 volume = field_34 * s_fAudioVolume;
    if (AUDMGRPTR->IsStereo())
    {
        const f32 previous = Pan;
        CalculateAudioPanning();
        Voice->SetPan(previous, -1);
    }
    Voice->SetVolume(volume, -1);
}

void aiPedestrian::SetVoiceSoundPtr(AudSound* sound)
{
    Voice = sound;
}

void aiPedestrian::UnAssignSounds()
{
    if (Voice->IsPlaying(0)) Voice->Stop();
    Voice = nullptr;
    SoundIndex = -1;
}
'''
