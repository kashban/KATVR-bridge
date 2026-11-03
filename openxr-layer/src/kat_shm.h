// Shared memory between bridge.py (writer) and the OpenXR layer (reader).
// The layout must match katbridge/xrlayer.py (LAYOUT).
#pragma once
#include <cstddef>
#include <cstdint>

#define KAT_SHM_NAME L"Local\\KatBridgeXR"

constexpr uint32_t kKatShmMagic = 0x5854414B;  // 'KATX'
constexpr uint32_t kKatShmVersion = 5;
constexpr uint32_t kKatFlagTouch = 1;    // also report thumbstick/touch while walking (thumb rests on the stick)
constexpr uint32_t kKatFlagGesture = 2;  // holding both thumbstick clicks for 1 s turns walking off/on

struct KatShm {
    uint32_t magic;
    uint32_t version;
    uint32_t seq;           // seqlock: odd = writer is mid-update
    uint32_t connected;     // treadmill connected
    uint64_t tick_ms;       // writer's GetTickCount64(), for stale data detection
    float x, y;             // body-relative stick vector, -1..1, y positive = forward
    float kat_yaw;          // treadmill body angle in degrees
    float trim_tau;         // s, trimming of the body-to-head alignment while walking (0 = off)
    uint32_t heading_mode;  // 0 = head (vector unchanged), 1 = body (rotate by body-to-head angle)
    uint32_t hand;          // 0 = left stick, 1 = right stick
    uint32_t recenter;      // counter; a change = recenter
    int32_t yaw_sign;       // force +1 / -1, 0 = detect automatically
    uint32_t debug;         // 1 = layer writes %LOCALAPPDATA%\KatBridgeXR\frames-<exe>.csv per frame
    float rel_deadband;     // degrees: smaller body-to-head angles (hip sway while walking) barely steer
    float rel_tau;          // s, smoothing of the body-to-head angle (0 = off)
    uint32_t flags;         // kKatFlag*
    uint32_t output_mode;   // 0 = thumbstick, 1 = shift play space (no controller input)
    float move_speed;       // m/s at full deflection (output_mode 1 only)
};

static_assert(sizeof(KatShm) == 80, "layout must match xrlayer.py");
static_assert(offsetof(KatShm, tick_ms) == 16, "layout must match xrlayer.py");
static_assert(offsetof(KatShm, yaw_sign) == 52, "layout must match xrlayer.py");
static_assert(offsetof(KatShm, debug) == 56, "layout must match xrlayer.py");
static_assert(offsetof(KatShm, rel_tau) == 64, "layout must match xrlayer.py");
static_assert(offsetof(KatShm, move_speed) == 76, "layout must match xrlayer.py");
