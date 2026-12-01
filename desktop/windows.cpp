#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <winsock2.h>
#include <windows.h>
#include <bcrypt.h>
#include <shlobj.h>
#include <winhttp.h>
#include <wrl.h>
#include <WebView2.h>

#include <array>
#include <cstdio>
#include <filesystem>
#include <string>

namespace {
using Microsoft::WRL::Callback;
using Microsoft::WRL::ComPtr;
namespace fs = std::filesystem;

std::wstring hex(const BYTE *bytes, size_t length) {
    constexpr wchar_t digits[] = L"0123456789abcdef";
    std::wstring text;
    text.reserve(length * 2);
    for (size_t i = 0; i < length; ++i) {
        text.push_back(digits[bytes[i] >> 4]);
        text.push_back(digits[bytes[i] & 15]);
    }
    return text;
}

std::wstring random_hex(ULONG length) {
    std::array<BYTE, 32> bytes{};
    if (length > bytes.size() || BCryptGenRandom(nullptr, bytes.data(), length, BCRYPT_USE_SYSTEM_PREFERRED_RNG) < 0) return {};
    auto text = hex(bytes.data(), length);
    SecureZeroMemory(bytes.data(), bytes.size());
    return text;
}

std::string ascii_hex(const std::wstring &hexadecimal) {
    std::string text;
    text.reserve(hexadecimal.size());
    for (wchar_t digit : hexadecimal) text.push_back(static_cast<char>(digit));
    return text;
}

std::string proof_for(const std::wstring &key, const std::wstring &challenge) {
    BCRYPT_ALG_HANDLE algorithm = nullptr;
    if (BCryptOpenAlgorithmProvider(&algorithm, BCRYPT_SHA256_ALGORITHM, nullptr, BCRYPT_ALG_HANDLE_HMAC_FLAG) < 0) return {};
    BCRYPT_HASH_HANDLE hash = nullptr;
    auto secret = ascii_hex(key);
    auto message = "overwatch-desktop/v1/" + ascii_hex(challenge);
    std::array<BYTE, 32> digest{};
    bool ok = BCryptCreateHash(algorithm, &hash, nullptr, 0, reinterpret_cast<PUCHAR>(secret.data()),
                               static_cast<ULONG>(secret.size()), 0) >= 0 &&
              BCryptHashData(hash, reinterpret_cast<PUCHAR>(message.data()), static_cast<ULONG>(message.size()), 0) >= 0 &&
              BCryptFinishHash(hash, digest.data(), static_cast<ULONG>(digest.size()), 0) >= 0;
    if (hash) BCryptDestroyHash(hash);
    BCryptCloseAlgorithmProvider(algorithm, 0);
    SecureZeroMemory(secret.data(), secret.size());
    if (!ok) return {};
    return "{\"proof\":\"" + ascii_hex(hex(digest.data(), digest.size())) + "\"}";
}

struct HttpHandle {
    HINTERNET value;
    ~HttpHandle() { if (value) WinHttpCloseHandle(value); }
};

bool verify_service(USHORT port, const std::wstring &challenge, const std::string &expected) {
    HttpHandle session{WinHttpOpen(L"Overwatch", WINHTTP_ACCESS_TYPE_NO_PROXY, nullptr, nullptr, 0)};
    if (!session.value || !WinHttpSetTimeouts(session.value, 400, 400, 400, 400)) return false;
    HttpHandle connection{WinHttpConnect(session.value, L"127.0.0.1", port, 0)};
    if (!connection.value) return false;
    auto path = L"/api/v1/desktop-proof?challenge=" + challenge;
    HttpHandle request{WinHttpOpenRequest(connection.value, L"GET", path.c_str(), nullptr, nullptr, nullptr, 0)};
    DWORD policy = WINHTTP_OPTION_REDIRECT_POLICY_NEVER;
    if (!request.value || !WinHttpSetOption(request.value, WINHTTP_OPTION_REDIRECT_POLICY, &policy, sizeof(policy)) ||
        !WinHttpSendRequest(request.value, nullptr, 0, nullptr, 0, 0, 0) ||
        !WinHttpReceiveResponse(request.value, nullptr)) return false;
    DWORD status = 0, size = sizeof(status);
    if (!WinHttpQueryHeaders(request.value, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                             nullptr, &status, &size, nullptr) || status != 200) return false;
    std::string body;
    std::array<char, 128> buffer{};
    DWORD read = 0;
    do {
        if (!WinHttpReadData(request.value, buffer.data(), static_cast<DWORD>(buffer.size()), &read) ||
            body.size() + read > expected.size()) return false;
        body.append(buffer.data(), read);
    } while (read);
    return body == expected;
}

USHORT loopback_port() {
    WSADATA winsock{};
    if (WSAStartup(MAKEWORD(2, 2), &winsock) != 0) return 0;
    SOCKET listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    int length = sizeof(address);
    USHORT port = 0;
    if (listener != INVALID_SOCKET) {
        if (bind(listener, reinterpret_cast<sockaddr *>(&address), length) == 0 &&
            getsockname(listener, reinterpret_cast<sockaddr *>(&address), &length) == 0) port = ntohs(address.sin_port);
        closesocket(listener);
    }
    WSACleanup();
    return port;
}

fs::path known_folder(REFKNOWNFOLDERID id) {
    PWSTR value = nullptr;
    if (FAILED(SHGetKnownFolderPath(id, 0, nullptr, &value))) return {};
    fs::path path(value);
    CoTaskMemFree(value);
    return path;
}

void clear_webview_overrides() {
    LPWCH environment = GetEnvironmentStringsW();
    if (!environment) return;
    for (const wchar_t *entry = environment; *entry; entry += wcslen(entry) + 1) {
        if (_wcsnicmp(entry, L"WEBVIEW2_", 9) != 0) continue;
        const wchar_t *equals = wcschr(entry, L'=');
        if (equals) SetEnvironmentVariableW(std::wstring(entry, equals).c_str(), nullptr);
    }
    FreeEnvironmentStringsW(environment);
}

class Desktop {
public:
    HWND window = nullptr;
    bool smoke = false;
    int status = 1;

