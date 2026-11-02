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

bool Near(float a, float b) { return fabsf(a - b) < 1e-3f; }

XrInstance const kInstance = reinterpret_cast<XrInstance>(0x1001);
XrSession const kSession = reinterpret_cast<XrSession>(0x2001);
XrAction const kMove = reinterpret_cast<XrAction>(0x3001);    // left stick, subaction left/right
XrAction const kTurn = reinterpret_cast<XrAction>(0x3002);    // right stick
XrAction const kMoveY = reinterpret_cast<XrAction>(0x3003);   // left stick, y only
XrAction const kTrig = reinterpret_cast<XrAction>(0x3004);    // left trigger AND thumbstick/y (mixed)
XrAction const kStickTouch = reinterpret_cast<XrAction>(0x3005);  // thumbstick/touch of both hands
XrActionSet const kSet = reinterpret_cast<XrActionSet>(0x5001);
const XrPath kLeft = 10, kRight = 11, kLeftStick = 20, kRightStick = 21, kLeftStickY = 22, kLeftTrigger = 23,
             kLeftTouch = 24, kRightTouch = 25, kTouch = 30;

float g_headYaw = 0;   // degrees, positive = right
float g_realX = 0, g_realY = 0;
int g_spaces = 0;
XrAction g_nextAction = XR_NULL_HANDLE;

