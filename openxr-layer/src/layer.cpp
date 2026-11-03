// OpenXR API layer: adds the KAT walking movement (from bridge.py via shared memory) to the game's
// thumbstick action. Everything else is passed through unchanged. While bridge.py is not running,
// the layer changes nothing.
//
// Flow:
//   xrSuggestInteractionProfileBindings  -> remember which action is bound to .../input/thumbstick(/x|/y)
//   xrWaitFrame                          -> remember the predicted display time for the head pose
//   xrGetActionStateVector2f / Float     -> add the KAT vector (computed once per frame)
//
// Direction (heading_mode = 1): the KAT vector is body-relative. If the game moves relative to the
// head, the vector is rotated by (body angle - head angle). The offset between KAT yaw and VR yaw is
// set on the first value and on every recenter (assumption: the head looks forward over the body) and
// slowly trimmed while walking (trim_tau).
//
// Play-space mode (output_mode = 1): instead of the stick, the tracked position is shifted. The layer
// integrates walking speed into an offset T (horizontal, in its own STAGE/LOCAL space) and reports head
// and controllers relative to the game's world spaces (LOCAL, STAGE, ...) shifted by T (xrLocateViews,
// xrLocateSpace(s)). The game takes this for real room-scale walking. In xrEndFrame, T is subtracted
// from the world-space layer poses again so the runtime does not "correct back" the image. T is stored
// per display time so that locating and submitting the same frame match.
//
// Gesture (flag kKatFlagGesture): the layer adds its own action set to the game's (bindings for both
// thumbstick clicks and haptics, appended in xrSuggestInteractionProfileBindings / xrAttachSessionActionSets /
// xrSyncActions). Holding both clicks for 1 s turns walking off or on; the controllers vibrate twice for off
// and once for on. Turning on also realigns the direction (look forward over your body when doing it).

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define _CRT_SECURE_NO_WARNINGS
#include <windows.h>

#include <openxr/openxr.h>
#include <openxr/openxr_loader_negotiation.h>

#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <map>
#include <mutex>
#include <share.h>
#include <unordered_map>
#include <vector>

#include "kat_shm.h"

namespace {

constexpr const char* kLayerName = "XR_APILAYER_KATBRIDGE_walk";
constexpr float kPi = 3.14159265358979f;
constexpr ULONGLONG kStaleMs = 300;
constexpr ULONGLONG kLostMs = 2000;            // drop the alignment only after a data gap this long
constexpr double kAutoSignThreshold = 400.0;   // sum of dHead*dBody in deg^2 before deciding
constexpr XrTime kGestureHoldNs = 1000000000;  // both thumbstick clicks held this long = walking off/on
constexpr XrTime kPulseGapNs = 250000000;      // between the two "off" vibrations

enum : uint8_t { kVec2 = 1, kX = 2, kY = 4, kOther = 8, kStickTouch = 16 };

// Bindings of an action in one interaction profile. kOther: in this profile the action is (also) bound to
// something other than the stick, e.g. the trigger. Then nothing is added, otherwise walking fires the trigger.
struct Bound {
    uint8_t hand[2] = {0, 0};  // bits kVec2/kX/kY/kStickTouch/kOther per hand
    uint8_t any = 0;           // kOther for bindings without a hand (e.g. gamepad)
};

// Last reported value per query (action + subaction path), so changedSinceLastSync is only set on a change, like a
// real stick. Otherwise the game takes a permanent "changed" for active input on that hand.
struct LastOut {
    XrTime frame = 0;
    bool valid = false, prevValid = false;
    float v[2] = {0, 0}, prev[2] = {0, 0};
};

struct Layer {
    std::mutex mtx;
    XrInstance instance = XR_NULL_HANDLE;
    bool active = false;  // all next-layer functions loaded

    PFN_xrGetInstanceProcAddr gipa = nullptr;
    PFN_xrDestroyInstance destroyInstance = nullptr;
    PFN_xrCreateSession createSession = nullptr;
    PFN_xrDestroySession destroySession = nullptr;
    PFN_xrSuggestInteractionProfileBindings suggestBindings = nullptr;
    PFN_xrCreateAction createAction = nullptr;
    PFN_xrDestroyAction destroyAction = nullptr;
    PFN_xrDestroyActionSet destroyActionSet = nullptr;
    PFN_xrGetCurrentInteractionProfile getCurrentProfile = nullptr;
    PFN_xrGetActionStateVector2f getVec2 = nullptr;
    PFN_xrGetActionStateFloat getFloat = nullptr;
    PFN_xrGetActionStateBoolean getBool = nullptr;
    PFN_xrWaitFrame waitFrame = nullptr;
    PFN_xrPathToString pathToString = nullptr;
    PFN_xrStringToPath stringToPath = nullptr;
    PFN_xrCreateReferenceSpace createRefSpace = nullptr;
    PFN_xrCreateActionSpace createActionSpace = nullptr;
    PFN_xrLocateSpace locateSpace = nullptr;
    PFN_xrDestroySpace destroySpace = nullptr;
    PFN_xrLocateViews locateViews = nullptr;
    PFN_xrEndFrame endFrame = nullptr;
    PFN_xrLocateSpaces locateSpaces = nullptr;        // OpenXR 1.1, optional
    PFN_xrLocateSpaces locateSpacesKHR = nullptr;     // XR_KHR_locate_spaces, optional
    PFN_xrCreateActionSet createActionSet = nullptr;  // gesture, optional
    PFN_xrAttachSessionActionSets attachActionSets = nullptr;
    PFN_xrSyncActions syncActions = nullptr;
    PFN_xrApplyHapticFeedback applyHaptic = nullptr;

    XrPath handPath[2] = {XR_NULL_PATH, XR_NULL_PATH};
    std::unordered_map<XrAction, std::unordered_map<XrPath, Bound>> actions;  // action -> profile -> bindings
    std::unordered_map<XrAction, XrActionSet> actionSet;                      // for xrDestroyActionSet
    XrPath curProfile[2] = {XR_NULL_PATH, XR_NULL_PATH};                      // active profile per hand
    std::map<std::pair<XrAction, XrPath>, LastOut> lastOut;
    uint32_t flags = 0;

    XrSession session = XR_NULL_HANDLE;
    XrSpace viewSpace = XR_NULL_HANDLE;
    XrSpace baseSpace = XR_NULL_HANDLE;
    bool spacesFailed = false;
    XrTime frameTime = 0;

    HANDLE map = nullptr;
    const volatile KatShm* shm = nullptr;
    ULONGLONG nextOpenTry = 0;

    // result for the current frame
    XrTime computedFor = -1;
    float kx = 0, ky = 0;
    int hand = 0;

    // alignment
    bool live = false;
    ULONGLONG lastGoodMs = 0;
    bool calibrated = false;
    float offset = 0;
    float relF = 0;  // smoothed body-to-head angle
    uint32_t recenterSeen = 0;
    bool haveLast = false;
    float lastHead = 0, lastKat = 0;
    XrTime lastTime = 0;
    double corr = 0;
    int autoSign = 0;