    void start() {
        auto powershell = known_folder(FOLDERID_ProgramFiles) / L"PowerShell/7/pwsh.exe";
        std::array<wchar_t, 32768> buffer{};
        DWORD length = GetModuleFileNameW(nullptr, buffer.data(), static_cast<DWORD>(buffer.size()));
        if (!length || length >= buffer.size()) return fail(L"Could not locate Overwatch.");
        fs::path project = fs::path(buffer.data()).parent_path();
        if (project.filename() == L".build") project = project.parent_path();
        auto launcher = project / L"overwatch.ps1";
        if (!fs::is_regular_file(launcher) || !fs::is_regular_file(powershell)) {
            return fail(L"Install PowerShell 7 x64 and keep Overwatch.exe beside the extracted application files.");
        }
        length = GetEnvironmentVariableW(L"OVERWATCH_STATE", buffer.data(), static_cast<DWORD>(buffer.size()));
        if (length >= buffer.size()) return fail(L"The state directory path is too long.");
        fs::path state = length ? fs::path(buffer.data()) : known_folder(FOLDERID_LocalAppData) / L"Overwatch";
        if (!state.is_absolute()) return fail(L"Set an absolute path for the Overwatch state directory.");
        profile = state / L"desktop-webview";
        auto suffix = random_hex(16);
        key = random_hex(32);
        challenge = random_hex(32);
        port = loopback_port();
        if (key.empty() || suffix.empty() || challenge.empty() || !port) return fail(L"Could not create the private session.");
        expected = proof_for(key, challenge);
        if (expected.empty()) return fail(L"Could not prepare dashboard authentication.");
        origin = L"http://127.0.0.1:" + std::to_wstring(port) + L"/";
        auto event_name = L"Local\\Overwatch-" + suffix;
        stop = CreateEventW(nullptr, TRUE, FALSE, event_name.c_str());
        if (!stop || GetLastError() == ERROR_ALREADY_EXISTS) return fail(L"Could not create the private stop event.");
        auto cmd = L"\"" + powershell.wstring() + L"\" -NoLogo -NoProfile -NonInteractive -File \"" +
                   launcher.wstring() + L"\" desktop-session";
        STARTUPINFOW startup{};
        startup.cb = sizeof(startup);
        PROCESS_INFORMATION process{};
        bool launched = SetEnvironmentVariableW(L"OVERWATCH_DESKTOP_KEY", key.c_str()) &&
                        SetEnvironmentVariableW(L"OVERWATCH_DESKTOP_STOP_EVENT", event_name.c_str()) &&
                        SetEnvironmentVariableW(L"OVERWATCH_DESKTOP_PARENT", std::to_wstring(GetCurrentProcessId()).c_str()) &&
                        SetEnvironmentVariableW(L"OVERWATCH_PORT", std::to_wstring(port).c_str()) &&
                        SetEnvironmentVariableW(L"OVERWATCH_STATE", state.c_str()) &&
                        CreateProcessW(powershell.c_str(), cmd.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW,
                                       nullptr, project.c_str(), &startup, &process);
        SetEnvironmentVariableW(L"OVERWATCH_DESKTOP_KEY", nullptr);
        SetEnvironmentVariableW(L"OVERWATCH_DESKTOP_STOP_EVENT", nullptr);
        SetEnvironmentVariableW(L"OVERWATCH_DESKTOP_PARENT", nullptr);
        if (!launched) return fail(L"Could not launch the private Overwatch service.");
        backend = process.hProcess;
        CloseHandle(process.hThread);
        deadline = GetTickCount64() + 35000;
        if (!SetTimer(window, 1, 150, nullptr)) fail(L"Could not monitor the private session.");
    }

