// SPDX-License-Identifier: GPL-3.0-only
// Windows SDK probe. Reads Core Audio metadata without opening an audio stream.
#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <mmdeviceapi.h>
#include <audiopolicy.h>
#include <endpointvolume.h>
#include <wrl/client.h>
#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstdlib>

using Microsoft::WRL::ComPtr;

struct ProbeError { HRESULT result; const char *operation; };
static void check(HRESULT hr, const char *op) {
    if (FAILED(hr)) throw ProbeError{hr, op};
}

// A short local label allows comparing snapshots without publishing device paths.
static uint64_t endpoint_label(IMMDevice *endpoint) {
    LPWSTR id = nullptr;
    check(endpoint->GetId(&id), "GetId");
    uint64_t label = 14695981039346656037ull;
    for (auto p = id; *p; ++p) label = (label ^ *p) * 1099511628211ull;
    CoTaskMemFree(id);
    return label;
}

static bool snapshot(IMMDeviceEnumerator *enumerator, EDataFlow flow, DWORD target) {
    const char *direction = flow == eCapture ? "captura" : "reproducao";
    ComPtr<IMMDeviceCollection> devices;
    check(enumerator->EnumAudioEndpoints(flow, DEVICE_STATE_ACTIVE, &devices), "EnumAudioEndpoints");
    UINT count = 0;
    check(devices->GetCount(&count), "GetCount endpoints");
    if (count == 0) {
        std::printf("direcao=%s equipamento=ausente\n", direction);
        return false;
    }
    unsigned matched = 0, active = 0, shared = 0;
    for (UINT i = 0; i < count; ++i) {
        ComPtr<IMMDevice> device;
        check(devices->Item(i, &device), "Get endpoint");
        const auto label = endpoint_label(device.Get());
        ComPtr<IAudioMeterInformation> meter;
        check(device->Activate(__uuidof(IAudioMeterInformation), CLSCTX_ALL, nullptr,
                               reinterpret_cast<void **>(meter.GetAddressOf())), "Activate endpoint meter");
        float peak = 0.0f;
        check(meter->GetPeakValue(&peak), "GetPeakValue");
        std::printf("direcao=%s endpoint=%016llx pico_endpoint=%.3f\n", direction, label, peak);
        ComPtr<IAudioSessionManager2> manager;
        check(device->Activate(__uuidof(IAudioSessionManager2), CLSCTX_ALL, nullptr,
                               reinterpret_cast<void **>(manager.GetAddressOf())), "Activate session manager");
        ComPtr<IAudioSessionEnumerator> sessions;
        check(manager->GetSessionEnumerator(&sessions), "GetSessionEnumerator");
        int session_count = 0;
        check(sessions->GetCount(&session_count), "GetCount sessions");
        for (int j = 0; j < session_count; ++j) {
            ComPtr<IAudioSessionControl> control;
            check(sessions->GetSession(j, &control), "GetSession");
            ComPtr<IAudioSessionControl2> control2;
            check(control.As(&control2), "Query IAudioSessionControl2");
            DWORD owner = 0;
            HRESULT hr = control2->GetProcessId(&owner);
            check(hr, "GetProcessId");
            if (hr != S_OK) {
                ++shared;
                continue;
            }
            if (owner != target) continue;
            AudioSessionState state;
            check(control->GetState(&state), "GetState");
            ++matched;
            if (state == AudioSessionStateActive) ++active;
            const char *name = state == AudioSessionStateActive ? "ativa" :
                               state == AudioSessionStateInactive ? "inativa" : "expirada";
            std::printf("direcao=%s endpoint=%016llx pid=%lu sessao=%s\n", direction, label, owner, name);
        }
    }
    // A multi-process session cannot provide unambiguous per-process evidence.
    std::printf("direcao=%s endpoints=%u sessoes_pid=%u ativas_pid=%u multi_processo=%u\n",
                direction, count, matched, active, shared);
    return shared == 0;
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    char *end = nullptr;
    errno = 0;
    unsigned long target = std::strtoul(argv[1], &end, 10);
    if (!target || *end || errno == ERANGE) return 2;
    HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    if (FAILED(hr)) return 3;
    int status = 0;
    try {
        ComPtr<IMMDeviceEnumerator> enumerator;
        check(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL,
                               IID_PPV_ARGS(enumerator.GetAddressOf())), "CoCreateInstance");
        bool render = snapshot(enumerator.Get(), eRender, target);
        bool capture = snapshot(enumerator.Get(), eCapture, target);
        if (!render || !capture) status = 1;
    } catch (const ProbeError &e) {
        std::fprintf(stderr, "observacao=incompleta operacao=%s hresult=0x%08lx\n",
                     e.operation, static_cast<unsigned long>(e.result));
        status = 1;
    }
    CoUninitialize();
    return status;
}
