#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

static HANDLE stop_event;

static BOOL WINAPI console_stop(DWORD signal)
{
    if (signal != CTRL_C_EVENT && signal != CTRL_BREAK_EVENT) {
        return FALSE;
    }
    return SetEvent(stop_event);
}

static void report_error(const wchar_t *operation)
{
    DWORD error = GetLastError();
    fwprintf(stderr, L"Overwatch: %ls failed (Windows error %lu).\n", operation, error);
}

static HANDLE start_child(HANDLE job, const wchar_t *runtime, const wchar_t *arguments)
{
    size_t length = wcslen(runtime) + wcslen(arguments) + 4;
    wchar_t *command = calloc(length, sizeof(*command));
    if (!command) {
        fputws(L"Overwatch: could not allocate a child command line.\n", stderr);
        return NULL;
    }
    swprintf_s(command, length, L"\"%ls\" %ls", runtime, arguments);

    STARTUPINFOEXW startup = {0};
    PROCESS_INFORMATION child = {0};
    startup.StartupInfo.cb = sizeof(startup);
    startup.StartupInfo.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
    startup.StartupInfo.hStdOutput = GetStdHandle(STD_OUTPUT_HANDLE);
    startup.StartupInfo.hStdError = GetStdHandle(STD_ERROR_HANDLE);
    BOOL inherit_handles = startup.StartupInfo.hStdInput && startup.StartupInfo.hStdInput != INVALID_HANDLE_VALUE &&
                           startup.StartupInfo.hStdOutput && startup.StartupInfo.hStdOutput != INVALID_HANDLE_VALUE &&
                           startup.StartupInfo.hStdError && startup.StartupInfo.hStdError != INVALID_HANDLE_VALUE;
    if (inherit_handles) startup.StartupInfo.dwFlags = STARTF_USESTDHANDLES;

    SIZE_T capacity = 0;
    InitializeProcThreadAttributeList(NULL, 1, 0, &capacity);
    startup.lpAttributeList = malloc(capacity);
    if (!startup.lpAttributeList ||
        !InitializeProcThreadAttributeList(startup.lpAttributeList, 1, 0, &capacity)) {
        report_error(L"preparing Kujo process attributes");
        free(startup.lpAttributeList);
        free(command);
        return NULL;
    }

    // Attach at creation so closing the job also stops descendants.
    if (!UpdateProcThreadAttribute(startup.lpAttributeList, 0, PROC_THREAD_ATTRIBUTE_JOB_LIST,
                                   &job, sizeof(job), NULL, NULL) ||
        !CreateProcessW(runtime, command, NULL, NULL, inherit_handles,
                        EXTENDED_STARTUPINFO_PRESENT | CREATE_NO_WINDOW,
                        NULL, NULL, &startup.StartupInfo, &child)) {
        report_error(L"starting Kujo in the supervisor job");
    }
    DeleteProcThreadAttributeList(startup.lpAttributeList);
    free(startup.lpAttributeList);
    free(command);
    if (child.hThread) {
        CloseHandle(child.hThread);
    }
    return child.hProcess;
}

static BOOL stop_collector(HANDLE collector, const wchar_t *path)
{
    HANDLE signal = CreateFileW(path, GENERIC_WRITE, 0, NULL, CREATE_NEW,
                                FILE_ATTRIBUTE_NORMAL, NULL);
    if (signal == INVALID_HANDLE_VALUE) {
        report_error(L"signaling the collector");
        return FALSE;
    }
    CloseHandle(signal);
    DWORD exit_code = 1;
    BOOL stopped = WaitForSingleObject(collector, 10000) == WAIT_OBJECT_0 &&
                   GetExitCodeProcess(collector, &exit_code) && exit_code == 0;
    DeleteFileW(path);
    if (!stopped) {
        fputws(L"Overwatch: collector did not shut down cleanly.\n", stderr);
    }
    return stopped;
}

static HANDLE create_child_job(void)
{
    HANDLE job = CreateJobObjectW(NULL, NULL);
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits = {0};
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if (!job || !SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limits, sizeof(limits))) {
        report_error(L"creating the supervisor job");
        if (job) CloseHandle(job);
        return NULL;
    }
    return job;
}

static int run_sensor_task(const wchar_t *program, const wchar_t *arguments)
{
    HANDLE job = create_child_job();
    if (!job) return 1;
    HANDLE child = start_child(job, program, arguments);
    DWORD status = 1;
    if (child && WaitForSingleObject(child, INFINITE) == WAIT_OBJECT_0 && !GetExitCodeProcess(child, &status)) {
        status = 1;
    }
    CloseHandle(job);
    if (child) CloseHandle(child);
    return (int)status;
}