XrResult XRAPI_CALL Fake_CreateAction(XrActionSet, const XrActionCreateInfo*, XrAction* a) {
    *a = g_nextAction;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_DestroyActionSet(XrActionSet) { return XR_SUCCESS; }
XrResult XRAPI_CALL Fake_GetBool(XrSession, const XrActionStateGetInfo*, XrActionStateBoolean* st) {
    st->currentState = XR_FALSE;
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
XrResult XRAPI_CALL Fake_DestroyInstance(XrInstance) { return XR_SUCCESS; }
XrResult XRAPI_CALL Fake_CreateSession(XrInstance, const XrSessionCreateInfo*, XrSession* s) {
    *s = kSession;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_DestroySession(XrSession) { return XR_SUCCESS; }
XrResult XRAPI_CALL Fake_Suggest(XrInstance, const XrInteractionProfileSuggestedBinding*) { return XR_SUCCESS; }
XrResult XRAPI_CALL Fake_DestroyAction(XrAction) { return XR_SUCCESS; }
XrResult XRAPI_CALL Fake_GetVec2(XrSession, const XrActionStateGetInfo*, XrActionStateVector2f* st) {
    st->currentState = {g_realX, g_realY};
    st->isActive = XR_TRUE;
    st->changedSinceLastSync = XR_FALSE;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_GetFloat(XrSession, const XrActionStateGetInfo*, XrActionStateFloat* st) {
    st->currentState = 0;
    st->isActive = XR_TRUE;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_WaitFrame(XrSession, const XrFrameWaitInfo*, XrFrameState* fs) {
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
    *p = strcmp(s, "/user/hand/left") == 0 ? kLeft : kRight;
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
// The head (VIEW) is rotated by g_headYaw; all other spaces coincide at the origin.
XrResult XRAPI_CALL Fake_LocateSpace(XrSpace s, XrSpace, XrTime, XrSpaceLocation* loc) {
    float half = g_spaceType[s] == XR_REFERENCE_SPACE_TYPE_VIEW ? -g_headYaw * 3.14159265f / 360.0f : 0.0f;
    loc->locationFlags = XR_SPACE_LOCATION_ORIENTATION_VALID_BIT | XR_SPACE_LOCATION_POSITION_VALID_BIT;
    loc->pose.orientation = {0, sinf(half), 0, cosf(half)};
    loc->pose.position = {0, 0, 0};
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_LocateViews(XrSession, const XrViewLocateInfo*, XrViewState* vs, uint32_t cap, uint32_t* n,
                                     XrView* views) {
    vs->viewStateFlags = XR_VIEW_STATE_POSITION_VALID_BIT | XR_VIEW_STATE_ORIENTATION_VALID_BIT;
    *n = 2;
    for (uint32_t i = 0; i < 2 && i < cap; ++i) views[i].pose = {{0, 0, 0, 1}, {0, 0, 0}};
    return XR_SUCCESS;
}
XrVector3f g_submitted{};  // pose of the first projection view as it reaches the runtime
XrResult XRAPI_CALL Fake_EndFrame(XrSession, const XrFrameEndInfo* fi) {
    if (fi->layerCount > 0 && fi->layers[0]->type == XR_TYPE_COMPOSITION_LAYER_PROJECTION)
        g_submitted = reinterpret_cast<const XrCompositionLayerProjection*>(fi->layers[0])->views[0].pose.position;
    return XR_SUCCESS;
}
XrResult XRAPI_CALL Fake_DestroySpace(XrSpace) { return XR_SUCCESS; }

XrResult XRAPI_CALL Fake_Gipa(XrInstance, const char* name, PFN_xrVoidFunction* fn) {
    struct E { const char* n; PFN_xrVoidFunction f; };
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
    g_shm->trim_tau = 0;
    g_shm->heading_mode = heading;
    g_shm->hand = 0;
    g_shm->recenter = recenter;
    g_shm->yaw_sign = 1;
    g_shm->rel_deadband = deadband;
    g_shm->rel_tau = 0;
    g_shm->flags = kKatFlagTouch;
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
    const char* dllPath = argc > 1 ? argv[1] : "bin\\XR_APILAYER_KATBRIDGE_walk.dll";
    HMODULE dll = LoadLibraryA(dllPath);
    Check(dll != nullptr, "DLL loads");
    if (!dll) return 1;
    auto negotiate = reinterpret_cast<PFN_xrNegotiateLoaderApiLayerInterface>(
        GetProcAddress(dll, "xrNegotiateLoaderApiLayerInterface"));
    Check(negotiate != nullptr, "xrNegotiateLoaderApiLayerInterface exported");
    if (!negotiate) return 1;

    XrNegotiateLoaderInfo li{XR_LOADER_INTERFACE_STRUCT_LOADER_INFO, XR_LOADER_INFO_STRUCT_VERSION, sizeof(li),
                             1, 1, XR_MAKE_VERSION(1, 0, 0), XR_CURRENT_API_VERSION};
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
    XrActionSuggestedBinding b[] = {{kMove, kLeftStick},  {kMove, kRightStick},   {kTurn, kRightStick},
                                    {kMoveY, kLeftStickY}, {kTrig, kLeftTrigger}, {kTrig, kLeftStickY},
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
    Check(fabsf(st.currentState.x) < 0.01f && st.currentState.y > 0.99f, "Deadband: 4 degrees of hip sway almost no effect");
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
    const XrCompositionLayerBaseHeader* lp[] = {reinterpret_cast<XrCompositionLayerBaseHeader*>(&proj)};
    XrFrameEndInfo fei{XR_TYPE_FRAME_END_INFO};
    fei.displayTime = fs.predictedDisplayTime;
    fei.layerCount = 1;
    fei.layers = lp;
    endFrame(session, &fei);
    Check(Near(g_submitted.z, 0) && Near(pv[0].pose.position.z, tz),
          "Play space: submitted pose shifted back, game input unchanged");

    g_headYaw = 90;  // look right and walk -> +X
    for (int i = 0; i < 45; ++i) {
        Publish(0, 1, 0, 0, 1, 0, 1, 2.0f);
        waitFrame(session, nullptr, &fs);
    }
    locateSpace(appGrip, appLocal, fs.predictedDisplayTime, &loc);
    Check(loc.pose.position.x > 0.9f && loc.pose.position.x < 1.1f && Near(loc.pose.position.z, tz),
          "Play space: looking right -> movement to +X");

    destroyInstance(inst);
    printf("%s\n", failures ? "FAILED" : "ALL OK");
    return failures ? 1 : 0;
}