    // play-space mode
    std::unordered_map<XrSpace, bool> spaceTracked;  // game spaces: true = moves with the user (VIEW, controllers)
    bool spaceMode = false;
    float T[2] = {0, 0};  // offset x/z in our own baseSpace, meters
    XrTime lastMoveTime = 0;
    struct TEntry {
        XrTime t;
        float x, z;
    } ring[32] = {};
    int ringPos = 0;

    // gesture: own action set, added to the game's
    bool gestureOk = false;  // functions loaded
    XrActionSet gestSet = XR_NULL_HANDLE;
    XrAction gestClick = XR_NULL_HANDLE, gestHaptic = XR_NULL_HANDLE;
    bool gestAttached = false;  // attached to the current session
    bool walkOff = false;       // walking turned off by the gesture
    bool gestHolding = false;   // both clicks held ...
    XrTime gestSince = 0;       // ... since
    bool gestFired = false;     // toggled during this hold, wait for release
    int pulsesLeft = 0;
    XrTime nextPulse = 0;

    FILE* log = nullptr;
    FILE* frames = nullptr;
    ULONGLONG framesFlush = 0;
};

Layer g;

// %LOCALAPPDATA%\KatBridgeXR\<name>-<exe>.<ext>: one file per program so game and test do not overwrite each other.
FILE* OpenLogFile(const char* name, const char* ext) {
    char dir[MAX_PATH];
    DWORD n = GetEnvironmentVariableA("LOCALAPPDATA", dir, sizeof(dir));
    if (n == 0 || n >= sizeof(dir)) return nullptr;
    char exe[MAX_PATH] = "app";
    if (GetModuleFileNameA(nullptr, exe, sizeof(exe))) {
        const char* base = strrchr(exe, '\\');
        memmove(exe, base ? base + 1 : exe, strlen(base ? base + 1 : exe) + 1);
        char* dot = strrchr(exe, '.');
        if (dot) *dot = 0;
    }
    char path[MAX_PATH];
    snprintf(path, sizeof(path), "%s\\KatBridgeXR", dir);
    CreateDirectoryA(path, nullptr);
    snprintf(path, sizeof(path), "%s\\KatBridgeXR\\%s-%s.%s", dir, name, exe, ext);
    return _fsopen(path, "w", _SH_DENYNO);
}

void Log(const char* fmt, ...) {
    if (!g.log) {
        g.log = OpenLogFile("layer", "log");
        if (!g.log) return;
        fprintf(g.log, "PID %lu\n", GetCurrentProcessId());
    }
    va_list ap;
    va_start(ap, fmt);
    vfprintf(g.log, fmt, ap);
    va_end(ap);
    fputc('\n', g.log);
    fflush(g.log);
}

// Per-frame log for troubleshooting (only with debug = 1). tick = timestamp of the bridge value, matches bridge.py
// --log.
void LogFrame(const KatShm& s, bool haveHead, float head, float rel, float relUsed, float xin, float yin, float xout,
              float yout) {
    if (!g.frames) {
        g.frames = OpenLogFile("frames", "csv");
        if (!g.frames) return;
        fprintf(g.frames, "tick;kat_yaw;have_head;head;offset;rel;rel_used;x_in;y_in;x_out;y_out;tx;tz\n");
        Log("Frame log opened.");
    }
    fprintf(g.frames, "%llu;%.2f;%d;%.2f;%.2f;%.2f;%.2f;%.3f;%.3f;%.3f;%.3f;%.3f;%.3f\n", (unsigned long long)s.tick_ms,
            s.kat_yaw, haveHead ? 1 : 0, head, g.offset, rel, relUsed, xin, yin, xout, yout, g.T[0], g.T[1]);
    ULONGLONG now = GetTickCount64();
    if (now >= g.framesFlush) {
        fflush(g.frames);
        g.framesFlush = now + 1000;
    }
}

float WrapDeg(float d) {
    d = fmodf(d + 180.0f, 360.0f);
    if (d < 0) d += 360.0f;
    return d - 180.0f;
}

// Reads a consistent snapshot from shared memory (seqlock). false = no or stale data.
bool ReadShm(KatShm* out) {
    if (!g.shm) {
        ULONGLONG now = GetTickCount64();
        if (now < g.nextOpenTry) return false;
        g.nextOpenTry = now + 1000;
        g.map = OpenFileMappingW(FILE_MAP_READ, FALSE, KAT_SHM_NAME);
        if (!g.map) return false;
        g.shm = static_cast<const volatile KatShm*>(MapViewOfFile(g.map, FILE_MAP_READ, 0, 0, sizeof(KatShm)));
        if (!g.shm) {
            CloseHandle(g.map);
            g.map = nullptr;
            return false;
        }
        Log("Shared memory connected (bridge.py is running).");
    }
    for (int i = 0; i < 4; ++i) {
        uint32_t s1 = g.shm->seq;
        if (s1 & 1) continue;
        MemoryBarrier();
        memcpy(out, const_cast<const KatShm*>(g.shm), sizeof(KatShm));
        MemoryBarrier();
        if (g.shm->seq != s1) continue;
        if (out->magic != kKatShmMagic || out->version != kKatShmVersion) return false;
        return GetTickCount64() - out->tick_ms <= kStaleMs;
    }
    return false;
}

// Head yaw in degrees, positive = turned right (OpenXR: Y up, -Z forward).
bool HeadYaw(XrTime t, float* yaw) {
    if (t == 0 || g.spacesFailed || g.session == XR_NULL_HANDLE) return false;
    if (g.viewSpace == XR_NULL_HANDLE) {
        XrReferenceSpaceCreateInfo ci{XR_TYPE_REFERENCE_SPACE_CREATE_INFO};
        ci.poseInReferenceSpace.orientation.w = 1.0f;
        ci.referenceSpaceType = XR_REFERENCE_SPACE_TYPE_VIEW;
        if (XR_FAILED(g.createRefSpace(g.session, &ci, &g.viewSpace))) {
            g.viewSpace = XR_NULL_HANDLE;
            g.spacesFailed = true;
            Log("ERROR: cannot create VIEW space, direction stays head-relative.");
            return false;
        }
        ci.referenceSpaceType = XR_REFERENCE_SPACE_TYPE_STAGE;
        if (XR_FAILED(g.createRefSpace(g.session, &ci, &g.baseSpace))) {
            ci.referenceSpaceType = XR_REFERENCE_SPACE_TYPE_LOCAL;
            if (XR_FAILED(g.createRefSpace(g.session, &ci, &g.baseSpace))) {
                g.baseSpace = XR_NULL_HANDLE;
                g.spacesFailed = true;
                Log("ERROR: cannot create STAGE/LOCAL space, direction stays head-relative.");
                return false;
            }
            Log("Reference for head yaw: LOCAL");
        } else {
            Log("Reference for head yaw: STAGE");
        }
    }
    XrSpaceLocation loc{XR_TYPE_SPACE_LOCATION};
    if (XR_FAILED(g.locateSpace(g.viewSpace, g.baseSpace, t, &loc)) ||
        !(loc.locationFlags & XR_SPACE_LOCATION_ORIENTATION_VALID_BIT))
        return false;
    const XrQuaternionf& q = loc.pose.orientation;
    *yaw = atan2f(-2.0f * (q.x * q.z + q.w * q.y), 1.0f - 2.0f * (q.x * q.x + q.y * q.y)) * 180.0f / kPi;
    return true;
}

void UpdateProfiles();

// Computes the KAT vector for the current frame (g.kx, g.ky). Call only while holding g.mtx.
void UpdateKat() {
    XrTime t = g.frameTime;
    if (t != 0 && t == g.computedFor) return;
    g.computedFor = t;
    g.kx = g.ky = 0;
    UpdateProfiles();

    KatShm s;
    if (!ReadShm(&s) || !s.connected) {
        // Short gaps (bridge hiccups) keep the alignment, only longer ones reset it
        if (g.live && GetTickCount64() - g.lastGoodMs > kLostMs) {
            Log("No more KAT data (bridge quit or treadmill disconnected).");
            g.live = g.calibrated = g.haveLast = false;
        }
        return;
    }
    g.lastGoodMs = GetTickCount64();
    if (!g.live) {
        Log("KAT data arriving (heading_mode=%u, hand=%u, yaw_sign=%d, trim=%.1fs, deadband=%.1f deg, "
            "smoothing=%.2fs).",
            s.heading_mode, s.hand, s.yaw_sign, s.trim_tau, s.rel_deadband, s.rel_tau);
        g.live = true;
        g.recenterSeen = s.recenter;
    }
    g.hand = s.hand == 1 ? 1 : 0;
    g.flags = s.flags;
    if (!(g.flags & kKatFlagGesture)) g.walkOff = false;  // gesture switched off in the bridge: walking is on
    if (g.walkOff) s.x = s.y = 0;
    if (g.spaceMode != (s.output_mode == 1)) {
        g.spaceMode = s.output_mode == 1;
        Log("Output: %s", g.spaceMode ? "shift play space" : "thumbstick");
    }
    float x = s.x, y = s.y;

    float head = 0, relDeg = 0, relUsed = 0;
    bool haveHead = (s.heading_mode == 1 || g.spaceMode) && HeadYaw(t, &head);
    if (haveHead && s.heading_mode == 1) {
        float dt = g.lastTime != 0 ? static_cast<float>(t - g.lastTime) * 1e-9f : 0.0f;
        dt = dt < 0 ? 0 : dt > 0.1f ? 0.1f : dt;
        if (s.recenter != g.recenterSeen) {
            g.recenterSeen = s.recenter;
            g.calibrated = false;
        }
        if (s.yaw_sign == 0 && g.autoSign == 0 && g.haveLast) {
            // Head and body mostly turn together: sign of the correlation = sign of KAT yaw
            float dh = WrapDeg(head - g.lastHead), dk = WrapDeg(s.kat_yaw - g.lastKat);
            if (fabsf(dh) > 0.2f && fabsf(dk) > 0.2f) g.corr += dh * dk;
            if (fabs(g.corr) > kAutoSignThreshold) {
                g.autoSign = g.corr > 0 ? 1 : -1;
                g.calibrated = false;
                Log("KAT yaw sign detected automatically: %+d", g.autoSign);
            }
        }
        int sign = s.yaw_sign != 0 ? (s.yaw_sign > 0 ? 1 : -1) : (g.autoSign != 0 ? g.autoSign : 1);
        float body = sign * s.kat_yaw;

        if (!g.calibrated) {
            g.offset = WrapDeg(head - body);
            g.relF = 0;
            g.calibrated = true;
            Log("Aligned: head %.1f, KAT %.1f, offset %.1f", head, s.kat_yaw, g.offset);
        } else if (s.trim_tau > 0 && x * x + y * y > 0.09f) {
            g.offset = WrapDeg(g.offset + WrapDeg(head - body - g.offset) * (1.0f - expf(-dt / s.trim_tau)));
        }

        relDeg = WrapDeg(body + g.offset - head);
        // Hip sway: the body-to-head angle swings by a few degrees while walking. Smooth, then a soft deadband:
        // below rel_deadband little effect (quadratic), full angle from 2 * rel_deadband.
        g.relF = s.rel_tau > 0 ? WrapDeg(g.relF + WrapDeg(relDeg - g.relF) * (1.0f - expf(-dt / s.rel_tau))) : relDeg;
        relUsed = g.relF;
        if (s.rel_deadband > 0) {
            float k = fabsf(relUsed) / (2.0f * s.rel_deadband);
            k = k > 1.0f ? 1.0f : k;
            relUsed *= k * k;
        }
        float rel = relUsed * kPi / 180.0f;
        float c = cosf(rel), sn = sinf(rel);
        float rx = x * c + y * sn, ry = y * c - x * sn;
        x = rx;
        y = ry;

        g.lastHead = head;
        g.lastKat = s.kat_yaw;
        g.lastTime = t;
        g.haveLast = true;
    }
    if (g.spaceMode) {
        // x/y are now in the head frame (right/forward). Forward at yaw psi (right positive): (sin, 0, -cos)
        float dt = g.lastMoveTime != 0 && t > g.lastMoveTime ? static_cast<float>(t - g.lastMoveTime) * 1e-9f : 0.0f;
        dt = dt > 0.1f ? 0.1f : dt;
        if (haveHead && dt > 0) {
            float a = head * kPi / 180.0f, v = s.move_speed;
            float fx = sinf(a), fz = -cosf(a), rx = cosf(a), rz = sinf(a);
            g.T[0] += (fx * y + rx * x) * v * dt;
            g.T[1] += (fz * y + rz * x) * v * dt;
        }
        g.lastMoveTime = t;
    }
    if (s.debug) LogFrame(s, haveHead, head, relDeg, relUsed, s.x, s.y, x, y);
    g.kx = g.spaceMode ? 0.0f : x;
    g.ky = g.spaceMode ? 0.0f : y;
}

// ---- play-space mode: apply offset T ----

XrVector3f Rotate(const XrQuaternionf& q, const XrVector3f& v) {
    // v' = v + 2w(u x v) + 2 u x (u x v), u = (x, y, z)
    XrVector3f u{q.x, q.y, q.z};
    XrVector3f c{u.y * v.z - u.z * v.y, u.z * v.x - u.x * v.z, u.x * v.y - u.y * v.x};
    XrVector3f cc{u.y * c.z - u.z * c.y, u.z * c.x - u.x * c.z, u.x * c.y - u.y * c.x};
    return {v.x + 2 * (q.w * c.x + cc.x), v.y + 2 * (q.w * c.y + cc.y), v.z + 2 * (q.w * c.z + cc.z)};
}

// T at the display time (entry of the matching frame, else the newest older one, else the current one)
void TAt(XrTime time, float* x, float* z) {
    const Layer::TEntry* best = nullptr;
    for (const auto& e : g.ring) {
        if (e.t == 0 || e.t > time) continue;
        if (!best || e.t > best->t) best = &e;
    }
    *x = best ? best->x : g.T[0];
    *z = best ? best->z : g.T[1];
}

// -1 = unknown (not created by the game as reference/action space), 0 = world, 1 = moves with the user
int SpaceKind(XrSpace s) {
    auto it = g.spaceTracked.find(s);
    return it == g.spaceTracked.end() ? -1 : it->second ? 1 : 0;
}

// T expressed in world space l at time. false = nothing to do. Call only while holding g.mtx.
bool OffsetIn(XrSpace l, XrTime time, XrVector3f* out) {
    if (!g.spaceMode || g.baseSpace == XR_NULL_HANDLE) return false;
    float x, z;
    TAt(time, &x, &z);
    if (x == 0 && z == 0) return false;
    XrSpaceLocation loc{XR_TYPE_SPACE_LOCATION};
    if (XR_FAILED(g.locateSpace(g.baseSpace, l, time, &loc)) ||
        !(loc.locationFlags & XR_SPACE_LOCATION_ORIENTATION_VALID_BIT))
        return false;
    *out = Rotate(loc.pose.orientation, XrVector3f{x, 0, z});
    return true;
}

// Adjust the pose of space relative to base (as xrLocateSpace would report it after walking T)
void ShiftLocation(XrSpace space, XrSpace base, XrTime time, XrSpaceLocationFlags flags, XrPosef* pose) {
    if (!(flags & XR_SPACE_LOCATION_POSITION_VALID_BIT)) return;
    int ks = SpaceKind(space), kb = SpaceKind(base);
    XrVector3f o;
    if (ks == 1 && kb == 0 && OffsetIn(base, time, &o)) {
        pose->position.x += o.x;
        pose->position.y += o.y;
        pose->position.z += o.z;
    } else if (ks == 0 && kb == 1 && OffsetIn(space, time, &o)) {
        XrVector3f r = Rotate(pose->orientation, o);  // T in world space -> in the frame of base
        pose->position.x -= r.x;
        pose->position.y -= r.y;
        pose->position.z -= r.z;
    }
}

const char* PathName(XrPath p, char* buf, uint32_t size) {
    uint32_t len = 0;
    if (p == XR_NULL_PATH || XR_FAILED(g.pathToString(g.instance, p, size, &len, buf))) snprintf(buf, size, "(none)");
    return buf;
}

// Active interaction profile per hand, once per frame. Call only while holding g.mtx.
void UpdateProfiles() {
    for (int h = 0; h < 2; ++h) {
        XrInteractionProfileState ps{XR_TYPE_INTERACTION_PROFILE_STATE};
        XrPath p = XR_NULL_PATH;
        if (g.session != XR_NULL_HANDLE && XR_SUCCEEDED(g.getCurrentProfile(g.session, g.handPath[h], &ps)))
            p = ps.interactionProfile;
        if (p != g.curProfile[h]) {
            char buf[XR_MAX_PATH_LENGTH];
            Log("Active profile %s: %s", h ? "right" : "left", PathName(p, buf, sizeof(buf)));
            g.curProfile[h] = p;
        }
    }
}

// Does this query read the stick (bit kVec2/kX/kY) of the selected hand? The bindings of the active profile decide;
// if it is unknown, all profiles combined. If the action is also bound to something else there (trigger, button),
// nothing is added.
bool Targets(const XrActionStateGetInfo* info, uint8_t bit) {
    auto it = g.actions.find(info->action);
    if (it == g.actions.end()) return false;
    const int h = g.hand;
    Bound b;
    XrPath prof = g.curProfile[h];
    if (prof != XR_NULL_PATH) {
        auto p = it->second.find(prof);
        if (p == it->second.end()) return false;
        b = p->second;
    } else {
        for (const auto& p : it->second) {
            b.hand[0] |= p.second.hand[0];
            b.hand[1] |= p.second.hand[1];
            b.any |= p.second.any;
        }
    }
    if (!(b.hand[h] & bit) || (b.hand[h] & kOther) || b.any) return false;
    if (info->subactionPath != XR_NULL_PATH) return info->subactionPath == g.handPath[h];
    return b.hand[1 - h] == 0;  // without a subaction path only if the other hand has nothing bound to the action
}

void RecordBinding(XrAction action, XrPath profile, const char* profName, const char* path) {
    static const char* const kHand[2] = {"/user/hand/left/", "/user/hand/right/"};
    Bound& b = g.actions[action][profile];
    for (int h = 0; h < 2; ++h) {
        size_t n = strlen(kHand[h]);
        if (strncmp(path, kHand[h], n) != 0) continue;
        const char* rest = path + n;
        uint8_t bit = !strcmp(rest, "input/thumbstick")         ? kVec2
                      : !strcmp(rest, "input/thumbstick/x")     ? kX
                      : !strcmp(rest, "input/thumbstick/y")     ? kY
                      : !strcmp(rest, "input/thumbstick/touch") ? kStickTouch
                                                                : kOther;
        b.hand[h] |= bit;
        Log("Binding %p %s: %s", (void*)action, profName, path);
        return;
    }
    b.any |= kOther;
}

float Clamp1(float v) {
    return v < -1.0f ? -1.0f : v > 1.0f ? 1.0f : v;
}

// changedSinceLastSync/lastChangeTime for the reported value: changed if the runtime says so or the reported value
// differs from the previous frame. Call only while holding g.mtx.
void MarkChanged(const XrActionStateGetInfo* info, float a, float b, XrBool32* changed, XrTime* lastChange) {
    LastOut& o = g.lastOut[{info->action, info->subactionPath}];
    if (o.frame != g.frameTime || !o.valid) {
        o.prev[0] = o.v[0];
        o.prev[1] = o.v[1];
        o.prevValid = o.valid;
        o.frame = g.frameTime;
    }
    o.v[0] = a;
    o.v[1] = b;
    o.valid = true;
    if (*changed) return;
    if (o.prevValid && a == o.prev[0] && b == o.prev[1]) return;
    *changed = XR_TRUE;
    if (g.frameTime != 0) *lastChange = g.frameTime;
}

// ---- gesture ----

// Creates the layer's own action set on the first binding suggestion. Call only while holding g.mtx.
void CreateGestureActions(XrInstance instance) {
    if (!g.gestureOk || g.gestSet != XR_NULL_HANDLE) return;
    XrActionSetCreateInfo si{XR_TYPE_ACTION_SET_CREATE_INFO};
    strcpy_s(si.actionSetName, "katbridge_gesture");
    strcpy_s(si.localizedActionSetName, "KAT Bridge");
    XrActionCreateInfo ai{XR_TYPE_ACTION_CREATE_INFO};
    ai.countSubactionPaths = 2;
    ai.subactionPaths = g.handPath;
    bool ok = XR_SUCCEEDED(g.createActionSet(instance, &si, &g.gestSet));
    ai.actionType = XR_ACTION_TYPE_BOOLEAN_INPUT;
    strcpy_s(ai.actionName, "katbridge_onoff");
    strcpy_s(ai.localizedActionName, "KAT Bridge walking on/off");
    ok = ok && XR_SUCCEEDED(g.createAction(g.gestSet, &ai, &g.gestClick));
    ai.actionType = XR_ACTION_TYPE_VIBRATION_OUTPUT;
    strcpy_s(ai.actionName, "katbridge_feedback");
    strcpy_s(ai.localizedActionName, "KAT Bridge feedback");
    ok = ok && XR_SUCCEEDED(g.createAction(g.gestSet, &ai, &g.gestHaptic));
    if (!ok) {
        g.gestureOk = false;
        Log("Gesture unavailable: cannot create the layer's actions.");
    }
}

// Does the game bind a thumbstick in this profile? Then the profile also has thumbstick/click.
bool HasThumbstick(XrInstance instance, const XrInteractionProfileSuggestedBinding* suggested) {
    char buf[XR_MAX_PATH_LENGTH];
    for (uint32_t i = 0; i < suggested->countSuggestedBindings; ++i) {
        uint32_t len = 0;
        if (XR_SUCCEEDED(g.pathToString(instance, suggested->suggestedBindings[i].binding, sizeof(buf), &len, buf)) &&
            strstr(buf, "/input/thumbstick"))
            return true;
    }
    return false;
}

void Vibrate(XrSession session, XrDuration ns) {
    XrHapticVibration v{XR_TYPE_HAPTIC_VIBRATION};
    v.duration = ns;
    v.frequency = XR_FREQUENCY_UNSPECIFIED;
    v.amplitude = 0.8f;
    for (int h = 0; h < 2; ++h) {
        XrHapticActionInfo hi{XR_TYPE_HAPTIC_ACTION_INFO, nullptr, g.gestHaptic, g.handPath[h]};
        g.applyHaptic(session, &hi, reinterpret_cast<const XrHapticBaseHeader*>(&v));
    }
}

// Evaluates the thumbstick clicks after xrSyncActions. Call only while holding g.mtx.
void GestureUpdate(XrSession session) {
    const XrTime t = g.frameTime;
    bool pressed[2] = {false, false};
    for (int h = 0; h < 2; ++h) {
        XrActionStateGetInfo gi{XR_TYPE_ACTION_STATE_GET_INFO, nullptr, g.gestClick, g.handPath[h]};
        XrActionStateBoolean st{XR_TYPE_ACTION_STATE_BOOLEAN};
        pressed[h] = XR_SUCCEEDED(g.getBool(session, &gi, &st)) && st.isActive && st.currentState;
    }
    if (g.pulsesLeft > 0 && t >= g.nextPulse) {
        Vibrate(session, 100000000);
        --g.pulsesLeft;
        g.nextPulse = t + kPulseGapNs;
    }
    if (!g.live || !(g.flags & kKatFlagGesture) || !pressed[0] || !pressed[1]) {
        g.gestHolding = g.gestFired = false;
        return;
    }
    if (!g.gestHolding) {
        g.gestHolding = true;
        g.gestSince = t;
        return;
    }
    if (g.gestFired || t - g.gestSince < kGestureHoldNs) return;
    g.gestFired = true;
    g.walkOff = !g.walkOff;
    if (g.walkOff) {
        Vibrate(session, 100000000);  // off: two short pulses
        g.pulsesLeft = 1;
        g.nextPulse = t + kPulseGapNs;
    } else {
        Vibrate(session, 300000000);  // on: one long pulse
        g.calibrated = false;         // and realign the direction
    }
    Log("Gesture: walking %s", g.walkOff ? "off" : "on");
}

// ---- Hooks ----

XrResult XRAPI_CALL Hook_xrSuggestInteractionProfileBindings(XrInstance instance,
                                                             const XrInteractionProfileSuggestedBinding* suggested) {
    // Append the gesture bindings to the game's for this profile; if the runtime rejects them, pass the game's alone.
    std::vector<XrActionSuggestedBinding> extended;
    if (suggested && suggested->suggestedBindings) {
        std::lock_guard<std::mutex> lock(g.mtx);
        CreateGestureActions(instance);
        if (g.gestureOk && HasThumbstick(instance, suggested)) {
            static const char* const kPaths[4] = {"/user/hand/left/input/thumbstick/click",
                                                  "/user/hand/right/input/thumbstick/click",
                                                  "/user/hand/left/output/haptic", "/user/hand/right/output/haptic"};
            extended.assign(suggested->suggestedBindings,
                            suggested->suggestedBindings + suggested->countSuggestedBindings);
            for (int i = 0; i < 4; ++i) {
                XrPath p;
                if (XR_SUCCEEDED(g.stringToPath(instance, kPaths[i], &p)))
                    extended.push_back({i < 2 ? g.gestClick : g.gestHaptic, p});
            }
        }
    }
    XrResult r = XR_ERROR_VALIDATION_FAILURE;
    if (!extended.empty()) {
        XrInteractionProfileSuggestedBinding copy = *suggested;
        copy.countSuggestedBindings = static_cast<uint32_t>(extended.size());
        copy.suggestedBindings = extended.data();
        r = g.suggestBindings(instance, &copy);
        if (XR_FAILED(r)) Log("Gesture bindings rejected for this profile (%d), passing the game's alone.", r);
    }
    if (extended.empty() || XR_FAILED(r)) r = g.suggestBindings(instance, suggested);
    if (XR_SUCCEEDED(r) && suggested && suggested->suggestedBindings) {
        std::lock_guard<std::mutex> lock(g.mtx);
        char prof[XR_MAX_PATH_LENGTH], buf[XR_MAX_PATH_LENGTH];
        PathName(suggested->interactionProfile, prof, sizeof(prof));
        // New suggestions for a profile replace the old ones
        for (auto& a : g.actions)
            a.second.erase(suggested->interactionProfile);
        for (uint32_t i = 0; i < suggested->countSuggestedBindings; ++i) {
            const XrActionSuggestedBinding& sb = suggested->suggestedBindings[i];
            uint32_t len = 0;
            if (XR_SUCCEEDED(g.pathToString(instance, sb.binding, sizeof(buf), &len, buf)))
                RecordBinding(sb.action, suggested->interactionProfile, prof, buf);
        }
    }
    return r;
}

XrResult XRAPI_CALL Hook_xrCreateAction(XrActionSet actionSet, const XrActionCreateInfo* info, XrAction* action) {
    XrResult r = g.createAction(actionSet, info, action);
    if (XR_SUCCEEDED(r) && action) {
        std::lock_guard<std::mutex> lock(g.mtx);
        g.actionSet[*action] = actionSet;
        g.actions.erase(*action);  // the handle may be reused
    }
    return r;
}

XrResult XRAPI_CALL Hook_xrDestroyAction(XrAction action) {
    {
        std::lock_guard<std::mutex> lock(g.mtx);
        g.actions.erase(action);
        g.actionSet.erase(action);
    }
    return g.destroyAction(action);
}

XrResult XRAPI_CALL Hook_xrDestroyActionSet(XrActionSet actionSet) {
    {
        // Implicitly destroys all actions of the set; their handles may come back later for other actions
        std::lock_guard<std::mutex> lock(g.mtx);
        for (auto it = g.actionSet.begin(); it != g.actionSet.end();) {
            if (it->second == actionSet) {
                g.actions.erase(it->first);
                it = g.actionSet.erase(it);
            } else {
                ++it;
            }
        }
    }
    return g.destroyActionSet(actionSet);
}

XrResult XRAPI_CALL Hook_xrGetActionStateVector2f(XrSession session, const XrActionStateGetInfo* getInfo,
                                                  XrActionStateVector2f* state) {
    XrResult r = g.getVec2(session, getInfo, state);
    if (XR_FAILED(r) || !getInfo || !state) return r;
    std::lock_guard<std::mutex> lock(g.mtx);
    UpdateKat();
    if (!Targets(getInfo, kVec2)) return r;
    float x = state->currentState.x + g.kx, y = state->currentState.y + g.ky;
    float len = sqrtf(x * x + y * y);
    if (len > 1.0f) {
        x /= len;
        y /= len;
    }
    state->currentState.x = x;
    state->currentState.y = y;
    MarkChanged(getInfo, x, y, &state->changedSinceLastSync, &state->lastChangeTime);
    return r;
}

XrResult XRAPI_CALL Hook_xrGetActionStateFloat(XrSession session, const XrActionStateGetInfo* getInfo,
                                               XrActionStateFloat* state) {
    XrResult r = g.getFloat(session, getInfo, state);
    if (XR_FAILED(r) || !getInfo || !state) return r;
    std::lock_guard<std::mutex> lock(g.mtx);
    UpdateKat();
    float add;
    if (Targets(getInfo, kX))
        add = g.kx;
    else if (Targets(getInfo, kY))
        add = g.ky;
    else
        return r;
    state->currentState = Clamp1(state->currentState + add);
    MarkChanged(getInfo, state->currentState, 0, &state->changedSinceLastSync, &state->lastChangeTime);
    return r;
}

// While walking, "the thumb rests on the stick" (thumbstick/touch), like real stick use.
XrResult XRAPI_CALL Hook_xrGetActionStateBoolean(XrSession session, const XrActionStateGetInfo* getInfo,
                                                 XrActionStateBoolean* state) {
    XrResult r = g.getBool(session, getInfo, state);
    if (XR_FAILED(r) || !getInfo || !state) return r;
    std::lock_guard<std::mutex> lock(g.mtx);
    UpdateKat();
    if (!(g.flags & kKatFlagTouch) || !Targets(getInfo, kStickTouch)) return r;
    if (g.kx != 0 || g.ky != 0) state->currentState = XR_TRUE;
    MarkChanged(getInfo, state->currentState ? 1.0f : 0.0f, 0, &state->changedSinceLastSync, &state->lastChangeTime);
    return r;
}

XrResult XRAPI_CALL Hook_xrWaitFrame(XrSession session, const XrFrameWaitInfo* info, XrFrameState* frameState) {
    XrResult r = g.waitFrame(session, info, frameState);
    if (XR_SUCCEEDED(r) && frameState) {
        std::lock_guard<std::mutex> lock(g.mtx);
        if (session == g.session) {
            g.frameTime = frameState->predictedDisplayTime;
            UpdateKat();  // once per frame so T is fixed for every display time
            g.ring[g.ringPos] = {g.frameTime, g.T[0], g.T[1]};
            g.ringPos = (g.ringPos + 1) % (int)(sizeof(g.ring) / sizeof(g.ring[0]));
        }
    }
    return r;
}

XrResult XRAPI_CALL Hook_xrAttachSessionActionSets(XrSession session, const XrSessionActionSetsAttachInfo* info) {
    XrActionSet set = XR_NULL_HANDLE;
    {
        std::lock_guard<std::mutex> lock(g.mtx);
        if (g.gestureOk && session == g.session) set = g.gestSet;
    }
    if (info && info->actionSets && set != XR_NULL_HANDLE) {
        std::vector<XrActionSet> sets(info->actionSets, info->actionSets + info->countActionSets);
        sets.push_back(set);
        XrSessionActionSetsAttachInfo copy = *info;
        copy.countActionSets = static_cast<uint32_t>(sets.size());
        copy.actionSets = sets.data();
        XrResult r = g.attachActionSets(session, &copy);
        if (XR_SUCCEEDED(r)) {
            std::lock_guard<std::mutex> lock(g.mtx);
            g.gestAttached = true;
            Log("Gesture ready: hold both thumbstick clicks for 1 s to turn walking off/on.");
            return r;
        }
        Log("Gesture unavailable: the runtime rejected the layer's action set (%d).", r);
    }
    return g.attachActionSets(session, info);
}

XrResult XRAPI_CALL Hook_xrSyncActions(XrSession session, const XrActionsSyncInfo* info) {
    XrActionSet set = XR_NULL_HANDLE;
    {
        std::lock_guard<std::mutex> lock(g.mtx);
        if (g.gestAttached && session == g.session) set = g.gestSet;
    }
    if (!info || set == XR_NULL_HANDLE) return g.syncActions(session, info);
    std::vector<XrActiveActionSet> sets(info->activeActionSets, info->activeActionSets + info->countActiveActionSets);
    sets.push_back({set, XR_NULL_PATH});
    XrActionsSyncInfo copy = *info;
    copy.countActiveActionSets = static_cast<uint32_t>(sets.size());
    copy.activeActionSets = sets.data();
    XrResult r = g.syncActions(session, &copy);
    if (r != XR_SUCCESS) return r;  // also XR_SESSION_NOT_FOCUSED: no input then
    std::lock_guard<std::mutex> lock(g.mtx);
    GestureUpdate(session);
    return r;
}

XrResult XRAPI_CALL Hook_xrCreateReferenceSpace(XrSession session, const XrReferenceSpaceCreateInfo* info,
                                                XrSpace* space) {
    XrResult r = g.createRefSpace(session, info, space);
    if (XR_SUCCEEDED(r) && info && space) {
        std::lock_guard<std::mutex> lock(g.mtx);
        g.spaceTracked[*space] = info->referenceSpaceType == XR_REFERENCE_SPACE_TYPE_VIEW;
    }
    return r;
}

XrResult XRAPI_CALL Hook_xrCreateActionSpace(XrSession session, const XrActionSpaceCreateInfo* info, XrSpace* space) {
    XrResult r = g.createActionSpace(session, info, space);
    if (XR_SUCCEEDED(r) && space) {
        std::lock_guard<std::mutex> lock(g.mtx);
        g.spaceTracked[*space] = true;
    }
    return r;
}

XrResult XRAPI_CALL Hook_xrDestroySpace(XrSpace space) {
    {
        std::lock_guard<std::mutex> lock(g.mtx);
        g.spaceTracked.erase(space);
    }
    return g.destroySpace(space);
}

XrResult XRAPI_CALL Hook_xrLocateSpace(XrSpace space, XrSpace baseSpace, XrTime time, XrSpaceLocation* location) {
    XrResult r = g.locateSpace(space, baseSpace, time, location);
    if (XR_FAILED(r) || !location || !g.spaceMode) return r;
    std::lock_guard<std::mutex> lock(g.mtx);
    ShiftLocation(space, baseSpace, time, location->locationFlags, &location->pose);
    return r;
}

XrResult LocateSpacesImpl(PFN_xrLocateSpaces next, XrSession session, const XrSpacesLocateInfo* info,
                          XrSpaceLocations* locations) {
    if (!next) return XR_ERROR_FUNCTION_UNSUPPORTED;
    XrResult r = next(session, info, locations);
    if (XR_FAILED(r) || !info || !locations || !locations->locations || !g.spaceMode) return r;
    std::lock_guard<std::mutex> lock(g.mtx);
    uint32_t n = info->spaceCount < locations->locationCount ? info->spaceCount : locations->locationCount;
    for (uint32_t i = 0; i < n; ++i) {
        XrSpaceLocationData& d = locations->locations[i];
        ShiftLocation(info->spaces[i], info->baseSpace, info->time, d.locationFlags, &d.pose);
    }
    return r;
}

XrResult XRAPI_CALL Hook_xrLocateSpaces(XrSession session, const XrSpacesLocateInfo* info,
                                        XrSpaceLocations* locations) {
    return LocateSpacesImpl(g.locateSpaces, session, info, locations);
}

XrResult XRAPI_CALL Hook_xrLocateSpacesKHR(XrSession session, const XrSpacesLocateInfo* info,
                                           XrSpaceLocations* locations) {
    return LocateSpacesImpl(g.locateSpacesKHR, session, info, locations);
}

XrResult XRAPI_CALL Hook_xrLocateViews(XrSession session, const XrViewLocateInfo* info, XrViewState* viewState,
                                       uint32_t capacity, uint32_t* count, XrView* views) {
    XrResult r = g.locateViews(session, info, viewState, capacity, count, views);
    if (XR_FAILED(r) || !info || !viewState || !views || !count || !g.spaceMode) return r;
    if (!(viewState->viewStateFlags & XR_VIEW_STATE_POSITION_VALID_BIT)) return r;
    std::lock_guard<std::mutex> lock(g.mtx);
    XrVector3f o;
    if (SpaceKind(info->space) != 0 || !OffsetIn(info->space, info->displayTime, &o)) return r;
    for (uint32_t i = 0; i < *count && i < capacity; ++i) {
        views[i].pose.position.x += o.x;
        views[i].pose.position.y += o.y;
        views[i].pose.position.z += o.z;
    }
    return r;
}

// Shift the poses of layers submitted in world spaces back by T (copies, the input is const).
XrResult XRAPI_CALL Hook_xrEndFrame(XrSession session, const XrFrameEndInfo* info) {
    if (!info || !info->layers || info->layerCount == 0 || !g.spaceMode) return g.endFrame(session, info);
    std::vector<const XrCompositionLayerBaseHeader*> layers(info->layers, info->layers + info->layerCount);
    std::vector<XrCompositionLayerProjection> projs;
    std::vector<std::vector<XrCompositionLayerProjectionView>> views;
    std::vector<XrCompositionLayerQuad> quads;
    std::vector<XrCompositionLayerCylinderKHR> cyls;
    projs.reserve(info->layerCount);
    views.reserve(info->layerCount);
    quads.reserve(info->layerCount);
    cyls.reserve(info->layerCount);
    {
        std::lock_guard<std::mutex> lock(g.mtx);
        auto shift = [](XrPosef& p, const XrVector3f& o) {
            p.position.x -= o.x;
            p.position.y -= o.y;
            p.position.z -= o.z;
        };
        for (uint32_t i = 0; i < info->layerCount; ++i) {
            const XrCompositionLayerBaseHeader* l = layers[i];
            XrVector3f o;
            if (!l || SpaceKind(l->space) != 0 || !OffsetIn(l->space, info->displayTime, &o)) continue;
            if (l->type == XR_TYPE_COMPOSITION_LAYER_PROJECTION) {
                projs.push_back(*reinterpret_cast<const XrCompositionLayerProjection*>(l));
                XrCompositionLayerProjection& p = projs.back();
                views.emplace_back(p.views, p.views + p.viewCount);
                for (auto& v : views.back())
                    shift(v.pose, o);
                p.views = views.back().data();
                layers[i] = reinterpret_cast<const XrCompositionLayerBaseHeader*>(&p);
            } else if (l->type == XR_TYPE_COMPOSITION_LAYER_QUAD) {
                quads.push_back(*reinterpret_cast<const XrCompositionLayerQuad*>(l));
                shift(quads.back().pose, o);
                layers[i] = reinterpret_cast<const XrCompositionLayerBaseHeader*>(&quads.back());
            } else if (l->type == XR_TYPE_COMPOSITION_LAYER_CYLINDER_KHR) {
                cyls.push_back(*reinterpret_cast<const XrCompositionLayerCylinderKHR*>(l));
                shift(cyls.back().pose, o);
                layers[i] = reinterpret_cast<const XrCompositionLayerBaseHeader*>(&cyls.back());
            }
        }
    }
    XrFrameEndInfo copy = *info;
    copy.layers = layers.data();
    return g.endFrame(session, &copy);
}

void ReleaseSpaces() {
    if (g.viewSpace != XR_NULL_HANDLE) g.destroySpace(g.viewSpace);
    if (g.baseSpace != XR_NULL_HANDLE) g.destroySpace(g.baseSpace);
    g.viewSpace = g.baseSpace = XR_NULL_HANDLE;
    g.spacesFailed = false;
}

XrResult XRAPI_CALL Hook_xrCreateSession(XrInstance instance, const XrSessionCreateInfo* info, XrSession* session) {
    XrResult r = g.createSession(instance, info, session);
    if (XR_SUCCEEDED(r)) {
        std::lock_guard<std::mutex> lock(g.mtx);
        g.session = *session;
        g.frameTime = 0;
        g.computedFor = -1;
        g.calibrated = g.haveLast = false;
        g.T[0] = g.T[1] = 0;
        g.lastMoveTime = 0;
        for (auto& e : g.ring)
            e = {};
        g.gestAttached = g.gestHolding = g.gestFired = false;
        g.pulsesLeft = 0;
        Log("Session created.");
    }
    return r;
}

XrResult XRAPI_CALL Hook_xrDestroySession(XrSession session) {
    {
        std::lock_guard<std::mutex> lock(g.mtx);
        if (session == g.session) {
            ReleaseSpaces();
            g.spaceTracked.clear();  // spaces belong to the session
            g.session = XR_NULL_HANDLE;
            g.frameTime = 0;
        }
    }
    return g.destroySession(session);
}

XrResult XRAPI_CALL Hook_xrDestroyInstance(XrInstance instance) {
    PFN_xrDestroyInstance next = g.destroyInstance;
    {
        std::lock_guard<std::mutex> lock(g.mtx);
        g.actions.clear();
        g.actionSet.clear();
        g.lastOut.clear();
        g.spaceTracked.clear();
        g.curProfile[0] = g.curProfile[1] = XR_NULL_PATH;
        g.session = XR_NULL_HANDLE;
        g.viewSpace = g.baseSpace = XR_NULL_HANDLE;  // belong to the session, which ends with the instance
        g.instance = XR_NULL_HANDLE;
        g.active = false;
        g.gestSet = XR_NULL_HANDLE;  // destroyed with the instance
        g.gestClick = g.gestHaptic = XR_NULL_HANDLE;
        g.gestureOk = g.gestAttached = g.walkOff = false;
    }
    return next ? next(instance) : XR_ERROR_HANDLE_INVALID;
}

XrResult XRAPI_CALL Hook_xrGetInstanceProcAddr(XrInstance instance, const char* name, PFN_xrVoidFunction* function);

struct HookEntry {
    const char* name;
    PFN_xrVoidFunction fn;
};

const HookEntry kHooks[] = {
    {"xrGetInstanceProcAddr", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrGetInstanceProcAddr)},
    {"xrDestroyInstance", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrDestroyInstance)},
    {"xrCreateSession", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrCreateSession)},
    {"xrDestroySession", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrDestroySession)},
    {"xrSuggestInteractionProfileBindings",
     reinterpret_cast<PFN_xrVoidFunction>(Hook_xrSuggestInteractionProfileBindings)},
    {"xrCreateAction", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrCreateAction)},
    {"xrDestroyAction", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrDestroyAction)},
    {"xrDestroyActionSet", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrDestroyActionSet)},
    {"xrGetActionStateVector2f", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrGetActionStateVector2f)},
    {"xrGetActionStateFloat", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrGetActionStateFloat)},
    {"xrGetActionStateBoolean", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrGetActionStateBoolean)},
    {"xrWaitFrame", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrWaitFrame)},
    {"xrAttachSessionActionSets", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrAttachSessionActionSets)},
    {"xrSyncActions", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrSyncActions)},
    {"xrCreateReferenceSpace", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrCreateReferenceSpace)},
    {"xrCreateActionSpace", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrCreateActionSpace)},
    {"xrDestroySpace", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrDestroySpace)},
    {"xrLocateSpace", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrLocateSpace)},
    {"xrLocateSpaces", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrLocateSpaces)},
    {"xrLocateSpacesKHR", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrLocateSpacesKHR)},
    {"xrLocateViews", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrLocateViews)},
    {"xrEndFrame", reinterpret_cast<PFN_xrVoidFunction>(Hook_xrEndFrame)},
};