int wmain(int argc, wchar_t **argv)
{
    if (argc == 4 && wcscmp(argv[1], L"--sensor-task") == 0) {
        return run_sensor_task(argv[2], argv[3]);
    }
    if (argc != 5) {
        fputws(L"Run overwatch.ps1 start to start the Windows supervisor.\n", stderr);
        return 1;
    }
    wchar_t desktop_name[64];
    DWORD desktop_length = GetEnvironmentVariableW(L"OVERWATCH_DESKTOP_STOP_EVENT", desktop_name, ARRAYSIZE(desktop_name));
    BOOL desktop = desktop_length != 0;
    if (desktop_length >= ARRAYSIZE(desktop_name)) {
        fputws(L"Overwatch: invalid desktop stop event.\n", stderr);
        return 1;
    }
    stop_event = desktop ? OpenEventW(SYNCHRONIZE, FALSE, desktop_name) : CreateEventW(NULL, TRUE, FALSE, NULL);
    if (!stop_event || (!desktop && !SetConsoleCtrlHandler(console_stop, TRUE))) {
        report_error(L"initializing console shutdown");
        return 1;
    }
    HANDLE desktop_parent = NULL;
    if (desktop) {
        wchar_t parent_text[11];
        DWORD length = GetEnvironmentVariableW(L"OVERWATCH_DESKTOP_PARENT", parent_text, ARRAYSIZE(parent_text));
        if (length == 0 || length >= ARRAYSIZE(parent_text) || wcsspn(parent_text, L"0123456789") != length) {
            fputws(L"Overwatch: invalid desktop process ID.\n", stderr);
            return 1;
        }
        desktop_parent = OpenProcess(SYNCHRONIZE, FALSE, wcstoul(parent_text, NULL, 10));
        if (!desktop_parent ||
            !SetEnvironmentVariableW(L"OVERWATCH_DESKTOP_STOP_EVENT", NULL) ||
            !SetEnvironmentVariableW(L"OVERWATCH_DESKTOP_PARENT", NULL)) {
            report_error(L"connecting to the desktop host");
            return 1;
        }
    }
    HANDLE job = create_child_job();
    if (!job) return 1;

    int status = 1;
    wchar_t *external_stop = NULL;
    size_t external_length = 0;
    wchar_t *workstation_request = NULL;
    size_t workstation_length = 0;
    HANDLE dashboard = NULL;
    HANDLE collector = NULL;
    if (_wdupenv_s(&external_stop, &external_length, L"OVERWATCH_STOP_FILE") != 0 ||
        _wdupenv_s(&workstation_request, &workstation_length, L"OVERWATCH_WORKSTATION_REQUEST") != 0 ||
        (workstation_length > 1 && !SetEnvironmentVariableW(L"OVERWATCH_WORKSTATION_REQUEST", NULL)) ||
        !SetEnvironmentVariableW(L"OVERWATCH_STOP_FILE", argv[2])) {
        fputws(L"Overwatch: could not configure the collector stop file.\n", stderr);
        goto cleanup;
    }
    dashboard = start_child(job, argv[1], argv[3]);
    if (!dashboard) {
        goto cleanup;
    }
    if (desktop && !SetEnvironmentVariableW(L"OVERWATCH_DESKTOP_KEY", NULL)) {
        report_error(L"clearing the desktop key before starting the collector");
        goto cleanup;
    }
    collector = start_child(job, argv[1], argv[4]);
    if (!collector) {
        goto cleanup;
    }

    HANDLE watched[] = {stop_event, dashboard, collector, desktop_parent};
    for (;;) {
        DWORD wait_ms = external_length > 1 || workstation_length > 1 ? 200 : INFINITE;
        DWORD result = WaitForMultipleObjects(desktop ? 4 : 3, watched, FALSE, wait_ms);
        if (result == WAIT_OBJECT_0 ||
            (desktop && result == WAIT_OBJECT_0 + 3) ||
            (result == WAIT_TIMEOUT &&
             ((external_length > 1 && GetFileAttributesW(external_stop) != INVALID_FILE_ATTRIBUTES) ||
              (workstation_length > 1 && GetFileAttributesW(workstation_request) != INVALID_FILE_ATTRIBUTES)))) {
            status = stop_collector(collector, argv[2]) ? 0 : 1;
            break;
        }
        if (result == WAIT_OBJECT_0 + 1) {
            fputws(L"Overwatch: the dashboard exited. Stopping the collector.\n", stderr);
            stop_collector(collector, argv[2]);
            break;
        }
        if (result == WAIT_OBJECT_0 + 2) {
            fputws(L"Overwatch: the collector exited. Stopping the dashboard.\n", stderr);
            break;
        }
        if (result != WAIT_TIMEOUT) {
            report_error(L"waiting for the supervised processes");
            break;
        }
    }

cleanup:
    free(workstation_request);
    free(external_stop);
    CloseHandle(job);
    if (dashboard) {
        WaitForSingleObject(dashboard, 5000);
        CloseHandle(dashboard);
    }
    if (collector) {
        WaitForSingleObject(collector, 5000);
        CloseHandle(collector);
    }
    if (desktop) {
        CloseHandle(desktop_parent);
        CloseHandle(stop_event);
    }
    return status;
}
