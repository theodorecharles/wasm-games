"""Portal graph ownership and city routines from the pinned Open1560 build."""
from hashlib import sha256


def _replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Unexpected Open1560 city layout")
    return text.replace(old, new)


def _portal(text):
    # The standalone AI map loader uses both visibility queries when
    # rebuilding source roads. Keep stats and editor widgets debug-only.
    text = _replace(text, "#ifdef ARTS_DEV_BUILD\n    // ?BuildVisibilityList@asPortalWeb",
                    "#if defined(ARTS_STANDALONE) || defined(ARTS_DEV_BUILD)\n    // ?BuildVisibilityList@asPortalWeb")
    text = _replace(text, "    // ?Stats@asPortalWeb", "#endif\n\n#ifdef ARTS_DEV_BUILD\n    // ?Stats@asPortalWeb")
    text = _replace(text, "struct asPortalCell\n{", """struct asPortalCell
{
    ~asPortalCell();
    asPortalCell() = default;
    asPortalCell(const asPortalCell&) = delete;
    asPortalCell& operator=(const asPortalCell&) = delete;""")
    text = _replace(text, "    PortalLink* Edges;", "    PortalLink* Edges {};")
    return _replace(text, "    // ??0asPortalEdge", """    ~asPortalEdge();
    asPortalEdge(const asPortalEdge&) = delete;
    asPortalEdge& operator=(const asPortalEdge&) = delete;

    // ??0asPortalEdge""")


def _heap(text):
    text = _replace(text, "    u8* HeapBase {};", "    friend class mmCullCity;\n    u8* HeapBase {};")
    # Test capacity before pointer arithmetic, including the uninitialized case.
    return _replace(text, """        void* result = HeapHead;
        HeapHead += size;

        if (HeapHead > HeapTop)
            mmHeapError();""", """        if (!HeapHead || size > static_cast<usize>(HeapTop - HeapHead))
            mmHeapError();
        void* result = HeapHead;
        HeapHead += size;""")


def _banger(text):
    text = _replace(text, "    ARTS_EXPORT ~mmBangerManager() override = default;",
                    "    ARTS_EXPORT ~mmBangerManager() override { delete[] Bangers; }")
    return _replace(text, "    friend mmBangerManager* BangerMgr();",
                    "    friend class mmCullCity;\n    friend mmBangerManager* BangerMgr();")


def _web(text):
    # LoadCells creates one mmCellRenderer per AddCell. The non-virtual
    # asPortalRenderable base is borrowed by the graph, not the owner.
    text = _replace(text, "asRenderWeb::~asRenderWeb() = default;", """asRenderWeb::~asRenderWeb()
{
    for (auto* cell = CellList; cell; cell = cell->Next)
    {
        auto* renderer = static_cast<mmCellRenderer*>(cell->CellRenderer);
        if (!renderer) continue;
        cell->CellRenderer = nullptr;
        delete[] renderer->VisitTags;
        delete[] renderer->SlideData;
        delete renderer;
    }
}""")
    text = _replace(text, "    if (asPortalCell* cell = GetCell(cell_id))",
                    "    if (!cells || capacity <= 0) return 0;\n    if (asPortalCell* cell = GetCell(cell_id))")
    text = _replace(text, "        here = std::strchr(here, ',') + 1;", """        here = std::strchr(here, ',');
        if (!here) Quitf("Malformed cell %d", cell_index);
        ++here;""")
    text = _replace(text, '            ArAssert(tag_count < ARTS_SSIZE32(tags), "Too many visit tags");',
                    '''            ArAssert(tag_count < ARTS_SSIZE32(tags), "Too many visit tags");
            if (tag_count < 0 || tag_count >= ARTS_SSIZE32(tags)) Quitf("Invalid cell tag count");''')
    text = _replace(text, "                tags[j] = std::atoi(here);",
                    '                if (!here) Quitf("Missing cell tag");\n                tags[j] = std::atoi(here);')
    text = _replace(text, "    MaxCells = std::atoi(buffer) + 1;", """    const i32 highest_cell = std::atoi(buffer);
    if (highest_cell < 0 || highest_cell > 65535 || num_cells < 0 || num_cells > highest_cell)
        Quitf("Invalid cell range");
    MaxCells = highest_cell + 1;""")
    text = _replace(text,
                    "(ptl.Cell1 == 0) || (ptl.Cell1 > MaxCells) || (ptl.Cell2 == 0) || (ptl.Cell2 > MaxCells)",
                    "(ptl.Cell1 <= 0) || (ptl.Cell1 >= MaxCells) || (ptl.Cell2 <= 0) || (ptl.Cell2 >= MaxCells)")
    for name in ("vec_count", "portal_count", "ptl", "extra_edge"):
        read = f"stream->Read(&{name}, sizeof({name}))"
        text = _replace(text, read + ";", f'if ({read} != sizeof({name})) Quitf("Truncated portal data");')
    return _replace(text, "        if (ptl.EdgeCount == 3)\n            if (stream->Read",
                    """        if (ptl.EdgeCount < 2 || ptl.EdgeCount > 3) Quitf("Invalid edge count!");
        if (ptl.EdgeCount == 3)
            if (stream->Read""")