    void tick() {
        if (WaitForSingleObject(backend, 0) != WAIT_TIMEOUT) return fail(L"The Overwatch service stopped. Close and reopen Overwatch.");
        if (!ready && GetTickCount64() >= deadline) return fail(L"The command center did not start. Check the private state directory and WebView2 Runtime.");
        if (!opening && verify_service(port, challenge, expected)) {
            opening = true;
            open_view();
        } else if (unlocked && !ready && !checking) {
            checking = true;
            std::wstring script = L"(() => {if (document.querySelector('#workspace')?.hidden !== false ||"
                L" document.querySelector('#connection')?.textContent !== 'Connected' ||"
                L" document.documentElement.dataset.dashboardAccess !== 'read-only') return false;";
            if (smoke) {
                script += L"if (document.activeElement.id !== 'dashboard-destination') return false;"
                    L" const url = location.href; const skip = document.querySelector('#skip-to-filters'); skip.focus(); skip.click();"
                    L" return document.activeElement.id === 'view-filters' && location.href === url;";
            } else {
                script += L"return true;";
            }
            script += L"})()";
            HRESULT result = web->ExecuteScript(
                script.c_str(),
                Callback<ICoreWebView2ExecuteScriptCompletedHandler>([this](HRESULT code, PCWSTR value) {
                    checking = false;
                    if (window && SUCCEEDED(code) && value && wcscmp(value, L"true") == 0) {
                        ready = true;
                        status = 0;
                        if (smoke) DestroyWindow(window);
                        else if (GetFocus() == window) focus_dashboard();
                    }
                    return S_OK;
                }).Get());
            if (FAILED(result)) fail(L"Could not inspect the embedded dashboard.");
        }
    }

    void focus_dashboard() {
        if (ready && !failed && !smoke) controller->MoveFocus(COREWEBVIEW2_MOVE_FOCUS_REASON_PROGRAMMATIC);
    }

    void resize() {
        if (!controller) return;
        RECT bounds{};
        GetClientRect(window, &bounds);
        controller->put_Bounds(bounds);
    }

    void paint() {
        PAINTSTRUCT paint{};
        HDC dc = BeginPaint(window, &paint);
        RECT bounds{};
        GetClientRect(window, &bounds);
        SetBkMode(dc, TRANSPARENT);
        SetTextColor(dc, GetSysColor(COLOR_WINDOWTEXT));
        SelectObject(dc, GetStockObject(DEFAULT_GUI_FONT));
        InflateRect(&bounds, -24, -24);
        DrawTextW(dc, message, -1, &bounds, DT_WORDBREAK | DT_NOPREFIX);
        EndPaint(window, &paint);
    }

