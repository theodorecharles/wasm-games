// Host bindings for the supplied OpenMM2 update traversal and SDL event queue.
// The generated include files keep their upstream GPL-3.0-or-later notices.
#include "input/eventq.h"
#include "input/input.h"
#include "input/joystick.h"
#include "input/mouse.h"
#include "node/camera.h"
#include "node/cullmgr.h"
#include "node/linear.h"
#include "node/root.h"
#include <SDL_events.h>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <emscripten.h>

#include "input.inc"

namespace {
enum Stage { Clock, Poll, Manage, Events, Audio, Update, BeginFrame, Clear,
    Background, BeginScene, CameraBegin, Draw, EndScene, Foreground, EndFrame };
EM_JS(void, dispatch, (int stage), { Module['mm2Stage'](stage); });
}

void ioJoystick::PollAll() { dispatch(Poll); }

#include "camera.inc"
#include "cullmgr.inc"

namespace {
class HostLayer final : public asCullable
{
    Stage phase;
public:
    explicit HostLayer(Stage phase) : phase(phase) {}
    void Cull() override { dispatch(phase); }
};

class HostNode final : public asNode
{
public:
    void Update() override { dispatch(Stage::Update); }
};

bool active = false;
HostNode node;
asCamera camera {};
asCullManager renderer(1, 1);
HostLayer background(Background), scene(Draw), foreground(Foreground);
float buffer[12];

bool roomForInput(bool motion)
{
    const int tail = ioEventQueue::m_Tail;
    return ((tail + 1) % 32 != ioEventQueue::m_Head) ||
        (motion && ioEventQueue::Q[tail].Type == ioEvent::MouseMove);
}
}

extern "C" {
void mm2_clear_input()
{
    ioEventQueue::m_Head = ioEventQueue::m_Tail = 0;
    ioMouse::m_X = ioMouse::m_Y = 0;
    ioMouse::m_WindowButtons = 0;
}

int mm2_begin(int poll)
{
    mm2_clear_input();
    ioInput::bUseJoystick = !!poll;
    ROOT.Reset();
    renderer.Reset();
    ROOT.Matrix.Identity();
    if (!node.Parent && !ROOT.AddChild(&node)) return 0;
    active = true;
    return 1;
}

int mm2_step(int draw, int quit)
{
    if (draw && active) {
        renderer.DeclareCamera(&camera);
        renderer.DeclareCullable2D(&background);
        renderer.DeclareCullable(&scene);
        renderer.DeclareCullable2DFG(&foreground);
    }
    // Generated from testgame.cpp::GameLoop with a single iteration.
#include "frame.inc"
    return active ? 1 : 0;
}

int mm2_key(const char* code, int down)
{
    if (!active || !code) return 0;
    SDL_KeyboardEvent key {};
    key.keysym.sym = browserKey(code);
    if (!key.keysym.sym) return 0;
    if (!roomForInput(false)) return -1;
    key.state = down ? SDL_PRESSED : SDL_RELEASED;
    HandleKeyboardEvent(key);
    return 1;
}

int mm2_pointer(int x, int y, int button, int down)
{
    if (!active || button < 0 || button > 3) return 0;
    if (!roomForInput(!button)) return -1;
    if (!button) {
        SDL_MouseMotionEvent motion {};
        motion.x = x;
        motion.y = y;
        HandleMouseMotionEvent(motion);
    } else {
        SDL_MouseButtonEvent event {};
        event.x = x;
        event.y = y;
        event.button = static_cast<Uint8>(button);
        event.state = down ? SDL_PRESSED : SDL_RELEASED;
        HandleMouseButtonEvent(event);
    }
    return 1;
}

const ioEvent* mm2_pop()
{
    static ioEvent event;
    static_assert(sizeof(ioEvent) == 4 * sizeof(int));
    return ioEventQueue::Pop(event) ? &event : nullptr;
}

float* mm2_buffer() { return buffer; }

int mm2_pose()
{
    static_assert(sizeof(ROOT.Matrix) == sizeof(buffer));
    if (!active) return 0;
    for (const float value : buffer) if (!std::isfinite(value)) return 0;
    std::memcpy(&ROOT.Matrix, buffer, sizeof(ROOT.Matrix));
    return 1;
}

int mm2_world_point(float x, float y, float z)
{
    if (!active || !asLinearCS::CurrentMatrix || !std::isfinite(x) ||
        !std::isfinite(y) || !std::isfinite(z)) return 0;
    Matrix34 local, world;
    local.Identity();
    local.m30 = x;
    local.m31 = y;
    local.m32 = z;
    world.Dot(local, *asLinearCS::CurrentMatrix);
    if (!std::isfinite(world.m30) || !std::isfinite(world.m31) || !std::isfinite(world.m32)) return 0;
    buffer[0] = world.m30;
    buffer[1] = world.m31;
    buffer[2] = world.m32;
    return 1;
}
}