def _city(text):
    text = _replace(text, "    i32 Texture;", "    Rc<agiTexDef> Texture;")
    return _replace(text, "    ARTS_EXPORT ~mmRunwayLight() override = default;", "    ~mmRunwayLight() override;")


def _particles(text):
    return _replace(text, "    i32 SparkCapacity {};", "    friend class mmCullCity;\n    i32 SparkCapacity {};")


def _sheet(text):
    return _replace(text, "    agiTexProp* props_ {};", "    friend class mmCullCity;\n    friend struct MeshDLP;\n    agiTexProp* props_ {};")


PORTS = {
    "agiworld/texsheet.h": ("5b897cbc3552320e3bc4cb6a7975b7e9727e02117069581998d2bbaf3bc9bc9d", _sheet),
    "mmcity/cullcity.h": ("1c3c051e636eefbacc7946f981f60367ef8d2326c1a405c1b9a3fc462372a40f", _city),
    "mmeffects/ptx.h": ("026dc215342980fe35b97e1aa71377050416eb0392c93293b9c86ef1d1d03035", _particles),
    "mmcity/portal.h": ("4d95279e6241af08b7d5b62c9a4961beb42267aa05ad6f9f3a3206bef7f26e23", _portal),
    "mmcity/heap.h": ("9e07b43ff3522c06ea02a144092e38cdf47ddf27f088a7c99877f0ccbf997974", _heap),
    "mmbangers/banger.h": ("c463b669cff7b4bb43211744da724aef2896e7b95728062462fbed5e9823490c", _banger),
    "mmcity/renderweb.cpp": ("6f225e74600b8e575c18ab32d6285b293479c9e800e116feab315a2cdd461d8e", _web),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 city assembly")
    return _PORTALS + _CITY + _OBJECTS + _WEATHER


_PORTALS = r'''// Generated from the pinned GPL-3.0 Open1560 portal and city routines.
#include "mmcity/portal.h"
#include "data7/quitf.h"
#include <cstddef>

static_assert(sizeof(asPortalCell) == 0x18 && offsetof(asPortalCell, VisitTag) == 0x0C &&
              offsetof(asPortalCell, CellIndex) == 0x0E && offsetof(asPortalCell, PtlPaths) == 0x14);
static_assert(sizeof(PortalLink) == 8 && sizeof(Vector3) == 12 && sizeof(asPortalEdge) == 0x30 &&
              offsetof(asPortalEdge, Edges) == 4 && offsetof(asPortalEdge, Next) == 0x24 &&
              offsetof(asPortalEdge, Groups) == 0x2C);

asPortalEdge::asPortalEdge(asPortalCell* first, asPortalCell* second, i32 count)
    : Flags(Flags_Enabled), NumEdges(u8(count)), VisitTag(0), Edges(nullptr), Cell1(first), Cell2(second),
      Plane {}, Texture(nullptr), Next(nullptr), PlaneDist(0), Groups(nullptr)
{
    if (!first || !second || count <= 0 || count > 255) Quitf("Invalid portal endpoints or vertex count");
    Edges = new Vector3[count] {};
}

asPortalEdge::~asPortalEdge()
{
    delete[] Edges;
}

// The existing web destructor deletes each cell in list order. Each
// endpoint owns its link. The last endpoint also retires the shared edge.
// Renderer, PtlPaths and Groups are borrowed from their respective owners.
asPortalCell::~asPortalCell()
{
    while (Edges)
    {
        auto* link = Edges;
        Edges = link->Next;
        auto* edge = link->Edge;
        if (edge->Cell1 == this) edge->Cell1 = nullptr;
        if (edge->Cell2 == this) edge->Cell2 = nullptr;
        if (!edge->Cell1 && !edge->Cell2) delete edge;
        delete link;
    }
}

namespace {
asPortalCell* addPortalCell(asPortalCell*& head, asPortalRenderable* renderer, u32 index, u16 tag)
{
    auto* cell = new asPortalCell {};
    cell->VisitTag = tag;
    cell->CellRenderer = renderer;
    cell->CellIndex = u16(index);
    cell->Next = head;
    head = cell;
    return cell;
}

asPortalEdge* addPortalEdge(asPortalEdge*& head, asPortalCell* a, asPortalCell* b, i32 count)
{
    auto edge = arnew asPortalEdge(a, b, count);
    auto first = arnew PortalLink {edge.get(), a->Edges};
    // Two writes to the same head would leak the first link on a self-loop.
    if (a != b)
        b->Edges = new PortalLink {edge.get(), b->Edges};
    a->Edges = first.release();
    edge->Next = head;
    head = edge.release();
    return head;
}
}

asPortalCell* asPortalWeb::AddCell(aconst char*, asPortalRenderable* renderer, u32 index)
{
    return addPortalCell(CellList, renderer, index, VisitTag);
}

asPortalEdge* asPortalWeb::AddEdge(aconst char*, asPortalCell* first, asPortalCell* second, i32 count)
{
    return addPortalEdge(Edges, first, second, count);
}
'''


_CITY = r'''
#include "agi/physlib.h"
#include "agi/texdef.h"
#include "agi/rsys.h"
#include "agiworld/meshset.h"
#include "agiworld/quality.h"
#include "agiworld/texsheet.h"
#include "arts7/camera.h"
#include "data7/metadefine.h"
#include "mmcity/cellrend.h"
#include "mmcity/cullcity.h"
#include "mmdyna/bndtmpl.h"
#include "mmdyna/poly.h"
#include "stream/problems.h"
#include <vector>
#include <algorithm>

namespace {
std::vector<mmRunwayLight*> runwayLights;
void releaseSnow(mmCullCity& city);
}

static_assert(sizeof(mmHeap<i32>) == 16 && sizeof(mmInstChain) == 12);
static_assert(sizeof(agiWorldRenderQuality) == 40 && offsetof(agiWorldRenderQuality, TerrainQuality) == 0x18 &&
              offsetof(agiWorldRenderQuality, FarClip) == 0x1C);
static_assert(offsetof(mmPolygon, MtlIndex) == 2 && offsetof(agiPhysParameters, Friction) == 0x20);

f32 FadeScale {}, FadeConstant {}, EnvVel {}, mmRunwayLight::Phase {};
i32 UsePixelFog {}, DisableUpper {};
// PlaneFudge comes from its original nonzero initializer in statics.py.

void mmCullCity::DeclareFields()
{
    GetMetaClass<asNode>()->DeclareFields();
}

MetaClass mmCullCityMetaClass {"mmCullCity", sizeof(mmCullCity), MetaNew<mmCullCity>,
    MetaDelete<mmCullCity>, mmCullCity::DeclareFields, GetMetaClass<asNode>()};

template <>
MetaClass* GetMetaClass<mmCullCity>()
{
    return &mmCullCityMetaClass;
}

MetaClass* mmCullCity::GetClass()
{
    return &mmCullCityMetaClass;
}

mmCullCity* mmCullCity::GetInstance()
{
    return Instance;
}

mmCullCity::mmCullCity()
    : SnowTextureCount(0), CurrentSnowTexture(0), SnowTexturesDst(nullptr), SnowTexturesSrc(nullptr),
      ShowTextureWidthRatios(nullptr), SnowTextureHeightRatios(nullptr), WeatherFriction(1),
      RainFriction(0.75f), SnowFrictionMax(0.75f), SnowFrictionMin(0.5f),
      SnowFrictionBlendSpeed(60), SnowFrictionStartTime(0), ShadowMap(nullptr), SphereMap(nullptr), BirthRule(nullptr)
{
    SetNodeFlag(NODE_FLAG_UPDATE_PAUSED);
    if (Instance) Quitf("Already have a CullCity");
    mmBangerManager::Instance = &BangerManager;
    Instance = this;
    auto& heap = mmInstanceHeap;
    heap.HeapBase = heap.HeapHead = new u8[0xB9000];
    heap.HeapEnd = heap.HeapTop = heap.HeapBase + 0xB9000;
    EnvMatrix.m3 = {0, 0, 0};
    if (agiCurState.GetSoftwareRendering())
    {
        agiRQ.EnvMap = agiRQ.SphMap = 0;
        agiMeshSet::DepthScale = 0.495f;
    }
    else
        agiMeshSet::DepthScale = 0.499f;
    ShadowZBias = 0.005f;
}

mmCullCity::~mmCullCity()
{
    auto& heap = mmInstanceHeap;
    Displayf("%d bytes remaining in instance heap", int(heap.HeapTop - heap.HeapHead));
    // The arena reclaims raw instances in bulk. Runway cards own their
    // own arrays and texture references that require a destructor first.
    while (!runwayLights.empty()) delete runwayLights.back();
    // erase() leaves capacity in this city's heap. Drop the backing
    // array before SAFEHEAP.Restart so the next airport gets fresh slots.
    std::vector<mmRunwayLight*>().swap(runwayLights);
    delete[] heap.HeapBase;
    heap.HeapBase = heap.HeapEnd = heap.HeapHead = heap.HeapTop = nullptr;
    mmInstance::ResetAll();
    releaseSnow(*this);
    if (ShadowMap) ShadowMap->Release();
    if (SphereMap) SphereMap->Release();
    TEXSHEET.Kill();
    Instance = nullptr;
    mmBangerManager::Instance = nullptr;
    HitIdBound.reset();
    CityName.reset();
    while (auto* child = field_34AF0.GetChildNode())
        delete child;
    DumpProblems();
}

void mmCullCity::ToggleSky()
{
    agiRQ.TexturedSky ^= 1;
}

void mmCullCity::RelightEverything()
{
    BuildingChain.RelightEverything();
    for (i32 i = 0; i < RenderWeb.MaxCells; ++i)
    {
        const auto* cell = RenderWeb.GetCell(i);
        if (cell && cell->CellRenderer)
            static_cast<mmCellRenderer*>(cell->CellRenderer)->Relight();
    }
}

i32 mmCullCity::IsPolyWater(mmPolygon* poly)
{
    if (!poly || !poly->MtlIndex || poly->MtlIndex > agiPhysLib.Count()) return 0;
    return agiPhysLib[poly->MtlIndex].Friction == 666.0f;
}

namespace {
void setFadeRange(f32 distance)
{
    const double start = double(distance) * 0.8;
    const double scale = 1.0 / (distance - start);
    FadeScale = f32(-255.0 * scale);
    FadeConstant = f32(255.0 * (start * scale) + 255.0);
}
}

void fix_clip()
{
    const f32 farClip = agiRQ.FarClip;
    CullCity()->Camera->far_clip_ = farClip;
    Displayf("City draw distance %.0f, object limit %.0f", farClip, ObjectMaxDist);
    setFadeRange(farClip > ObjectMaxDist ? ObjectMaxDist : farClip);
}

void mmCullCity::InitObjectDetail()
{
    constexpr f32 multipliers[] = {0.25f, 0.5f, 0.75f, 1.0f}; // sym_63E238
    EnableSubClip = 0;
    if (u32(agiRQ.TerrainQuality) >= 4) Quitf("Invalid terrain quality");
    ParticleMultiplier = multipliers[agiRQ.TerrainQuality];
    fix_clip();
}
'''


_OBJECTS = r'''
#include "agi/texdef.h"
#include "agi/viewport.h"
#include "agisw/swrend.h"
#include "arts7/cullmgr.h"
#include "arts7/sim.h"
#include "data7/memstat.h"
#include "localize/localize.h"
#include "mmcity/anim.h"
#include "mmcity/loader.h"
#include "mmcityinfo/state.h"
#include "pcwindis/setupdata.h"
#include "stream/stream.h"
#include "vector7/randmath.h"
#include <cmath>
#include <cstring>

namespace {
struct BangerRecord
{
    u16 room, flags;
    Vector3 a, b;
};

struct FacadeRecord
{
    u16 room, flags;
    Vector3 a, b, c;
    f32 scale;
};

static_assert(sizeof(BangerRecord) == 28 && sizeof(FacadeRecord) == 44);
static_assert(offsetof(FacadeRecord, scale) == 40);

template<class Input, class Row>
bool readObject(Input& input, Row& row, char (&name)[32])
{
    if (input.Read(&row, sizeof(row)) != sizeof(row)) return false;
    for (char& ch : name)
    {
        const i32 c = input.GetCh();
        if (c < 0) return false;
        ch = char(c);
        if (!ch) return true;
    }
    return false;
}

template<class Row, class Consumer>
void loadObjects(const char* filename, Consumer consume)
{
    Ptr<Stream> input = as_ptr arts_fopen(filename, "r");
    if (!input) return;
    i32 count;
    if (input->Read(&count, sizeof(count)) != sizeof(count) || count < 0)
        Quitf("Invalid city object count in %s", filename);
    if constexpr (std::is_same_v<Row, BangerRecord>) Displayf("***** %d bangers in city", count);
    for (i32 i = 0; i < count; ++i)
    {
        Row row;
        char name[32];
        if (!readObject(*input, row, name)) Quitf("Invalid city object %d in %s", i, filename);
        consume(row, name);
    }
}
}

void mmCullCity::LoadBangers(char* name)
{
    MemStat mem("mmCullCity bangers");
    Loader()->BeginTask(LOC_STRING(MM_IDS_13), 0.2f);
    loadObjects<BangerRecord>(arts_formatf<128>("city/%s.bng", name), [this](BangerRecord& row, char* mesh) {
        AddInstance(row.room, mesh, nullptr, row.flags, &row.a, &row.b, nullptr, 0);
    });
    mem.End();
    Loader()->EndTask(0.34f);
}

void mmCullCity::LoadFacades(char* name)
{
    MemStat mem("mmCullCity facades");
    Loader()->BeginTask(LOC_STRING(MM_IDS_14), 0);
    loadObjects<FacadeRecord>(arts_formatf<128>("city/%s.fcd", name), [this](FacadeRecord& row, char* mesh) {
        AddInstance(row.room, mesh, nullptr, row.flags, &row.a, &row.b, &row.c, row.scale);
    });
    mem.End();
    Loader()->EndTask(0.61f);
}

void mmCullCity::AddInstance(i32 room, char* name, char* part, i32 flags, Vector3* a, Vector3* b, Vector3* c, f32 scale)
{
    if (MMSTATE.Weather == mmWeather::Snow && !std::strcmp(name, "tpsailboat")) return;
    if (!(flags & INST_INIT_FLAG_STATIC))
    {
        if (!BangerDataMgr()->GetBangerData(name, part) || !std::strcmp(name, "bluelight")) return;
        auto* instance = new mmUnhitBangerInstance();
        instance->Init(name, *a, *b, flags, part);
        if (!std::strcmp(name, "tp_trailer")) instance->SetFlags(INST_FLAG_TERRAIN);
        return;
    }
    i32 loaded;
    mmInstance* instance;
    if (flags & INST_INIT_FLAG_SHEAR)
    {
        auto* shear = new mmShearInstance();
        loaded = shear->Init(name, *a, *b, scale, 0, nullptr);
        instance = shear;
    }
    else if (flags & INST_INIT_FLAG_BUILDING)
    {
        if (!c) Quitf("Missing building transform for %s", name);
        auto* building = new mmBuildingInstance();
        loaded = building->Init(name, *a, *b, *c);
        instance = building;
        if (flags & INST_INIT_FLAG_UPPER)
        {
            auto* upper = new mmUpperInstance();
            Vector3 origin {};
            char partName[] = "UPPER";
            upper->Init(name, *a, *b, origin, flags, partName);
            Matrix34 matrix;
            upper->FromMatrix(building->ToMatrix(matrix));
            ObjectsChain.Parent(upper, 200);
        }
    }
    else
    {
        if (!c) Quitf("Missing facade transform for %s", name);
        auto* facade = new mmFacadeInstance();
        loaded = facade->InitFacade(name, *a, *b, scale, flags, *c);
        instance = facade;
    }
    if (loaded)
        BuildingChain.Parent(instance, i16(room));
    else
        RegisterProblem("Missing STATIC instance", name, arts_formatf<64>("Group INST%02d", room));
}

void ARTS_FASTCALL mmUpperInstance::Draw(i32 lod)
{
    if (DisableUpper) return;
    Matrix34 matrix;
    Viewport()->SetWorld(ToMatrix(matrix));
    if (auto* mesh = GetResidentMeshSet(lod, 0))
        mesh->DrawLit(StaticLighter, 1, nullptr);
}

mmRunwayLight::mmRunwayLight(aconst char* name, Vector3& a, Vector3& b) : Start(a), End(b)
{
    const auto distance = Start.Dist(End);
    Scale = distance * 0.5f;
    const f32 count = f32(std::floor(double(distance) * (1.0f / 15)) + 1.0);
    const double step = 1.0 / count;
    Step = {f32((double(End.x) - Start.x) * step), (End.y - Start.y) * f32(step), (End.z - Start.z) * f32(step)};
    Center = (Start + End) * 0.5f;
    NumLights = i32(count);
    Texture = GetPackedTexture(name, 0);
    // sym_63E1B8 is the lower half of the runway glow texture.
    static agiMeshCardVertex card[] = {{-1, 0, 0, 0.5f}, {1, 0, 1, 0.5f}, {1, 1, 1, 1}, {-1, 1, 0, 1}};
    MeshCard.Init(4, card, 1, 1, 1);
    SetFlags(INST_FLAG_2000 | INST_FLAG_SHADOW);
    InitMeshes("bluelight"_xconst, 0, nullptr, nullptr);
    auto* mesh = GetMeshSet(3, 0);
    if (!mesh || !mesh->Radius) Quitf("Missing bluelight mesh or radius");
    Scale /= mesh->Radius;
    runwayLights.push_back(this);
}

mmRunwayLight::~mmRunwayLight()
{
    auto it = std::find(runwayLights.begin(), runwayLights.end(), this);
    if (it != runwayLights.end()) runwayLights.erase(it);
}

Vector3& ARTS_FASTCALL mmRunwayLight::GetPos()
{
    return Center;
}

f32 ARTS_FASTCALL mmRunwayLight::GetScale()
{
    return Scale;
}

Matrix34& ARTS_FASTCALL mmRunwayLight::ToMatrix(Matrix34& matrix)
{
    matrix.Identity();
    matrix.m3 = Start;
    return matrix;
}

void ARTS_FASTCALL mmRunwayLight::Draw(i32)
{
    if (!(asRenderWeb::PassMask & RENDER_PASS_TERRAIN)) return;
    const i32 phase = i32(Phase * 4) & 3;
    Vector3 point = Start;
    agiMeshSet::InitCards(MeshCard);
    for (i32 i = 0; i < NumLights; ++i)
    {
        const bool lit = (i & 3) == phase;
        agiCurState.SetTexture(lit ? Texture.get() : nullptr);
        agiMeshSet::DrawCard(point, lit ? 1.0f : 0.1f, 0, lit ? 0xFFFFFFFF : 0xFF000000, 0);
        point += Step;
    }
}

void mmCullCity::Update()
{
    if (!Sim()->IsFullUpdate())
    {
        Errorf("Hey!  Some hoser is oversampling.");
        return;
    }
    if (RenderWeb.Debug || debugTriMatch) agiRQ.TexturedSky = 0;
    if (!GetRendererInfo().SmoothAlpha) agiRQ.EnvMap = 0;
    CullMgr()->DeclareCullable(this);
    if (!Sim()->IsPaused())
    {
        const f32 delta = Sim()->GetUpdateDelta();
        const double scroll = double(delta) * EnvVel;
        EnvMatrix.m3.x = f32(EnvMatrix.m3.x + scroll);
        EnvMatrix.m3.y = f32(EnvMatrix.m3.y + 2.0 * scroll);
        mmRunwayLight::Phase += delta;
        if (MMSTATE.Weather == mmWeather::Snow)
        {
            Particles.Wind = {f32(2.0 * std::sin(double(Sim()->GetElapsed()))), 0, 0};
            UpdateSnowTextures();
        }
        if (Particles.TestNodeFlag(NODE_FLAG_ACTIVE))
            BirthRule->Position = Vector3(0, 2, -10) ^ *Camera->GetCameraMatrix();
        mmAnimInstState::PreUpdate(delta);
        asNode::Update();
    }
    else
    {
        if (MMSTATE.Weather >= mmWeather::Rain) Particles.ClearNodeFlag(NODE_FLAG_ACTIVE);
        asNode::Update();
        if (MMSTATE.Weather >= mmWeather::Rain) Particles.SetNodeFlag(NODE_FLAG_ACTIVE);
    }
    if (Particles.TestNodeFlag(NODE_FLAG_ACTIVE) &&
        !(GetRoomFlags(GetHitId(Camera->GetCameraMatrix()->m3)) & ROOM_FLAG_1) &&
        u32(RenderWeb.PtxCount) < ARTS_SIZE(RenderWeb.Particles))
        RenderWeb.Particles[RenderWeb.PtxCount++] = &Particles;
    // sym_6A8DD4 is zero-initialized and has no writers in this build.
    agiCurState.SetLodBias(0);
}
'''


_WEATHER = r'''
#include "agi/cmodel.h"
#include "agi/texlib.h"
#include "agiworld/meshlight.h"
#include "data7/mmx.h"

b32 EnableSlide = 1;
u32 SphMapColor = 0xFFFFFFFF;

namespace {
void releaseSnow(mmCullCity& city)
{
    for (i32 i = 0; i < city.SnowTextureCount; ++i)
    {
        if (city.SnowTexturesDst[i]) city.SnowTexturesDst[i]->Release();
        if (city.SnowTexturesSrc[i]) city.SnowTexturesSrc[i]->Release();
    }
    delete[] city.SnowTexturesDst;
    delete[] city.SnowTexturesSrc;
    delete[] city.ShowTextureWidthRatios;
    delete[] city.SnowTextureHeightRatios;
    city.SnowTexturesDst = city.SnowTexturesSrc = nullptr;
    city.ShowTextureWidthRatios = city.SnowTextureHeightRatios = nullptr;
    city.SnowTextureCount = city.CurrentSnowTexture = 0;
}

f32 snowFriction(double elapsed)
{
    if (elapsed >= 60) return 0.5f;
    return f32(0.75 - (1.0 - (60.0 - elapsed) * (1.0f / 60)) * 0.25);
}

void snowPixel(const agiTexLock& src, const agiTexLock& dst, u32 x, u32 y, i32 repeatX, i32 repeatY, u32 size)
{
    if (!src.Surface || !dst.Surface || x >= src.Width || y >= src.Height || x >= dst.Width || y >= dst.Height)
        return;
    if (size != 1 && size != 2) return;
    if (i64(src.Pitch) < i64(src.Width) * size || i64(dst.Pitch) < i64(dst.Width) * size ||
        u64(src.Pitch) * src.Height > SIZE_MAX || u64(dst.Pitch) * dst.Height > SIZE_MAX) return;
    const auto* pixel = static_cast<const u8*>(src.Surface) + src.Pitch * y + x * size;
    for (i32 row = 0; row < repeatY; ++row)
    {
        const u64 dy = y + u64(row) * src.Height;
        if (dy >= dst.Height) break;
        auto* out = static_cast<u8*>(dst.Surface) + dst.Pitch * usize(dy);
        for (i32 col = 0; col < repeatX; ++col)
        {
            const u64 dx = x + u64(col) * src.Width;
            if (dx >= dst.Width) break;
            std::memmove(out + usize(dx) * size, pixel, size);
        }
    }
}
}

void mmCullCity::InitSnowTextures()
{
    releaseSnow(*this);
    const i32 limit = TEXSHEET.GetPropCount();
    for (i32 pass = 0; pass < 2; ++pass)
    {
        if (pass)
        {
            SnowTexturesDst = new agiTexDef*[SnowTextureCount] {};
            SnowTexturesSrc = new agiTexDef*[SnowTextureCount] {};
            ShowTextureWidthRatios = new i8[SnowTextureCount] {};
            SnowTextureHeightRatios = new i8[SnowTextureCount] {};
        }
        const i32 capacity = SnowTextureCount;
        SnowTextureCount = 0;
        for (i32 i = 0; i < limit; ++i)
        {
            auto& prop = TEXSHEET.props_[i];
            if (!(prop.Flags & agiTexProp::Snowable)) continue;
            auto destination = GetPackedTexture(prop.Name, 0);
            if (!destination) continue;
            if (pass)
            {
                const i32 index = SnowTextureCount;
                if (index >= capacity) Quitf("Snow texture count changed during load");
                auto* dst = SnowTexturesDst[index] = destination.release();
                auto* src = SnowTexturesSrc[index] = GetPackedTexture("SNOW"_xconst, 0).release();
                if (src && src->Surface && dst->Surface && src->GetWidth() > 0 && src->GetHeight() > 0)
                {
                    ShowTextureWidthRatios[index] = i8(std::max(1, dst->GetWidth() / src->GetWidth()));
                    SnowTextureHeightRatios[index] = i8(std::max(1, dst->GetHeight() / src->GetHeight()));
                }
            }
            ++SnowTextureCount;
        }
    }
    Displayf("%d snow textures detected.", SnowTextureCount);
    if (MMSTATE.TimeOfDay == mmTimeOfDay::Night)
        for (i32 i = 0; i < 10000; ++i) UpdateSnowTextures();
}

void mmCullCity::UpdateSnowTextures()
{
    if (!SnowTextureCount) return;
    const f32 elapsed = Sim()->GetElapsed();
    debugTriGate = i32(2 * elapsed);
    SnowFrictionMax = 0.75f;
    SnowFrictionMin = 0.5f;
    SnowFrictionBlendSpeed = 60;
    WeatherFriction = snowFriction(double(elapsed) - SnowFrictionStartTime);
    const auto i = CurrentSnowTexture;
    auto* src = SnowTexturesSrc[i];
    auto* dst = SnowTexturesDst[i];
    agiTexLock a {}, b {};
    if (src && dst && src->Lock(a))
    {
        if (dst->Lock(b))
        {
            const u32 x = u32(irand()) & (a.Width - 1);
            const u32 y = u32(irand()) & (a.Height - 1);
            if (a.ColorModel && b.ColorModel && a.ColorModel->PixelSize == b.ColorModel->PixelSize)
                snowPixel(a, b, x, y, ShowTextureWidthRatios[i], SnowTextureHeightRatios[i], a.ColorModel->PixelSize);
            dst->Unlock(b);
        }
        src->Unlock(a);
    }
    if (++CurrentSnowTexture == SnowTextureCount) CurrentSnowTexture = 0;
}

namespace {
struct LightAngles
{
    f32 heading, elevation;
};

LightAngles sun {0, 0.7853982f}, fill1 {1.5707964f, 0.7853982f}, fill2 {1.5707964f, 0.7853982f};

Vector3 lightDirection(LightAngles angles)
{
    const double c = std::cos(double(angles.elevation));
    return {f32(std::cos(double(angles.heading)) * c), f32(std::sin(double(angles.elevation))),
            f32(std::sin(double(angles.heading)) * c)};
}

struct LightingRow
{
    LightAngles lights[3];
    Vector3 colors[3], ambient;
    f32 fog;
    u32 sky, shadow;
};

bool lightingRow(char* line, i32 time, i32 weather, LightingRow& row)
{
    char* context = nullptr;
    constexpr const char* delims = ",\r\n";
    char* field = arts_strtok(line, delims, &context);
    if (!field || std::atoi(field) != time) return false;
    field = arts_strtok(nullptr, delims, &context);
    if (!field || std::atoi(field) != weather) return false;
    auto next = [&]() {
        char* token = arts_strtok(nullptr, delims, &context);
        if (!token) Quitf("Incomplete lighting.csv entry");
        return token;
    };
    auto number = [&]() { return f32(std::atof(next())); };
    auto vector = [&]() { return Vector3 {number(), number(), number()}; };
    auto rgb = [&]() {
        const u32 r = u32(std::atoi(next()));
        const u32 g = u32(std::atoi(next()));
        const u32 b = u32(std::atoi(next()));
        return (r << 16) | (g << 8) | b;
    };
    for (i32 i = 0; i < 3; ++i)
    {
        row.lights[i] = {number(), number()};
        row.colors[i] = vector();
    }
    row.ambient = vector();
    row.fog = f32(std::atoi(next()));
    row.sky = rgb();
    const u32 alpha = u32(std::atoi(next()));
    row.shadow = (alpha << 24) | rgb();
    return true;
}

Rc<agiTexDef> environmentTexture(const char* name, u8 flags)
{
    agiTexParameters params;
    arts_strcpy(params.Name, name);
    arts_strupr(params.Name);
    params.Flags = flags;
    agiTexLib.Add(params);
    return GetPackedTexture(xconst(name), 0);
}
}

void fix_sun() { agiMeshLighterSun = lightDirection(sun); }
void fix_fill1() { agiMeshLighterFill1 = lightDirection(fill1); }
void fix_fill2() { agiMeshLighterFill2 = lightDirection(fill2); }

void mmCullCity::InitTimeOfDayAndWeather()
{
    const i32 time = i32(MMSTATE.TimeOfDay);
    const i32 weather = i32(MMSTATE.Weather);
    if (u32(time) >= 4 || u32(weather) >= 4) Quitf("Invalid city time or weather");
    const auto& setup = mmEnvSetup[time][weather];
    const u8 flags = agiCurState.GetMaxTextures() > 1 ? 0x86 : 6;
    auto shadow = environmentTexture(setup.ShadowMap, flags);
    if (!shadow) Quitf("Shadow map '%s' is missing.", setup.ShadowMap);
    if (ShadowMap) ShadowMap->Release();
    ShadowMap = shadow.release();
    ShadowMap->Tex.Props |= agiTexProp::Lightmap;
    auto sphere = environmentTexture(setup.SphereMap, flags);
    if (!sphere) Quitf("Sphere map '%s' is missing.", setup.SphereMap);
    if (SphereMap) SphereMap->Release();
    SphereMap = sphere.release();
    SphereMap->Tex.Props |= agiTexProp::AlphaGlow;
    auto backdrop = environmentTexture(setup.Sky, 6);
    if (!backdrop) Quitf("Backdrop texture '%s' is missing.", setup.Sky);
    // SetTexture also performs temporary swaps during lightning. Only the
    // permanent city setup transfers the owning mesh slot here.
    if (Sky.Mesh)
    {
        if (!Sky.Mesh->Textures || !Sky.Mesh->VariationCount || !Sky.Mesh->TextureCount || !Sky.Mesh->Textures[0])
            Quitf("Invalid city sky texture slot");
        // Mesh texture indices start at 1. meshload keeps the owned
        // reference after the last slot so lightning can borrow slot 1.
        auto& owner = Sky.Mesh->Textures[0][Sky.Mesh->TextureCount + 1];
        auto* previous = owner;
        owner = backdrop.release();
        Sky.SetTexture(owner);
        if (previous) previous->Release();
    }
    EnvVel = setup.EnvVel;
    const auto height = setup.SkyHeight;
    const auto tenth = f32(height * 0.1);
    EnvMatrix.m0 = {height, 0, 0};
    EnvMatrix.m1 = {tenth, tenth, 0};
    EnvMatrix.m2 = {0, height, 0};
    Sky.RotationSpeed = EnvVel * 0.5f;
    sun.heading = 0;
    fill1 = {-2.5f, 0.45f};
    fill2 = {2.5f, 0.5f};
    agiMeshLighterMin = 0.5f;
    SkyColor = setup.SkyColor;
    FogEnd = setup.FogEnd;
    UseFogEnd2 = 0;
    FogEnd2 = 0.25f;
    mmInstance::ShowLights = 0;
    mmSky::Color = 0xFFFFFFFF;
    SphMapColor = GetRendererInfo().AdditiveBlending ? 0xFFFFFFFF : 0;
    DisableFogOnAlphaGlow = 0;
    UsePixelFog = (GetRendererInfo().SpecialFlags >> 4) & 1;
    switch (MMSTATE.TimeOfDay)
    {
    case mmTimeOfDay::Morning: sun.elevation = 0.7f; mmSky::Color = 0xFFC0C0C0; break;
    case mmTimeOfDay::Noon: sun.elevation = 1.39626348f; agiMeshLighterMin = 0.75f; break;
    case mmTimeOfDay::Sunset: sun.elevation = 2.61799383f; break;
    case mmTimeOfDay::Night: mmInstance::DynamicLighter = agiConeLighter; break;
    }
    if (MMSTATE.TimeOfDay == mmTimeOfDay::Sunset || MMSTATE.TimeOfDay == mmTimeOfDay::Night)
        mmInstance::ShowLights = DisableFogOnAlphaGlow = 1;
    Particles.DeactivateNode();
    EnableSlide = 1;
    switch (MMSTATE.Weather)
    {
    case mmWeather::Sun: WeatherFriction = 1; break;
    case mmWeather::Fog: WeatherFriction = 1; DisableFogOnAlphaGlow = 0; break;
    case mmWeather::Rain:
        WeatherFriction = RainFriction;
        BirthRule = &RainBirthRule;
        BirthRule->SpewTimeLimit = 0;
        Particles.ActivateNode();
        break;
    case mmWeather::Snow:
        EnableSlide = 0;
        WeatherFriction = SnowFrictionMax;
        SnowFrictionStartTime = Sim()->GetElapsed();
        BirthRule = &SnowBirthRule;
        BirthRule->SpewTimeLimit = 0;
        Particles.ActivateNode();
        break;
    }
    if (Ptr<Stream> file = as_ptr arts_fopen("tune/lighting.csv", "r"))
    {
        char line[256];
        file->Gets(line, sizeof(line));
        LightingRow row {};
        while (file->Gets(line, sizeof(line)))
        {
            if (!lightingRow(line, time, weather, row)) continue;
            Displayf("Pulling lighting info from file...");
            sun = row.lights[0];
            fill1 = row.lights[1];
            fill2 = row.lights[2];
            agiMeshLighterSunColor = row.colors[0];
            agiMeshLighterFill1Color = row.colors[1];
            agiMeshLighterFill2Color = row.colors[2];
            agiMeshLighterAmbient = row.ambient;
            FogEnd = row.fog;
            SkyColor = row.sky;
            ShadowColor = row.shadow;
            break;
        }
    }
    auto channel = [this](unsigned shift) { return f32(double((SkyColor >> shift) & 255) / 255); };
    Camera->bg_color_ = {channel(16), channel(8), channel(0)};
    RenderWeb.Viewport->SetBackground(Camera->bg_color_);
    char particles[] = "particles";
    char rain[] = "fxparticle02";
    Particles.SetTexture(MMSTATE.Weather == mmWeather::Snow ? particles : rain);
    Particles.SetBirthRule(BirthRule);
    agiMeshLighterConeRange2 = FogEnd * FogEnd;
    fix_sun();
    fix_fill1();
    fix_fill2();
    fix_lighting();
    fix_clip();
    RelightEverything();
    agiMeshLighterUpdateColors();
    UseMMX = HaveMMX;
}
'''