    void close() {
        if (controller) controller->Close();
        web.Reset();
        controller.Reset();
        if (stop) SetEvent(stop);
        if (smoke && status == 0) {
            wait_for_browser_exit();
        }
        if (environment_with_exit) {
            environment_with_exit->remove_BrowserProcessExited(browser_exit_token);
            environment_with_exit.Reset();
        }
        if (backend) {
            WaitForSingleObject(backend, 12000);
            CloseHandle(backend);
        }
        if (stop) CloseHandle(stop);
        SecureZeroMemory(key.data(), key.size() * sizeof(wchar_t));
    }

    void fail(const wchar_t *text) {
        if (!window || failed) return;
        failed = true;
        status = 1;
        KillTimer(window, 1);
        if (stop) SetEvent(stop);
        if (controller) controller->put_IsVisible(FALSE);
        message = text;
        InvalidateRect(window, nullptr, TRUE);
        if (smoke) {
            fwprintf(stderr, L"%ls\n", text);
            DestroyWindow(window);
        }
    }

private:
    HANDLE stop = nullptr, backend = nullptr;
    USHORT port = 0;
    ULONGLONG deadline = 0;
    bool failed = false, opening = false, unlocked = false, ready = false, checking = false;
    fs::path profile;
    std::wstring origin, key, challenge;
    std::string expected;
    const wchar_t *message = L"Starting the local workstation…";
    ComPtr<ICoreWebView2Controller> controller;
    ComPtr<ICoreWebView2> web;
    ComPtr<ICoreWebView2Environment5> environment_with_exit;
    EventRegistrationToken browser_exit_token{};
    UINT32 browser_pid = 0;
    bool browser_exited = false;
    bool browser_exit_normal = false;

    bool watch_browser_exit(ICoreWebView2Environment *environment) {
        ComPtr<ICoreWebView2Environment5> events;
        if (FAILED(environment->QueryInterface(IID_PPV_ARGS(&events)))) return false;
        auto exited = Callback<ICoreWebView2BrowserProcessExitedEventHandler>(
            [this](ICoreWebView2Environment *, ICoreWebView2BrowserProcessExitedEventArgs *args) {
                UINT32 exited_pid = 0;
                if (!args || !browser_pid || FAILED(args->get_BrowserProcessId(&exited_pid)) || exited_pid != browser_pid) {
                    return S_OK;
                }
                COREWEBVIEW2_BROWSER_PROCESS_EXIT_KIND kind{};
                browser_exit_normal = SUCCEEDED(args->get_BrowserProcessExitKind(&kind)) &&
                                      kind == COREWEBVIEW2_BROWSER_PROCESS_EXIT_KIND_NORMAL;
                browser_exited = true;
                return S_OK;
            });
        if (FAILED(events->add_BrowserProcessExited(exited.Get(), &browser_exit_token))) return false;
        environment_with_exit = events;
        return true;
    }

    void wait_for_browser_exit() {
        const ULONGLONG shutdown_deadline = GetTickCount64() + 15000;
        while (!browser_exited) {
            const ULONGLONG now = GetTickCount64();
            if (now >= shutdown_deadline) break;
            const DWORD remaining = static_cast<DWORD>(shutdown_deadline - now);
            if (MsgWaitForMultipleObjectsEx(0, nullptr, remaining, QS_ALLINPUT, MWMO_INPUTAVAILABLE) != WAIT_OBJECT_0) break;
            MSG pending{};
            if (PeekMessageW(&pending, nullptr, 0, 0, PM_REMOVE) && pending.message != WM_QUIT) {
                TranslateMessage(&pending);
                DispatchMessageW(&pending);
            }
        }
        if (browser_exited && browser_exit_normal) {
            puts("WebView2 private profile released");
        } else {
            fputs("WebView2 did not confirm normal release of the private profile.\n", stderr);
            status = 1;
        }
    }

