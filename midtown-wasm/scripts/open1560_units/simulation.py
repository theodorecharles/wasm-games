"""Open1560 session lifetime and per-frame statistics."""

import re


if __package__:
    from .provider_platform import network
else:
    from provider_platform import network


PORTS = {
    "mmnetwork/network.cpp": ("ed6f378756a4bf77cf5431620e21b9f7e186724a9d4d25c4fc4f7c53916bc48c", network),
}
SOURCES = ("mmnetwork/network.cpp",)


def generate(assembly):
    expected = (
        "??0asNetwork@@QAE@XZ PROC PUBLIC", "??1asNetwork@@QAE@XZ PROC PUBLIC\n    jmp ?Logout@asNetwork@@QAEXXZ",
        "?NETMGR@@3VasNetwork@@A db 100 dup (?)", "mov dword ptr [ebx+4Ch], 20h",
        "?Benchmark@asSimulation@@QAEXXZ PROC PUBLIC", "flt_620A58 dd 040000000r",
        "flt_620EAC dd 03F800000r", "flt_620EB0 dd 0BF000000r", "flt_620EB4 dd 0447A0000r",
    )
    if not all(marker in assembly for marker in expected):
        raise ValueError("Unsupported Open1560 statistics or network source")
    symbol = "?Average@asBenchStats@@QAEXPAV1@MH@Z"
    average = assembly[assembly.index(symbol + " PROC PUBLIC"):assembly.index(symbol + " ENDP")]
    operands = re.findall(r"(fi?ld) dword ptr \[edi\+([0-9A-F]+h?)\]", average)
    if [int(offset.rstrip("h"), 16) for _, offset in operands] != list(range(4, 52, 4)):
        raise ValueError("Unexpected asBenchStats counters")
    fields = ("field_4", "field_8", "field_C", "field_10", "field_14", "field_18",
              "UpdateTime", "DeviceTime", "field_24", "WidgetsTime", "field_2C", "field_30")
    lines = []
    for index, (field, (opcode, _)) in enumerate(zip(fields, operands), 1):
        if opcode != ("fild" if index <= 6 else "fld"):
            raise ValueError(f"Changed average operand for {field}")
        lines.append(f"    static_assert(offsetof(asBenchStats, {field}) == {index*4});")
        value = f"current->{field} * scale"
        conversion = f"static_cast<i32>({value} + 0.5)" if opcode == "fild" else f"static_cast<float>({value} * 1000.0)"
        lines.append(f"    {field} = {conversion};")
    return r'''// Translated from the pinned GPL-3.0 Open1560 source.
#include "arts7/sim.h"
#include "mmnetwork/network.h"

static_assert(sizeof(asBenchStats) == 80 && sizeof(Callback) == 20 && sizeof(asNetwork) == 100);
asNetwork NETMGR;
asNetwork::asNetwork()
    : sys_message_cb_(nullptr), app_message_cb_(nullptr), dplay_(nullptr), dp_lobby_(nullptr),
      player_id_(0), dp_connection_(nullptr), app_guid_(nullptr), recv_buffer_(nullptr),
      recv_buffer_size_(0), max_players_(32), in_session_(0), in_lobby_(0),
      secure_(0), caps_(0), is_host_(false)
{
    static_assert(offsetof(asNetwork, dplay_) == 0x2c);
    static_assert(offsetof(asNetwork, is_host_) == 0x60);
}
asNetwork::~asNetwork()
{
    Logout();
}

void asSimulation::Benchmark()
{
    if (bench_elapsed_ < 2.0f)
    {
        prev_stats_.Average(&curr_stats_, bench_elapsed_, bench_frames_);
        if (print_bench_stats_) prev_stats_.Print();
    }
    bench_frames_ = 0;
    bench_elapsed_ = 0.0f;
    curr_stats_.Reset();
}

void asBenchStats::Average(asBenchStats* current, f32 elapsed, i32 frames)
{
    if (!frames) frames = 1;
    const double scale = 1.0 / frames;
    field_0 = static_cast<i32>((1.0 / elapsed) * frames + 0.5);
''' + "\n".join(lines) + "\n}\n"