XrResult XRAPI_CALL Hook_xrGetInstanceProcAddr(XrInstance instance, const char* name, PFN_xrVoidFunction* function) {
    if (!g.gipa) return XR_ERROR_HANDLE_INVALID;
    XrResult r = g.gipa(instance, name, function);
    if (XR_FAILED(r) || !name || instance == XR_NULL_HANDLE || !g.active) return r;
    for (const HookEntry& h : kHooks) {
        if (strcmp(name, h.name) == 0) {
            *function = h.fn;
            break;
        }
    }
    return r;
}

template <typename T>
bool Load(XrInstance instance, const char* name, T* out) {
    return XR_SUCCEEDED(g.gipa(instance, name, reinterpret_cast<PFN_xrVoidFunction*>(out))) && *out;
}

XrResult XRAPI_CALL Layer_xrCreateApiLayerInstance(const XrInstanceCreateInfo* info,
                                                   const XrApiLayerCreateInfo* layerInfo, XrInstance* instance) {
    if (!layerInfo || !layerInfo->nextInfo || layerInfo->structType != XR_LOADER_INTERFACE_STRUCT_API_LAYER_CREATE_INFO)
        return XR_ERROR_INITIALIZATION_FAILED;

    XrApiLayerCreateInfo chain = *layerInfo;
    chain.nextInfo = layerInfo->nextInfo->next;
    PFN_xrGetInstanceProcAddr nextGipa = layerInfo->nextInfo->nextGetInstanceProcAddr;
    XrResult r = layerInfo->nextInfo->nextCreateApiLayerInstance(info, &chain, instance);
    if (XR_FAILED(r)) return r;

    std::lock_guard<std::mutex> lock(g.mtx);
    g.instance = *instance;
    g.gipa = nextGipa;
    bool ok =
        Load(*instance, "xrDestroyInstance", &g.destroyInstance) &&
        Load(*instance, "xrCreateSession", &g.createSession) &&
        Load(*instance, "xrDestroySession", &g.destroySession) &&
        Load(*instance, "xrSuggestInteractionProfileBindings", &g.suggestBindings) &&
        Load(*instance, "xrCreateAction", &g.createAction) && Load(*instance, "xrDestroyAction", &g.destroyAction) &&
        Load(*instance, "xrDestroyActionSet", &g.destroyActionSet) &&
        Load(*instance, "xrGetCurrentInteractionProfile", &g.getCurrentProfile) &&
        Load(*instance, "xrGetActionStateVector2f", &g.getVec2) &&
        Load(*instance, "xrGetActionStateFloat", &g.getFloat) &&
        Load(*instance, "xrGetActionStateBoolean", &g.getBool) && Load(*instance, "xrWaitFrame", &g.waitFrame) &&
        Load(*instance, "xrPathToString", &g.pathToString) && Load(*instance, "xrStringToPath", &g.stringToPath) &&
        Load(*instance, "xrCreateReferenceSpace", &g.createRefSpace) &&
        Load(*instance, "xrCreateActionSpace", &g.createActionSpace) &&
        Load(*instance, "xrLocateSpace", &g.locateSpace) && Load(*instance, "xrDestroySpace", &g.destroySpace) &&
        Load(*instance, "xrLocateViews", &g.locateViews) && Load(*instance, "xrEndFrame", &g.endFrame);
    if (ok) {
        Load(*instance, "xrLocateSpaces", &g.locateSpaces);  // optional
        Load(*instance, "xrLocateSpacesKHR", &g.locateSpacesKHR);
        g.gestureOk = Load(*instance, "xrCreateActionSet", &g.createActionSet) &&
                      Load(*instance, "xrAttachSessionActionSets", &g.attachActionSets) &&
                      Load(*instance, "xrSyncActions", &g.syncActions) &&
                      Load(*instance, "xrApplyHapticFeedback", &g.applyHaptic);
        g.stringToPath(*instance, "/user/hand/left", &g.handPath[0]);
        g.stringToPath(*instance, "/user/hand/right", &g.handPath[1]);
    }

    char exe[MAX_PATH] = "?";
    GetModuleFileNameA(nullptr, exe, sizeof(exe));
    Log("%s loaded in %s (app: %s)%s", kLayerName, exe,
        info && info->applicationInfo.applicationName[0] ? info->applicationInfo.applicationName : "?",
        ok ? "" : " -- ERROR: functions missing, layer only passes through");
    g.active = ok;
    return r;
}

}  // namespace