    void open_view() {
        auto completed = Callback<ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler>(
            [this](HRESULT code, ICoreWebView2Environment *environment) {
                if (!window || failed) return S_OK;
                ComPtr<ICoreWebView2Environment10> profiles;
                ComPtr<ICoreWebView2ControllerOptions> options;
                if (FAILED(code) || !environment || FAILED(environment->QueryInterface(IID_PPV_ARGS(&profiles))) ||
                    FAILED(profiles->CreateCoreWebView2ControllerOptions(&options)) ||
                    FAILED(options->put_IsInPrivateModeEnabled(TRUE))) {
                    fail(L"Install or update the Microsoft Edge WebView2 Runtime.");
                    return S_OK;
                }
                if (smoke && !watch_browser_exit(environment)) {
                    fail(L"Could not monitor WebView2 profile shutdown.");
                    return S_OK;
                }
                HRESULT created = profiles->CreateCoreWebView2ControllerWithOptions(window, options.Get(),
                    Callback<ICoreWebView2CreateCoreWebView2ControllerCompletedHandler>(
                        [this](HRESULT status_code, ICoreWebView2Controller *instance) {
                            if (!window || failed) return S_OK;
                            if (FAILED(status_code) || !instance) fail(L"Could not open the WebView2 window.");
                            else configure_view(instance);
                            return S_OK;
                        }).Get());
                if (FAILED(created)) fail(L"Could not create the private WebView2 profile.");
                return S_OK;
            });
        if (FAILED(CreateCoreWebView2EnvironmentWithOptions(nullptr, profile.c_str(), nullptr, completed.Get()))) {
            fail(L"Install or update the Microsoft Edge WebView2 Runtime.");
        }
    }

    void configure_view(ICoreWebView2Controller *instance) {
        controller = instance;
        ComPtr<ICoreWebView2Settings> settings;
        if (FAILED(controller->get_CoreWebView2(&web)) || FAILED(web->get_Settings(&settings)) ||
            FAILED(settings->put_AreDevToolsEnabled(FALSE)) || FAILED(settings->put_AreHostObjectsAllowed(FALSE)) ||
            FAILED(settings->put_IsWebMessageEnabled(FALSE)) || FAILED(settings->put_AreDefaultContextMenusEnabled(FALSE))) {
            return fail(L"Could not configure the embedded dashboard.");
        }
        EventRegistrationToken navigation{}, popup{}, frame{}, completed{}, process{};
        if (smoke && (FAILED(web->get_BrowserProcessId(&browser_pid)) || !browser_pid)) {
            return fail(L"Could not identify the private WebView2 browser process.");
        }
        auto restrict_url = Callback<ICoreWebView2NavigationStartingEventHandler>(
            [this](ICoreWebView2 *, ICoreWebView2NavigationStartingEventArgs *args) {
                LPWSTR uri = nullptr;
                bool allowed = SUCCEEDED(args->get_Uri(&uri)) && uri && origin == uri;
                CoTaskMemFree(uri);
                return args->put_Cancel(!allowed);
            });
        auto block_frame = Callback<ICoreWebView2NavigationStartingEventHandler>(
            [](ICoreWebView2 *, ICoreWebView2NavigationStartingEventArgs *args) { return args->put_Cancel(TRUE); });
        auto block_popup = Callback<ICoreWebView2NewWindowRequestedEventHandler>(
            [](ICoreWebView2 *, ICoreWebView2NewWindowRequestedEventArgs *args) { return args->put_Handled(TRUE); });
        auto loaded = Callback<ICoreWebView2NavigationCompletedEventHandler>(
            [this](ICoreWebView2 *, ICoreWebView2NavigationCompletedEventArgs *args) {
                if (window && !failed && !key.empty()) unlock(args);
                return S_OK;
            });
        auto lost = Callback<ICoreWebView2ProcessFailedEventHandler>(
            [this](ICoreWebView2 *, ICoreWebView2ProcessFailedEventArgs *) {
                fail(L"The dashboard renderer stopped. Close and reopen Overwatch.");
                return S_OK;
            });
        if (FAILED(web->add_NavigationStarting(restrict_url.Get(), &navigation)) ||
            FAILED(web->add_FrameNavigationStarting(block_frame.Get(), &frame)) ||
            FAILED(web->add_NewWindowRequested(block_popup.Get(), &popup)) ||
            FAILED(web->add_NavigationCompleted(loaded.Get(), &completed)) ||
            FAILED(web->add_ProcessFailed(lost.Get(), &process))) return fail(L"Could not restrict dashboard navigation.");
        resize();
        if (FAILED(web->Navigate(origin.c_str()))) fail(L"Could not open the dashboard.");
    }

