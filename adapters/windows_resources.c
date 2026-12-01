#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00
#define PSAPI_VERSION 2

#include <windows.h>
#include <psapi.h>
#include <tlhelp32.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdio.h>

static uint64_t file_time(FILETIME value) {
    return ((uint64_t)value.dwHighDateTime << 32) | value.dwLowDateTime;
}

static void write_cpu(void) {
    FILETIME idle, kernel, user;
    /* GetSystemTimes only covers one processor group on multi-group hosts. */
    if (GetActiveProcessorGroupCount() != 1 || !GetSystemTimes(&idle, &kernel, &user)) return;
    uint64_t idle_ticks = file_time(idle);
    uint64_t kernel_ticks = file_time(kernel);
    if (kernel_ticks < idle_ticks) return;
    printf(",\"host_cpu_ticks\":[%" PRIu64 ",0,%" PRIu64 ",%" PRIu64 "]",
           file_time(user) / 10000, (kernel_ticks - idle_ticks) / 10000, idle_ticks / 10000);
}

static void write_memory(void) {
    MEMORYSTATUSEX memory = {0};
    memory.dwLength = sizeof(memory);
    if (GlobalMemoryStatusEx(&memory) && memory.ullTotalPhys > 0 &&
        memory.ullAvailPhys <= memory.ullTotalPhys) {
        printf(",\"host_memory_bytes\":%" PRIu64 ",\"host_memory_available_bytes\":%" PRIu64,
               (uint64_t)memory.ullTotalPhys, (uint64_t)memory.ullAvailPhys);
    }
}

static DWORD parent_process_id(void) {
    HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE) return 0;
    PROCESSENTRY32W entry = {0};
    entry.dwSize = sizeof(entry);
    DWORD self = GetCurrentProcessId();
    DWORD parent = 0;
    for (BOOL valid = Process32FirstW(snapshot, &entry); valid; valid = Process32NextW(snapshot, &entry)) {
        if (entry.th32ProcessID == self) {
            parent = entry.th32ParentProcessID;
            break;
        }
    }
    CloseHandle(snapshot);
    return parent;
}

static void write_collector(void) {
    DWORD parent = parent_process_id();
    if (!parent) return;
    HANDLE process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, parent);
    if (!process) return;

    FILETIME started, stopped, kernel, user, self_started, unused;
    DWORD exit_code;
    if (GetProcessTimes(process, &started, &stopped, &kernel, &user) &&
        GetProcessTimes(GetCurrentProcess(), &self_started, &unused, &unused, &unused) &&
        CompareFileTime(&started, &self_started) <= 0 &&
        GetExitCodeProcess(process, &exit_code) && exit_code == STILL_ACTIVE) {
        uint64_t kernel_ticks = file_time(kernel);
        uint64_t user_ticks = file_time(user);
        if (user_ticks <= INT64_MAX / 100 && kernel_ticks <= INT64_MAX / 100 - user_ticks) {
            printf(",\"collector_started\":%" PRIu64 ",\"collector_cpu_ns\":%" PRIu64,
                   file_time(started), (kernel_ticks + user_ticks) * 100);
        }
        PROCESS_MEMORY_COUNTERS memory = {0};
        memory.cb = sizeof(memory);
        if (GetProcessMemoryInfo(process, &memory, sizeof(memory))) {
            printf(",\"collector_resident_bytes\":%" PRIu64, (uint64_t)memory.WorkingSetSize);
        }
    }
    CloseHandle(process);
}

static void write_volume(void) {
    wchar_t path[32768];
    DWORD length = GetEnvironmentVariableW(L"OVERWATCH_RESOURCE_STATE", path, ARRAYSIZE(path));
    if (length < 3 || length >= ARRAYSIZE(path) || path[1] != L':' || path[2] != L'\\') return;
    wchar_t root[] = {path[0], L':', L'\\', L'\0'};
    if (GetDriveTypeW(root) == DRIVE_REMOTE) return;
    ULARGE_INTEGER available, total;
    if (GetDiskFreeSpaceExW(path, &available, &total, NULL) && available.QuadPart <= total.QuadPart) {
        printf(",\"volume_bytes\":%" PRIu64 ",\"volume_available_bytes\":%" PRIu64,
               (uint64_t)total.QuadPart, (uint64_t)available.QuadPart);
    }
}

bool write_windows_resources(void) {
    ULONGLONG ticks;
    if (!QueryUnbiasedInterruptTime(&ticks) || ticks == 0 || ticks > INT64_MAX / 100) return false;
    printf("{\"monotonic_ns\":%" PRIu64, (uint64_t)ticks * 100);
    write_cpu();
    write_memory();
    write_collector();
    write_volume();
    puts("}");
    return !ferror(stdout);
}
