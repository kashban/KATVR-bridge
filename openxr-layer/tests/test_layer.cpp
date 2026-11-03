// Tests the layer without a headset: loads the DLL, puts a fake runtime behind it and checks
// that the KAT vector (from a shared memory created here) lands on the right action.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include <openxr/openxr.h>
#include <openxr/openxr_loader_negotiation.h>

#include <cmath>
#include <cstdio>
#include <cstring>
#include <map>

#include "../src/kat_shm.h"

namespace {

int failures = 0;

void Check(bool ok, const char* what) {
    printf("%s  %s\n", ok ? "OK  " : "FAIL", what);
    if (!ok) ++failures;
}

bool Near(float a, float b) {
    return fabsf(a - b) < 1e-3f;
}

float WrapTest(float d) {  // -180..180
    d = fmodf(d + 180.0f, 360.0f);
    return (d < 0 ? d + 360.0f : d) - 180.0f;
}

XrInstance const kInstance = reinterpret_cast<XrInstance>(0x1001);
XrSession const kSession = reinterpret_cast<XrSession>(0x2001);
XrAction const kMove = reinterpret_cast<XrAction>(0x3001);        // left stick, subaction left/right
XrAction const kTurn = reinterpret_cast<XrAction>(0x3002);        // right stick
XrAction const kMoveY = reinterpret_cast<XrAction>(0x3003);       // left stick, y only
XrAction const kTrig = reinterpret_cast<XrAction>(0x3004);        // left trigger AND thumbstick/y (mixed)
XrAction const kStickTouch = reinterpret_cast<XrAction>(0x3005);  // thumbstick/touch of both hands
XrActionSet const kSet = reinterpret_cast<XrActionSet>(0x5001);
const XrPath kLeft = 10, kRight = 11, kLeftStick = 20, kRightStick = 21, kLeftStickY = 22, kLeftTrigger = 23,
             kLeftTouch = 24, kRightTouch = 25, kTouch = 30;

float g_headYaw = 0;  // degrees, positive = right
float g_realX = 0, g_realY = 0;
int g_spaces = 0;
XrAction g_nextAction = XR_NULL_HANDLE;  // handle for the game's next action; the layer's own get fresh ones
XrAction g_clickAction = XR_NULL_HANDLE, g_hapticAction = XR_NULL_HANDLE;  // created by the layer (gesture)
bool g_clickL = false, g_clickR = false;                                   // thumbstick clicks
int g_haptics = 0;                                                         // xrApplyHapticFeedback calls
XrDuration g_hapticNs = 0;
uint32_t g_suggestCount = 0, g_attachCount = 0, g_syncCount = 0;
bool g_rejectExtended = false;  // runtime rejects more bindings than the game's 8

XrResult XRAPI_CALL Fake_CreateAction(XrActionSet, const XrActionCreateInfo* ci, XrAction* a) {
    static uintptr_t next = 0x6000;
    if (g_nextAction != XR_NULL_HANDLE) {
        *a = g_nextAction;
        g_nextAction = XR_NULL_HANDLE;
        return XR_SUCCESS;
    }
    *a = reinterpret_cast<XrAction>(++next);
    (ci->actionType == XR_ACTION_TYPE_BOOLEAN_INPUT ? g_clickAction : g_hapticAction) = *a;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_CreateActionSet(XrInstance, const XrActionSetCreateInfo*, XrActionSet* s) {
    *s = reinterpret_cast<XrActionSet>(0x5002);
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_Attach(XrSession, const XrSessionActionSetsAttachInfo* info) {
    g_attachCount = info->countActionSets;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_Sync(XrSession, const XrActionsSyncInfo* info) {
    g_syncCount = info->countActiveActionSets;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_Haptic(XrSession, const XrHapticActionInfo* info, const XrHapticBaseHeader* h) {
    if (info->action == g_hapticAction) {
        ++g_haptics;
        g_hapticNs = reinterpret_cast<const XrHapticVibration*>(h)->duration;
    }
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_DestroyActionSet(XrActionSet) {
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_GetBool(XrSession, const XrActionStateGetInfo* info, XrActionStateBoolean* st) {
    st->currentState = XR_FALSE;
    if (!st) return XR_ERROR_VALIDATION_FAILURE;
    if (info && info->action == g_clickAction) st->currentState = (info->subactionPath == kLeft ? g_clickL : g_clickR);
    st->changedSinceLastSync = XR_FALSE;
    st->isActive = XR_TRUE;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_GetCurrentProfile(XrSession, XrPath, XrInteractionProfileState* st) {
    st->interactionProfile = kTouch;
    return XR_SUCCESS;
}

XrResult XRAPI_CALL Fake_CreateInstance(const XrInstanceCreateInfo*, const XrApiLayerCreateInfo*, XrInstance* out) {
    *out = kInstance;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_DestroyInstance(XrInstance) {
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_CreateSession(XrInstance, const XrSessionCreateInfo*, XrSession* s) {
    *s = kSession;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_DestroySession(XrSession) {
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_Suggest(XrInstance, const XrInteractionProfileSuggestedBinding* sb) {
    if (!sb) return XR_ERROR_VALIDATION_FAILURE;
    if (g_rejectExtended && sb->countSuggestedBindings > 8) return XR_ERROR_PATH_UNSUPPORTED;
    g_suggestCount = sb->countSuggestedBindings;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_DestroyAction(XrAction) {
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_GetVec2(XrSession, const XrActionStateGetInfo*, XrActionStateVector2f* st) {
    if (!st) return XR_ERROR_VALIDATION_FAILURE;
    st->currentState = {g_realX, g_realY};
    st->isActive = XR_TRUE;
    st->changedSinceLastSync = XR_FALSE;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_GetFloat(XrSession, const XrActionStateGetInfo*, XrActionStateFloat* st) {
    if (!st) return XR_ERROR_VALIDATION_FAILURE;
    st->currentState = 0;
    st->isActive = XR_TRUE;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_WaitFrame(XrSession, const XrFrameWaitInfo*, XrFrameState* fs) {
    if (!fs) return XR_ERROR_VALIDATION_FAILURE;
    static XrTime t = 1000000000;
    t += 11111111;  // 90 Hz
    fs->predictedDisplayTime = t;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_PathToString(XrInstance, XrPath p, uint32_t cap, uint32_t* len, char* buf) {
    const char* s = p == kLeftStick    ? "/user/hand/left/input/thumbstick"
                    : p == kRightStick ? "/user/hand/right/input/thumbstick"
                    : p == kLeftStickY ? "/user/hand/left/input/thumbstick/y"
                    : p == kTouch      ? "/interaction_profiles/oculus/touch_controller"
                    : p == kLeftTouch  ? "/user/hand/left/input/thumbstick/touch"
                    : p == kRightTouch ? "/user/hand/right/input/thumbstick/touch"
                                       : "/user/hand/left/input/trigger/value";
    *len = static_cast<uint32_t>(strlen(s) + 1);
    if (cap >= *len) memcpy(buf, s, *len);
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_StringToPath(XrInstance, const char* s, XrPath* p) {
    *p = strcmp(s, "/user/hand/left") == 0 ? kLeft : strcmp(s, "/user/hand/right") == 0 ? kRight : 100;
    return XR_SUCCESS;
}
std::map<XrSpace, int> g_spaceType;  // reference space type, -1 = action space
XrResult XRAPI_CALL Fake_CreateRefSpace(XrSession, const XrReferenceSpaceCreateInfo* ci, XrSpace* sp) {
    *sp = reinterpret_cast<XrSpace>(static_cast<uintptr_t>(0x4000 + ++g_spaces));
    g_spaceType[*sp] = ci->referenceSpaceType;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_CreateActionSpace(XrSession, const XrActionSpaceCreateInfo*, XrSpace* sp) {
    *sp = reinterpret_cast<XrSpace>(static_cast<uintptr_t>(0x4000 + ++g_spaces));
    g_spaceType[*sp] = -1;
    return XR_SUCCESS;
}
// The head (VIEW) is rotated by g_headYaw, STAGE by g_stageYaw; all spaces coincide at the origin.
float g_stageYaw = 0;
XrResult XRAPI_CALL Fake_LocateSpace(XrSpace s, XrSpace, XrTime, XrSpaceLocation* loc) {
    if (!loc) return XR_ERROR_VALIDATION_FAILURE;
    float half = g_spaceType[s] == XR_REFERENCE_SPACE_TYPE_VIEW    ? -g_headYaw * 3.14159265f / 360.0f
                 : g_spaceType[s] == XR_REFERENCE_SPACE_TYPE_STAGE ? g_stageYaw * 3.14159265f / 360.0f
                                                                   : 0.0f;
    loc->locationFlags = XR_SPACE_LOCATION_ORIENTATION_VALID_BIT | XR_SPACE_LOCATION_POSITION_VALID_BIT;
    loc->pose.orientation = {0, sinf(half), 0, cosf(half)};
    loc->pose.position = {0, 0, 0};
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_LocateViews(XrSession, const XrViewLocateInfo*, XrViewState* vs, uint32_t cap, uint32_t* n,
                                     XrView* views) {
    if (!vs || !n) return XR_ERROR_VALIDATION_FAILURE;
    vs->viewStateFlags = XR_VIEW_STATE_POSITION_VALID_BIT | XR_VIEW_STATE_ORIENTATION_VALID_BIT;
    *n = 2;
    for (uint32_t i = 0; views && i < 2 && i < cap; ++i)
        views[i].pose = {{0, 0, 0, 1}, {0, 0, 0}};
    return XR_SUCCESS;
}
XrVector3f g_submitted{}, g_quad{}, g_cyl{};  // poses as they reach the runtime
uint32_t g_endLayers = 0;
XrResult XRAPI_CALL Fake_EndFrame(XrSession, const XrFrameEndInfo* fi) {
    if (!fi) return XR_ERROR_VALIDATION_FAILURE;
    g_endLayers = fi->layerCount;
    for (uint32_t i = 0; fi->layers && i < fi->layerCount; ++i) {
        const XrCompositionLayerBaseHeader* l = fi->layers[i];
        if (l->type == XR_TYPE_COMPOSITION_LAYER_PROJECTION)
            g_submitted = reinterpret_cast<const XrCompositionLayerProjection*>(l)->views[0].pose.position;
        else if (l->type == XR_TYPE_COMPOSITION_LAYER_QUAD)
            g_quad = reinterpret_cast<const XrCompositionLayerQuad*>(l)->pose.position;
        else if (l->type == XR_TYPE_COMPOSITION_LAYER_CYLINDER_KHR)
            g_cyl = reinterpret_cast<const XrCompositionLayerCylinderKHR*>(l)->pose.position;
    }
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_DestroySpace(XrSpace) {
    return XR_SUCCESS;
}

XrResult XRAPI_CALL Fake_Gipa(XrInstance, const char* name, PFN_xrVoidFunction* fn) {
    struct E {
        const char* n;
        PFN_xrVoidFunction f;
    };
    static const E table[] = {
        {"xrDestroyInstance", (PFN_xrVoidFunction)Fake_DestroyInstance},
        {"xrCreateSession", (PFN_xrVoidFunction)Fake_CreateSession},
        {"xrDestroySession", (PFN_xrVoidFunction)Fake_DestroySession},
        {"xrSuggestInteractionProfileBindings", (PFN_xrVoidFunction)Fake_Suggest},
        {"xrCreateAction", (PFN_xrVoidFunction)Fake_CreateAction},
        {"xrDestroyAction", (PFN_xrVoidFunction)Fake_DestroyAction},
        {"xrDestroyActionSet", (PFN_xrVoidFunction)Fake_DestroyActionSet},
        {"xrGetCurrentInteractionProfile", (PFN_xrVoidFunction)Fake_GetCurrentProfile},
        {"xrGetActionStateBoolean", (PFN_xrVoidFunction)Fake_GetBool},
        {"xrGetActionStateVector2f", (PFN_xrVoidFunction)Fake_GetVec2},
        {"xrGetActionStateFloat", (PFN_xrVoidFunction)Fake_GetFloat},
        {"xrWaitFrame", (PFN_xrVoidFunction)Fake_WaitFrame},
        {"xrPathToString", (PFN_xrVoidFunction)Fake_PathToString},
        {"xrStringToPath", (PFN_xrVoidFunction)Fake_StringToPath},
        {"xrCreateReferenceSpace", (PFN_xrVoidFunction)Fake_CreateRefSpace},
        {"xrLocateSpace", (PFN_xrVoidFunction)Fake_LocateSpace},
        {"xrDestroySpace", (PFN_xrVoidFunction)Fake_DestroySpace},
        {"xrCreateActionSpace", (PFN_xrVoidFunction)Fake_CreateActionSpace},
        {"xrLocateViews", (PFN_xrVoidFunction)Fake_LocateViews},
        {"xrEndFrame", (PFN_xrVoidFunction)Fake_EndFrame},
        {"xrCreateActionSet", (PFN_xrVoidFunction)Fake_CreateActionSet},
        {"xrAttachSessionActionSets", (PFN_xrVoidFunction)Fake_Attach},
        {"xrSyncActions", (PFN_xrVoidFunction)Fake_Sync},
        {"xrApplyHapticFeedback", (PFN_xrVoidFunction)Fake_Haptic},
    };
    for (const E& e : table)
        if (strcmp(name, e.n) == 0) {
            *fn = e.f;
            return XR_SUCCESS;
        }
    *fn = nullptr;
    return XR_ERROR_FUNCTION_UNSUPPORTED;
}

KatShm* g_shm = nullptr;
uint32_t g_pubFlags = kKatFlagTouch | kKatFlagGesture;
uint32_t g_pubHand = 0;
int32_t g_pubSign = 1;
float g_pubTrim = 0, g_pubRelTau = 0;

void Publish(float x, float y, float yaw, uint32_t heading, uint32_t recenter = 0, float deadband = 0,
             uint32_t output = 0, float speed = 0) {
    g_shm->seq++;
    g_shm->magic = kKatShmMagic;
    g_shm->version = kKatShmVersion;
    g_shm->connected = 1;
    g_shm->tick_ms = GetTickCount64();
    g_shm->x = x;
    g_shm->y = y;
    g_shm->kat_yaw = yaw;
    g_shm->trim_tau = g_pubTrim;
    g_shm->heading_mode = heading;
    g_shm->hand = g_pubHand;
    g_shm->recenter = recenter;
    g_shm->yaw_sign = g_pubSign;
    g_shm->rel_deadband = deadband;
    g_shm->rel_tau = g_pubRelTau;
    g_shm->flags = g_pubFlags;
    g_shm->output_mode = output;
    g_shm->move_speed = speed;
    g_shm->seq++;
}

template <typename T>
T Get(PFN_xrGetInstanceProcAddr gipa, const char* name) {
    PFN_xrVoidFunction f = nullptr;
    gipa(kInstance, name, &f);
    return reinterpret_cast<T>(f);
}

}  // namespace

int main(int argc, char** argv) {
    setvbuf(stdout, nullptr, _IONBF, 0);  // keep the output up to a crash
    const char* dllPath = argc > 1 ? argv[1] : "bin\\XR_APILAYER_KATBRIDGE_walk.dll";
    HMODULE dll = LoadLibraryA(dllPath);
    Check(dll != nullptr, "DLL loads");
    if (!dll) return 1;
    auto negotiate = reinterpret_cast<PFN_xrNegotiateLoaderApiLayerInterface>(
        GetProcAddress(dll, "xrNegotiateLoaderApiLayerInterface"));
    Check(negotiate != nullptr, "xrNegotiateLoaderApiLayerInterface exported");
    if (!negotiate) return 1;

    XrNegotiateLoaderInfo li{XR_LOADER_INTERFACE_STRUCT_LOADER_INFO,
                             XR_LOADER_INFO_STRUCT_VERSION,
                             sizeof(li),
                             1,
                             1,
                             XR_MAKE_VERSION(1, 0, 0),
                             XR_CURRENT_API_VERSION};
    XrNegotiateApiLayerRequest req{XR_LOADER_INTERFACE_STRUCT_API_LAYER_REQUEST, XR_API_LAYER_INFO_STRUCT_VERSION,
                                   sizeof(req)};
    Check(negotiate(&li, "XR_APILAYER_KATBRIDGE_walk", &req) == XR_SUCCESS, "Negotiation");
    Check(negotiate(&li, "XR_APILAYER_other", &req) != XR_SUCCESS, "Foreign layer name rejected");

    // Create the shared memory like bridge.py
    HANDLE map = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, sizeof(KatShm), KAT_SHM_NAME);
    g_shm = static_cast<KatShm*>(MapViewOfFile(map, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(KatShm)));

    XrApiLayerNextInfo next{XR_LOADER_INTERFACE_STRUCT_API_LAYER_NEXT_INFO, XR_API_LAYER_NEXT_INFO_STRUCT_VERSION,
                            sizeof(next)};
    strcpy_s(next.layerName, "XR_APILAYER_KATBRIDGE_walk");
    next.nextGetInstanceProcAddr = Fake_Gipa;
    next.nextCreateApiLayerInstance = Fake_CreateInstance;
    XrApiLayerCreateInfo lci{XR_LOADER_INTERFACE_STRUCT_API_LAYER_CREATE_INFO, XR_API_LAYER_CREATE_INFO_STRUCT_VERSION,
                             sizeof(lci)};
    lci.nextInfo = &next;
    XrInstanceCreateInfo ici{XR_TYPE_INSTANCE_CREATE_INFO};
    strcpy_s(ici.applicationInfo.applicationName, "LayerTest");
    XrInstance inst = XR_NULL_HANDLE;
    Check(req.createApiLayerInstance(&ici, &lci, &inst) == XR_SUCCESS && inst == kInstance, "Instance created");

    auto gipa = req.getInstanceProcAddr;
    auto suggest = Get<PFN_xrSuggestInteractionProfileBindings>(gipa, "xrSuggestInteractionProfileBindings");
    auto createSession = Get<PFN_xrCreateSession>(gipa, "xrCreateSession");
    auto waitFrame = Get<PFN_xrWaitFrame>(gipa, "xrWaitFrame");
    auto getVec2 = Get<PFN_xrGetActionStateVector2f>(gipa, "xrGetActionStateVector2f");
    auto getFloat = Get<PFN_xrGetActionStateFloat>(gipa, "xrGetActionStateFloat");
    auto getBool = Get<PFN_xrGetActionStateBoolean>(gipa, "xrGetActionStateBoolean");
    auto destroyInstance = Get<PFN_xrDestroyInstance>(gipa, "xrDestroyInstance");
    auto createAction = Get<PFN_xrCreateAction>(gipa, "xrCreateAction");
    auto destroyActionSet = Get<PFN_xrDestroyActionSet>(gipa, "xrDestroyActionSet");
    Check(getVec2 != Fake_GetVec2 && waitFrame != Fake_WaitFrame, "Hooks are returned");

    const XrAction created[] = {kMove, kTurn, kMoveY, kTrig, kStickTouch};
    for (XrAction a : created) {
        XrActionCreateInfo aci{XR_TYPE_ACTION_CREATE_INFO};
        XrAction out;
        g_nextAction = a;
        createAction(kSet, &aci, &out);
    }
    XrActionSuggestedBinding b[] = {{kMove, kLeftStick},       {kMove, kRightStick},      {kTurn, kRightStick},
                                    {kMoveY, kLeftStickY},     {kTrig, kLeftTrigger},     {kTrig, kLeftStickY},
                                    {kStickTouch, kLeftTouch}, {kStickTouch, kRightTouch}};
    XrInteractionProfileSuggestedBinding sb{XR_TYPE_INTERACTION_PROFILE_SUGGESTED_BINDING};
    sb.interactionProfile = kTouch;
    sb.countSuggestedBindings = 8;
    sb.suggestedBindings = b;
    suggest(inst, &sb);

    XrSession session;
    XrSessionCreateInfo sci{XR_TYPE_SESSION_CREATE_INFO};
    createSession(inst, &sci, &session);

    XrFrameState fs{XR_TYPE_FRAME_STATE};
    XrActionStateVector2f st{XR_TYPE_ACTION_STATE_VECTOR2F};
    XrActionStateGetInfo left{XR_TYPE_ACTION_STATE_GET_INFO, nullptr, kMove, kLeft};
    XrActionStateGetInfo right{XR_TYPE_ACTION_STATE_GET_INFO, nullptr, kMove, kRight};
    XrActionStateGetInfo turn{XR_TYPE_ACTION_STATE_GET_INFO, nullptr, kTurn, XR_NULL_PATH};

    // 1. Head mode: vector unchanged on the left stick, not on the right
    Publish(0.2f, 0.7f, 0, 0);
    waitFrame(session, nullptr, &fs);
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0.2f) && Near(st.currentState.y, 0.7f), "Head mode: left stick = KAT vector");
    getVec2(session, &right, &st);
    Check(Near(st.currentState.x, 0) && Near(st.currentState.y, 0), "Right stick (subaction) unchanged");
    getVec2(session, &turn, &st);
    Check(Near(st.currentState.x, 0) && Near(st.currentState.y, 0), "Turn action unchanged");

    // 1b. changedSinceLastSync only on a real change, thumb-on-stick while walking
    getVec2(session, &left, &st);
    Check(st.changedSinceLastSync == XR_TRUE, "First injected value: changed");
    waitFrame(session, nullptr, &fs);
    getVec2(session, &left, &st);
    Check(st.changedSinceLastSync == XR_FALSE, "Same value in the next frame: not changed");
    XrActionStateBoolean bst{XR_TYPE_ACTION_STATE_BOOLEAN};
    XrActionStateGetInfo touchL{XR_TYPE_ACTION_STATE_GET_INFO, nullptr, kStickTouch, kLeft};
    XrActionStateGetInfo touchR{XR_TYPE_ACTION_STATE_GET_INFO, nullptr, kStickTouch, kRight};
    getBool(session, &touchL, &bst);
    Check(bst.currentState == XR_TRUE, "Walking: left thumbstick/touch reported");
    getBool(session, &touchR, &bst);
    Check(bst.currentState == XR_FALSE, "Right thumbstick/touch unchanged");

    // 2. Real stick + KAT: sum, clamped to length 1
    g_realX = 0;
    g_realY = 0.9f;
    getVec2(session, &left, &st);
    Check(Near(sqrtf(st.currentState.x * st.currentState.x + st.currentState.y * st.currentState.y), 1.0f),
          "Sum with real stick clamped to length 1");
    g_realY = 0;

    // 3. Float action on thumbstick/y
    XrActionStateFloat fst{XR_TYPE_ACTION_STATE_FLOAT};
    XrActionStateGetInfo yInfo{XR_TYPE_ACTION_STATE_GET_INFO, nullptr, kMoveY, XR_NULL_PATH};
    getFloat(session, &yInfo, &fst);
    Check(Near(fst.currentState, 0.7f), "Float action thumbstick/y gets y");
    XrActionStateGetInfo trigInfo{XR_TYPE_ACTION_STATE_GET_INFO, nullptr, kTrig, XR_NULL_PATH};
    getFloat(session, &trigInfo, &fst);
    Check(Near(fst.currentState, 0), "Action on trigger + thumbstick/y stays unchanged (no trigger while walking)");

    // 3b. Gesture: both thumbstick clicks held 1 s turn walking off (2 short pulses) and on (1 long pulse)
    Check(g_suggestCount == 12, "Gesture bindings appended to the game's");
    g_rejectExtended = true;
    Check(suggest(inst, &sb) == XR_SUCCESS && g_suggestCount == 8, "Rejected gesture bindings: game's passed alone");
    getVec2(session, &left, &st);
    Check(Near(st.currentState.y, 0.7f), "Rejected gesture bindings: game's bindings still known");
    g_rejectExtended = false;
    suggest(inst, &sb);
    auto attach = Get<PFN_xrAttachSessionActionSets>(gipa, "xrAttachSessionActionSets");
    auto sync = Get<PFN_xrSyncActions>(gipa, "xrSyncActions");
    XrSessionActionSetsAttachInfo atti{XR_TYPE_SESSION_ACTION_SETS_ATTACH_INFO, nullptr, 1, &kSet};
    attach(session, &atti);
    Check(g_attachCount == 2, "Layer action set attached with the game's");
    XrActiveActionSet active{kSet, XR_NULL_PATH};
    XrActionsSyncInfo syi{XR_TYPE_ACTIONS_SYNC_INFO, nullptr, 1, &active};
    auto frames = [&](int n) {
        for (int i = 0; i < n; ++i) {
            Publish(0.2f, 0.7f, 0, 0);
            waitFrame(session, nullptr, &fs);
            sync(session, &syi);
        }
        getVec2(session, &left, &st);
    };
    frames(1);
    Check(g_syncCount == 2, "Layer action set synced with the game's");
    g_clickL = true;
    frames(100);
    Check(Near(st.currentState.y, 0.7f) && g_haptics == 0, "One click held: walking stays on");
    g_clickR = true;
    frames(80);
    Check(Near(st.currentState.y, 0.7f), "Both clicks held under 1 s: still walking");
    frames(20);
    Check(Near(st.currentState.x, 0) && Near(st.currentState.y, 0), "Both clicks held 1 s: walking off");
    Check(g_haptics == 2 && g_hapticNs == 100000000, "Off: first short pulse on both hands");
    frames(100);
    Check(Near(st.currentState.y, 0) && g_haptics == 4, "Off: second pulse, no new toggle while still held");
    getBool(session, &touchL, &bst);
    Check(bst.currentState == XR_FALSE, "Off: no thumbstick/touch");
    g_clickL = g_clickR = false;
    frames(5);
    g_clickL = g_clickR = true;
    frames(95);
    Check(Near(st.currentState.y, 0.7f) && g_haptics == 6 && g_hapticNs == 300000000,
          "Held again: walking on, one long pulse");
    g_clickL = g_clickR = false;
    frames(2);
    g_clickL = g_clickR = true;
    frames(95);
    Check(Near(st.currentState.y, 0), "Third hold: off again");
    g_pubFlags = kKatFlagTouch;
    frames(100);
    Check(Near(st.currentState.y, 0.7f), "Gesture disabled in the bridge: walking on, holding does nothing");
    g_clickL = g_clickR = false;
    g_pubFlags = kKatFlagTouch | kKatFlagGesture;
    frames(1);

    // 4. Body mode: first value aligns, body 30 degrees right of the head -> vector 30 degrees right
    g_headYaw = 50;
    Publish(0, 1, 100, 1);
    waitFrame(session, nullptr, &fs);
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0) && Near(st.currentState.y, 1), "Body mode: aligned on the first value");
    Publish(0, 1, 130, 1);
    waitFrame(session, nullptr, &fs);
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0.5f) && Near(st.currentState.y, 0.866f), "Body +30 degrees -> vector to the right");
    g_headYaw = 80;  // head follows the body
    waitFrame(session, nullptr, &fs);
    Publish(0, 1, 130, 1);
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0) && Near(st.currentState.y, 1), "Head and body aligned -> straight ahead");
    g_headYaw = 0;  // recenter: now head 0 = body 130
    Publish(0, 1, 130, 1, 1);
    waitFrame(session, nullptr, &fs);
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0) && Near(st.currentState.y, 1), "Recenter realigns");

    // 5. Deadband: 4 degrees of hip sway barely steer, 30 degrees fully (alignment still: head 0 = KAT 130)
    Publish(0, 1, 134, 1, 1, 6.0f);
    waitFrame(session, nullptr, &fs);
    getVec2(session, &left, &st);
    Check(fabsf(st.currentState.x) < 0.01f && st.currentState.y > 0.99f,
          "Deadband: 4 degrees of hip sway almost no effect");
    Publish(0, 1, 160, 1, 1, 6.0f);
    waitFrame(session, nullptr, &fs);
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0.5f) && Near(st.currentState.y, 0.866f), "Deadband: 30 degrees take full effect");

    // 6. Stale data (bridge stutters/quit): add nothing, alignment survives a short gap
    g_shm->tick_ms -= 5000;
    waitFrame(session, nullptr, &fs);
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0) && Near(st.currentState.y, 0), "Stale data is ignored");
    Publish(0, 1, 160, 1, 1, 6.0f);
    waitFrame(session, nullptr, &fs);
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0.5f), "Alignment survives a short data gap");

    // 6b. Right stick: hand = 1 moves the walking to the right subaction
    g_pubHand = 1;
    Publish(0.2f, 0.7f, 0, 0);
    waitFrame(session, nullptr, &fs);
    getVec2(session, &right, &st);
    Check(Near(st.currentState.x, 0.2f) && Near(st.currentState.y, 0.7f), "hand = 1: right stick = KAT vector");
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0) && Near(st.currentState.y, 0), "hand = 1: left stick unchanged");
    g_pubHand = 0;

    // 6c. Direction smoothing: a 30 degree jump arrives slowly (rel_tau 0.3 s), fully after a few seconds
    g_headYaw = 0;
    g_pubRelTau = 0.3f;
    Publish(0, 1, 0, 1, 2);  // recenter: head 0 = KAT 0
    waitFrame(session, nullptr, &fs);
    Publish(0, 1, 30, 1, 2);
    waitFrame(session, nullptr, &fs);
    getVec2(session, &left, &st);
    float expect = sinf(30.0f * (1.0f - expf(-0.011111f / 0.3f)) * 3.14159265f / 180.0f);
    Check(fabsf(st.currentState.x - expect) < 0.003f, "Smoothing: first frame turns only a little");
    for (int i = 0; i < 400; ++i) {
        Publish(0, 1, 30, 1, 2);
        waitFrame(session, nullptr, &fs);
    }
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0.5f), "Smoothing: full angle after a few seconds");
    g_pubRelTau = 0;

    // 6d. Trim: while walking, the body-to-head offset follows the head (trim 1 s), so rel 30 decays to 30/e
    g_pubTrim = 1.0f;
    Publish(0, 1, 0, 1, 3);
    waitFrame(session, nullptr, &fs);
    for (int i = 0; i < 90; ++i) {
        Publish(0, 1, 30, 1, 3);
        waitFrame(session, nullptr, &fs);
    }
    getVec2(session, &left, &st);
    float trimmed = 30.0f * expf(-90 * 0.011111f);
    Check(fabsf(st.currentState.x - sinf(trimmed * 3.14159265f / 180.0f)) < 0.01f,
          "Trim: offset follows while walking");
    Publish(0, 0.2f, 0, 1, 4);  // recenter; standing still (|v| < 0.3): no trimming
    waitFrame(session, nullptr, &fs);
    for (int i = 0; i < 90; ++i) {
        Publish(0, 0.2f, 30, 1, 4);
        waitFrame(session, nullptr, &fs);
    }
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0.1f), "Trim: no trimming while standing");
    g_pubTrim = 0;

    // 6e. Automatic yaw sign: head turns right while KAT yaw decreases -> sign -1, also across the 180 degree seam
    g_pubSign = 0;
    g_headYaw = 0;
    Publish(0, 1, 0, 1, 5);
    waitFrame(session, nullptr, &fs);
    for (int i = 1; i <= 150; ++i) {
        g_headYaw = WrapTest(2.0f * i);
        Publish(0, 1, WrapTest(-2.0f * i), 1, 5);
        waitFrame(session, nullptr, &fs);
    }
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0) && Near(st.currentState.y, 1), "Auto sign: inverted KAT yaw detected");
    g_headYaw = WrapTest(2.0f * 150 + 20);
    Publish(0, 1, WrapTest(-2.0f * 150 - 20), 1, 5);
    waitFrame(session, nullptr, &fs);
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0) && Near(st.currentState.y, 1), "Auto sign: turning together stays straight");
    g_pubSign = -1;  // forced inverted: KAT yaw -30 = body 30 degrees right
    g_headYaw = 0;
    Publish(0, 1, 0, 1, 6);
    waitFrame(session, nullptr, &fs);
    Publish(0, 1, -30, 1, 6);
    waitFrame(session, nullptr, &fs);
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0.5f) && Near(st.currentState.y, 0.866f), "yaw_sign -1: KAT yaw inverted");
    g_pubSign = 1;
    Publish(0, 1, 160, 1, 1, 6.0f);
    waitFrame(session, nullptr, &fs);

    // 7. xrDestroyActionSet forgets the actions (handles may be reused)
    destroyActionSet(kSet);
    Publish(0, 1, 160, 1, 1, 6.0f);
    waitFrame(session, nullptr, &fs);
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0) && Near(st.currentState.y, 0), "No injection after xrDestroyActionSet");

    // 8. Play-space mode: 1 s at full speed 2 m/s straight ahead (head 0 degrees = -Z)
    auto createRefSpace = Get<PFN_xrCreateReferenceSpace>(gipa, "xrCreateReferenceSpace");
    auto createActionSpace = Get<PFN_xrCreateActionSpace>(gipa, "xrCreateActionSpace");
    auto locateSpace = Get<PFN_xrLocateSpace>(gipa, "xrLocateSpace");
    auto locateViews = Get<PFN_xrLocateViews>(gipa, "xrLocateViews");
    auto endFrame = Get<PFN_xrEndFrame>(gipa, "xrEndFrame");
    XrReferenceSpaceCreateInfo rci{XR_TYPE_REFERENCE_SPACE_CREATE_INFO};
    rci.referenceSpaceType = XR_REFERENCE_SPACE_TYPE_LOCAL;
    rci.poseInReferenceSpace.orientation.w = 1;
    XrSpace appLocal, appGrip;
    createRefSpace(session, &rci, &appLocal);
    XrActionSpaceCreateInfo asci{XR_TYPE_ACTION_SPACE_CREATE_INFO};
    createActionSpace(session, &asci, &appGrip);

    g_headYaw = 0;
    for (int i = 0; i < 91; ++i) {
        Publish(0, 1, 0, 0, 1, 0, 1, 2.0f);
        waitFrame(session, nullptr, &fs);
    }
    XrSpaceLocation loc{XR_TYPE_SPACE_LOCATION};
    locateSpace(appGrip, appLocal, fs.predictedDisplayTime, &loc);
    Check(loc.pose.position.z < -1.9f && loc.pose.position.z > -2.1f && fabsf(loc.pose.position.x) < 0.01f,
          "Play space: controller shifted ~2 m forward (-Z) after 1 s");
    float tz = loc.pose.position.z;
    getVec2(session, &left, &st);
    Check(Near(st.currentState.x, 0) && Near(st.currentState.y, 0), "Play space: thumbstick untouched");
    locateSpace(appLocal, appGrip, fs.predictedDisplayTime, &loc);
    Check(Near(loc.pose.position.z, -tz), "Play space: world relative to controller shifted the opposite way");

    XrViewLocateInfo vli{XR_TYPE_VIEW_LOCATE_INFO};
    vli.space = appLocal;
    vli.displayTime = fs.predictedDisplayTime;
    XrViewState vs{XR_TYPE_VIEW_STATE};
    XrView xv[2] = {{XR_TYPE_VIEW}, {XR_TYPE_VIEW}};
    uint32_t nv = 0;
    locateViews(session, &vli, &vs, 2, &nv, xv);
    Check(Near(xv[0].pose.position.z, tz) && Near(xv[1].pose.position.z, tz), "Play space: eyes shifted");

    XrCompositionLayerProjectionView pv[2] = {{XR_TYPE_COMPOSITION_LAYER_PROJECTION_VIEW},
                                              {XR_TYPE_COMPOSITION_LAYER_PROJECTION_VIEW}};
    pv[0].pose = xv[0].pose;
    pv[1].pose = xv[1].pose;
    XrCompositionLayerProjection proj{XR_TYPE_COMPOSITION_LAYER_PROJECTION};
    proj.space = appLocal;
    proj.viewCount = 2;
    proj.views = pv;
    XrCompositionLayerQuad quad{XR_TYPE_COMPOSITION_LAYER_QUAD};
    quad.space = appLocal;
    quad.pose = {{0, 0, 0, 1}, {0.5f, 1, tz}};
    XrCompositionLayerCylinderKHR cyl{XR_TYPE_COMPOSITION_LAYER_CYLINDER_KHR};
    cyl.space = appLocal;
    cyl.pose = {{0, 0, 0, 1}, {0, 2, tz - 1}};
    XrCompositionLayerQuad headQuad{XR_TYPE_COMPOSITION_LAYER_QUAD};  // head-locked (VIEW space): untouched
    XrSpace appView;
    rci.referenceSpaceType = XR_REFERENCE_SPACE_TYPE_VIEW;
    createRefSpace(session, &rci, &appView);
    headQuad.space = appView;
    headQuad.pose = {{0, 0, 0, 1}, {0, 0, -1}};
    const XrCompositionLayerBaseHeader* lp[] = {reinterpret_cast<XrCompositionLayerBaseHeader*>(&proj),
                                                reinterpret_cast<XrCompositionLayerBaseHeader*>(&quad),
                                                reinterpret_cast<XrCompositionLayerBaseHeader*>(&cyl)};
    XrFrameEndInfo fei{XR_TYPE_FRAME_END_INFO};
    fei.displayTime = fs.predictedDisplayTime;
    fei.layerCount = 3;
    fei.layers = lp;
    endFrame(session, &fei);
    Check(Near(g_submitted.z, 0) && Near(pv[0].pose.position.z, tz),
          "Play space: submitted pose shifted back, game input unchanged");
    Check(Near(g_quad.z, 0) && Near(g_quad.x, 0.5f) && Near(g_quad.y, 1) && Near(g_cyl.z, -1) && Near(g_cyl.y, 2),
          "Play space: quad and cylinder layers shifted back");
    const XrCompositionLayerBaseHeader* lh[] = {reinterpret_cast<XrCompositionLayerBaseHeader*>(&headQuad)};
    fei.layerCount = 1;
    fei.layers = lh;
    endFrame(session, &fei);
    Check(Near(g_quad.z, -1) && g_endLayers == 1, "Play space: head-locked layer untouched");
    XrSpaceLocation hl{XR_TYPE_SPACE_LOCATION};
    locateSpace(appView, appGrip, fs.predictedDisplayTime, &hl);
    Check(Near(hl.pose.position.z, 0), "Play space: head relative to controller not shifted");

    g_headYaw = 90;  // look right and walk -> +X
    for (int i = 0; i < 45; ++i) {
        Publish(0, 1, 0, 0, 1, 0, 1, 2.0f);
        waitFrame(session, nullptr, &fs);
    }
    locateSpace(appGrip, appLocal, fs.predictedDisplayTime, &loc);
    Check(loc.pose.position.x > 0.9f && loc.pose.position.x < 1.1f && Near(loc.pose.position.z, tz),
          "Play space: looking right -> movement to +X");
    float tx = loc.pose.position.x;
    g_stageYaw = 90;  // the layer's STAGE space turned by 90 degrees against the game's LOCAL space
    locateSpace(appGrip, appLocal, fs.predictedDisplayTime, &loc);
    Check(Near(loc.pose.position.x, tz) && Near(loc.pose.position.z, -tx), "Play space: offset rotated into LOCAL");
    g_stageYaw = 0;

    // 9. Null arguments and runtime errors pass through untouched
    Check(getVec2(session, &left, nullptr) != XR_SUCCESS && getVec2(session, nullptr, &st) == XR_SUCCESS,
          "Null arguments: xrGetActionStateVector2f");
    Check(getFloat(session, &yInfo, nullptr) != XR_SUCCESS && getFloat(session, nullptr, &fst) == XR_SUCCESS,
          "Null arguments: xrGetActionStateFloat");
    Check(getBool(session, nullptr, &bst) == XR_SUCCESS, "Null arguments: xrGetActionStateBoolean");
    Check(waitFrame(session, nullptr, nullptr) != XR_SUCCESS, "Null arguments: xrWaitFrame");
    Check(locateSpace(appGrip, appLocal, fs.predictedDisplayTime, nullptr) != XR_SUCCESS,
          "Null arguments: xrLocateSpace");
    Check(locateViews(session, nullptr, &vs, 2, &nv, xv) == XR_SUCCESS &&
              locateViews(session, &vli, nullptr, 2, &nv, xv) != XR_SUCCESS &&
              locateViews(session, &vli, &vs, 2, nullptr, xv) != XR_SUCCESS &&
              locateViews(session, &vli, &vs, 0, &nv, nullptr) == XR_SUCCESS,
          "Null arguments: xrLocateViews");
    Check(endFrame(session, nullptr) != XR_SUCCESS, "Null arguments: xrEndFrame");
    fei.layerCount = 0;
    fei.layers = nullptr;
    Check(endFrame(session, &fei) == XR_SUCCESS && g_endLayers == 0, "No layers: xrEndFrame passes through");
    Check(suggest(inst, nullptr) != XR_SUCCESS, "Null arguments: xrSuggestInteractionProfileBindings");

    destroyInstance(inst);
    printf("%s\n", failures ? "FAILED" : "ALL OK");
    return failures ? 1 : 0;
}