    void unlock(ICoreWebView2NavigationCompletedEventArgs *args) {
        BOOL ok = FALSE;
        LPWSTR source = nullptr;
        bool allowed = SUCCEEDED(args->get_IsSuccess(&ok)) && ok && SUCCEEDED(web->get_Source(&source)) && source &&
                       origin == source && WaitForSingleObject(backend, 0) == WAIT_TIMEOUT;
        CoTaskMemFree(source);
        const auto nonce = random_hex(32);
        const auto proof = nonce.empty() ? std::string{} : proof_for(key, nonce);
        if (!allowed || proof.empty() || !verify_service(port, nonce, proof)) {
            return fail(L"Could not verify the loaded dashboard.");
        }
        std::wstring script = L"(() => {const field=document.querySelector('#key'),form=document.querySelector('#unlock');"
                              L"if(!field||!form)return false;field.value='" + key + L"';form.requestSubmit();return true;})()";
        SecureZeroMemory(key.data(), key.size() * sizeof(wchar_t));
        key.clear();
        HRESULT injected = web->ExecuteScript(script.c_str(), Callback<ICoreWebView2ExecuteScriptCompletedHandler>(
            [this](HRESULT code, PCWSTR value) {
                if (!window || failed) return S_OK;
                if (FAILED(code) || !value || wcscmp(value, L"true") != 0) fail(L"Could not unlock the command center.");
                else unlocked = true;
                return S_OK;
            }).Get());
        SecureZeroMemory(script.data(), script.size() * sizeof(wchar_t));
        if (FAILED(injected)) fail(L"Could not unlock the command center.");
    }
};

LRESULT CALLBACK window_proc(HWND window, UINT message, WPARAM wparam, LPARAM lparam) {
    if (message == WM_NCCREATE) {
        auto create = reinterpret_cast<CREATESTRUCTW *>(lparam);
        SetWindowLongPtrW(window, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(create->lpCreateParams));
    }
    auto app = reinterpret_cast<Desktop *>(GetWindowLongPtrW(window, GWLP_USERDATA));
    if (app) {
        switch (message) {
        case WM_SIZE: app->resize(); return 0;
        case WM_PAINT: app->paint(); return 0;
        case WM_TIMER: app->tick(); return 0;
        case WM_SETFOCUS: app->focus_dashboard(); return 0;
        case WM_DESTROY: app->window = nullptr; PostQuitMessage(0); return 0;
        }
    }
    return DefWindowProcW(window, message, wparam, lparam);
}
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE, PWSTR arguments, int show) {
    if (FAILED(CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED))) return 1;
    Desktop app;
    app.smoke = wcscmp(arguments, L"--smoke") == 0;
    clear_webview_overrides();
    WNDCLASSW type{};
    type.lpfnWndProc = window_proc;
    type.hInstance = instance;
    type.hCursor = LoadCursor(nullptr, IDC_ARROW);
    type.hbrBackground = GetSysColorBrush(COLOR_WINDOW);
    type.lpszClassName = L"OverwatchDesktop";
    if (RegisterClassW(&type)) {
        app.window = CreateWindowExW(0, type.lpszClassName, L"Overwatch", WS_OVERLAPPEDWINDOW,
                                     CW_USEDEFAULT, CW_USEDEFAULT, 1180, 800,
                                     nullptr, nullptr, instance, &app);
    }
    if (app.window) {
        ShowWindow(app.window, app.smoke ? SW_SHOWNOACTIVATE : show);
        try { app.start(); }
        catch (const fs::filesystem_error &) { app.fail(L"Could not read the Overwatch application or state directory."); }
        MSG message{};
        while (GetMessageW(&message, nullptr, 0, 0) > 0) {
            TranslateMessage(&message);
            DispatchMessageW(&message);
        }
    }
    app.close();
    CoUninitialize();
    return app.status;
}