extern "C" __declspec(dllexport) XrResult XRAPI_CALL xrNegotiateLoaderApiLayerInterface(
    const XrNegotiateLoaderInfo* loaderInfo, const char* layerName, XrNegotiateApiLayerRequest* apiLayerRequest) {
    if (!loaderInfo || !apiLayerRequest || loaderInfo->structType != XR_LOADER_INTERFACE_STRUCT_LOADER_INFO ||
        loaderInfo->structVersion != XR_LOADER_INFO_STRUCT_VERSION ||
        apiLayerRequest->structType != XR_LOADER_INTERFACE_STRUCT_API_LAYER_REQUEST ||
        apiLayerRequest->structVersion != XR_API_LAYER_INFO_STRUCT_VERSION ||
        loaderInfo->minInterfaceVersion > XR_CURRENT_LOADER_API_LAYER_VERSION ||
        loaderInfo->maxInterfaceVersion < XR_CURRENT_LOADER_API_LAYER_VERSION ||
        (layerName && strcmp(layerName, kLayerName) != 0))
        return XR_ERROR_INITIALIZATION_FAILED;

    apiLayerRequest->layerInterfaceVersion = XR_CURRENT_LOADER_API_LAYER_VERSION;
    apiLayerRequest->layerApiVersion = XR_CURRENT_API_VERSION;
    apiLayerRequest->getInstanceProcAddr = Hook_xrGetInstanceProcAddr;
    apiLayerRequest->createApiLayerInstance = Layer_xrCreateApiLayerInstance;
    return XR_SUCCESS;
}
