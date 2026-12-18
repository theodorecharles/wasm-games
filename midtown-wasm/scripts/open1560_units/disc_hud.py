"""Open1560 CD player display and race track selection. Media operations stay in AudManager."""
from hashlib import sha256


def _display(source: str) -> str:
    node = '#include "arts7/node.h"'
    storage = '    u8 gap20[0x12C];'
    if source.count(node) != 1 or source.count(storage) != 1:
        raise ValueError("Unexpected Open1560 mmCDPlayer layout")
    source = source.replace(node, node + '\n#include "mmeffects/mmnumber.h"\n#include "mmeffects/mmtext.h"')
    return source.replace(storage, """    u8 gap20[4];
    i32 track_;
    u8 gap28[4];
    i32 playing_;
    u8 gap30[4];
    agiBitmap* down_play_;
    agiBitmap* down_stop_;
    agiBitmap* background_;
    agiBitmap* previous_;
    agiBitmap* next_;
    mmTextNode label_;
    mmNumber number_;
    i32 play_x_, play_y_, stop_x_, stop_y_;
    i32 previous_x_, previous_y_, next_x_, next_y_;
    i32 left_, top_;
    f32 next_time_, previous_time_;""")


PORTS = {
    "mmgame/cd.h": ("af1b167711789d73a3389e6ee7d67c48ab9d5648d84ca9d1fc77fb5bfcc6efdc", _display),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 disc HUD assembly")
    return _SOURCE


_SOURCE = r"""
#include <ctime>
#include "agi/bitmap.h"
#include "agi/pipeline.h"
#include "arts7/cullmgr.h"
#include "arts7/sim.h"
#include "mmaudio/manager.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/state.h"
#include "mmgame/game.h"
#include "mmgame/gameman.h"
#include "mmgame/hud.h"

// game.asm 3288 and 36036-36443, 36640-36711. The controls use
// AudManager's original calls and leave ownership of playback there.
mmCDPlayer::mmCDPlayer()
{
    AddChild(&label_);
    AddChild(&number_);
    playing_ = 0;
    previous_time_ = next_time_ = 0.0f;
    track_ = 1;
}

mmCDPlayer::~mmCDPlayer() = default;

void mmCDPlayer::Init(mmHUD* hud)
{
    down_play_ = Pipe()->GetBitmap("cd_play_dn", 0, 0, 0).release();
    background_ = Pipe()->GetBitmap("cd_bg", 0, 0, 0).release();
    down_stop_ = Pipe()->GetBitmap("cd_stop_dn", 0, 0, 0).release();
    previous_ = Pipe()->GetBitmap("cd_prev", 0, 0, 0).release();
    next_ = Pipe()->GetBitmap("cd_next", 0, 0, 0).release();
    play_y_ = stop_y_ = previous_y_ = next_y_ = 72;
    play_x_ = 18;
    stop_x_ = 48;
    previous_x_ = 98;
    next_x_ = 128;
    number_.Init(&hud->NumberFont, 0.8f, 0.21f);
    char empty[] = "";
    number_.SetString(empty);
    track_ = 1;
    DeactivateNode();
}

void mmCDPlayer::Reset()
{
    track_ = 1;
}

void mmCDPlayer::Update()
{
    if (AudMgr()->CDIsPlaying())
        track_ = AudMgr()->GetCDTrackNum();
    if (track_ < 1)
        track_ = 1;
    number_.Printf("%d", track_);
    CullMgr()->DeclareBitmap(this, background_);
    asNode::Update();
}

void mmCDPlayer::Cull()
{
    left_ = Pipe()->GetWidth() - background_->GetWidth() - 4;
    top_ = static_cast<i32>(Pipe()->GetHeight() * (CullCity()->RenderWeb.EnableMirror ? 0.17 : 0.01));
    number_.x_ = static_cast<f32>(left_ + 60);
    number_.y_ = static_cast<f32>(top_ + 28);
    auto draw = [this](agiBitmap* bitmap, i32 x, i32 y) {
        Pipe()->CopyBitmap(left_ + x, top_ + y, bitmap, 0, 0, bitmap->GetWidth(), bitmap->GetHeight());
    };
    draw(background_, 0, 0);
    if (playing_)
        draw(down_play_, play_x_, play_y_);
    else
        draw(down_stop_, stop_x_, stop_y_);
    if (previous_time_ > 0.0f)
    {
        draw(previous_, previous_x_, previous_y_);
        previous_time_ -= Sim()->GetUpdateDelta();
    }
    if (next_time_ > 0.0f)
    {
        draw(next_, next_x_, next_y_);
        next_time_ -= Sim()->GetUpdateDelta();
    }
}

void mmCDPlayer::PlayStop()
{
    if (MMSTATE.HasMidtownCD)
        return;
    if (playing_)
    {
        AudMgr()->StopCD();
        playing_ = 0;
        return;
    }
    if (!AudMgr()->PlayCDTrack(track_, 1))
        track_ = 1;
    playing_ = 1;
}

void mmCDPlayer::NextTrack()
{
    if (MMSTATE.HasMidtownCD)
        return;
    const i16 count = AudMgr()->GetNumCDTracks();
    if (count == -1)
    {
        track_ = 1;
        return;
    }
    if (track_ < count)
        ++track_;
    if (playing_ && !AudMgr()->PlayCDTrack(track_, 1))
        track_ = 1;
    next_time_ = 0.25f;
    previous_time_ = 0.0f;
}

void mmCDPlayer::PrevTrack()
{
    // The original Previous control always asks the manager for the count.
    if (AudMgr()->GetNumCDTracks() == -1)
    {
        track_ = 1;
        return;
    }
    if (track_ > 1)
        --track_;
    if (playing_ && !AudMgr()->PlayCDTrack(track_, 1))
        track_ = 1;
    previous_time_ = 0.25f;
    next_time_ = 0.0f;
}

void mmCDPlayer::Toggle()
{
    if (MMSTATE.HasMidtownCD)
        return;
    if (!AudMgr()->CDIsEnabled() && !AudMgr()->EnableCD())
        return;
    ScreenClearCount = 3;
    if (IsNodeActive())
        DeactivateNode();
    else
        ActivateNode();
}

// game.asm 15218-15641. A single latch is shared across game instances.
// The snow/night branch returns before the ordinary game-mode latch reset.
i32 mmGame::GetCDTrack(i16 state)
{
    static i16 played = 0;
    if (GameState == state)
    {
        if (played)
            return -1;
        played = 1;
        return 11;
    }

    // Each selector block re-seeds, then stores its product to an f32
    // before comparing the upper limits. Preserve the inclusive endpoints.
    auto roll = [this](f32 scale) {
        RNG.Seed(static_cast<i32>(std::time(nullptr)));
        const volatile f32 value = RNG.Number() * scale;
        return value;
    };
    if (MMSTATE.TimeOfDay == mmTimeOfDay::Night || MMSTATE.Weather == mmWeather::Snow)
    {
        const f32 value = roll(0.02f);
        if (value >= 0.0f && value <= 0.005f) return 6;
        if (value > 0.005f && value <= 0.01f) return 12;
        if (value > 0.01f && value <= 0.015f) return 13;
        if (value > 0.015f) return 16;
    }

    played = 0;
    switch (MMSTATE.GameMode)
    {
        case mmGameMode::Cruise:
        {
            const f32 value = roll(0.015f);
            if (value >= 0.0f && value <= 0.005f) return 8;
            if (value > 0.005f && value <= 0.01f) return 9;
            if (value > 0.01f) return 15;
            [[fallthrough]];
        }
        case mmGameMode::Checkpoint:
        {
            const f32 value = roll(0.025f);
            if (value >= 0.0f && value <= 0.005f) return 4;
            if (value > 0.005f && value <= 0.01f) return 5;
            if (value > 0.01f && value <= 0.015f) return 7;
            if (value > 0.015f && value <= 0.02f) return 14;
            if (value > 0.02f) return 15;
            [[fallthrough]];
        }
        case mmGameMode::Blitz:
        {
            const f32 value = roll(0.025f);
            if (value >= 0.0f && value <= 0.005f) return 4;
            if (value > 0.005f && value <= 0.01f) return 5;
            if (value > 0.01f && value <= 0.015f) return 7;
            if (value > 0.02f) return 14;
            // The original Blitz gap falls through to a new Circuit roll.
            [[fallthrough]];
        }
        case mmGameMode::Circuit:
        {
            const f32 value = roll(0.02f);
            if (value >= 0.0f && value <= 0.005f) return 4;
            if (value > 0.005f && value <= 0.01f) return 5;
            if (value > 0.01f && value <= 0.015f) return 7;
            if (value > 0.015f) return 14;
            [[fallthrough]];
        }
        case mmGameMode::CnR: return 10;
        default: return 3;
    }
}
"""
