#define _DEFAULT_SOURCE

#include <ctype.h>
#include <errno.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/statvfs.h>
#include <time.h>
#include <unistd.h>

static bool multiply(uint64_t a, uint64_t b, uint64_t *value) {
    if (b != 0 && a > INT64_MAX / b) return false;
    *value = a * b;
    return true;
}

static bool parse_uint(const char *text, uint64_t *value) {
    if (!text || !isdigit((unsigned char)*text)) return false;
    char *end = NULL;
    errno = 0;
    unsigned long long number = strtoull(text, &end, 10);
    if (errno || *end || number > INT64_MAX) return false;
    *value = number;
    return true;
}

static void write_cpu(void) {
    FILE *file = fopen("/proc/stat", "r");
    if (!file) return;
    char line[512];
    bool read = fgets(line, sizeof(line), file) != NULL;
    fclose(file);
    if (!read || !strchr(line, '\n')) return;
    char *cursor = NULL;
    const char *kind = strtok_r(line, " \t\n", &cursor);
    if (!kind || strcmp(kind, "cpu") != 0) return;
    uint64_t ticks[8];
    for (size_t i = 0; i < sizeof(ticks) / sizeof(ticks[0]); i++) {
        if (!parse_uint(strtok_r(NULL, " \t\n", &cursor), &ticks[i]) || ticks[i] > UINT64_C(1000000000000000)) return;
    }
    uint64_t kernel = ticks[2] + ticks[5] + ticks[6];
    uint64_t idle = ticks[3] + ticks[4] + ticks[7];
    printf(",\"host_cpu_ticks\":[%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu64 "]", ticks[0], ticks[1], kernel, idle);
}

static void write_memory(void) {
    FILE *file = fopen("/proc/meminfo", "r");
    if (!file) return;
    char line[128];
    uint64_t total = 0;
    uint64_t available = 0;
    bool have_available = false;
    while (fgets(line, sizeof(line), file)) {
        char *cursor = NULL;
        const char *key = strtok_r(line, " \t\n", &cursor);
        if (!key || (strcmp(key, "MemTotal:") != 0 && strcmp(key, "MemAvailable:") != 0)) continue;
        uint64_t kb;
        if (!parse_uint(strtok_r(NULL, " \t\n", &cursor), &kb)) continue;
        const char *unit = strtok_r(NULL, " \t\n", &cursor);
        if (!unit || strcmp(unit, "kB") != 0) continue;
        if (strcmp(key, "MemTotal:") == 0) {
            multiply(kb, 1024, &total);
        } else {
            have_available = multiply(kb, 1024, &available);
        }
    }
    fclose(file);
    if (total > 0) {
        printf(",\"host_memory_bytes\":%" PRIu64, total);
        if (have_available && available <= total) printf(",\"host_memory_available_bytes\":%" PRIu64, available);
    }
}

static void write_collector(void) {
    char path[64];
    snprintf(path, sizeof(path), "/proc/%jd/stat", (intmax_t)getppid());
    FILE *file = fopen(path, "r");
    if (!file) return;
    char line[4096];
    size_t count = fread(line, 1, sizeof(line) - 1, file);
    bool complete = !ferror(file) && feof(file);
    fclose(file);
    if (!complete || count == 0) return;
    line[count] = 0;
    /* The command field can contain spaces and parentheses. */
    char *command_end = strrchr(line, ')');
    if (!command_end) return;
    char *cursor = NULL;
    char *field = strtok_r(command_end + 1, " \t\n", &cursor);
    uint64_t user = 0, system = 0, started = 0, resident_pages;
    for (int index = 3; index <= 24; index++) {
        if (!field ||
            (index == 14 && !parse_uint(field, &user)) ||
            (index == 15 && !parse_uint(field, &system)) ||
            (index == 22 && !parse_uint(field, &started)) ||
            (index == 24 && !parse_uint(field, &resident_pages))) return;
        field = strtok_r(NULL, " \t\n", &cursor);
    }
    long ticks_per_second = sysconf(_SC_CLK_TCK);
    if (ticks_per_second > 0 && ticks_per_second <= 1000000 && user <= INT64_MAX - system) {
        uint64_t ticks = user + system;
        uint64_t seconds = ticks / (uint64_t)ticks_per_second;
        uint64_t fraction = (ticks % (uint64_t)ticks_per_second) * 1000000000 / (uint64_t)ticks_per_second;
        uint64_t ns;
        if (multiply(seconds, 1000000000, &ns) && ns <= INT64_MAX - fraction) {
            printf(",\"collector_started\":%" PRIu64 ",\"collector_cpu_ns\":%" PRIu64, started, ns + fraction);
        }
    }
    long page_size = sysconf(_SC_PAGESIZE);
    uint64_t resident;
    if (page_size > 0 && multiply(resident_pages, (uint64_t)page_size, &resident)) {
        printf(",\"collector_resident_bytes\":%" PRIu64, resident);
    }
}

static void write_volume(void) {
    const char *path = getenv("OVERWATCH_RESOURCE_STATE");
    struct statvfs volume;
    uint64_t total, available;
    if (path && path[0] == '/' && statvfs(path, &volume) == 0 && volume.f_frsize > 0 &&
        multiply(volume.f_blocks, volume.f_frsize, &total) &&
        multiply(volume.f_bavail, volume.f_frsize, &available) && available <= total) {
        printf(",\"volume_bytes\":%" PRIu64 ",\"volume_available_bytes\":%" PRIu64, total, available);
    }
}

bool write_linux_resources(void) {
    struct timespec now;
    uint64_t ns;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0 || now.tv_sec < 0 ||
        !multiply((uint64_t)now.tv_sec, 1000000000, &ns) || ns > INT64_MAX - (uint64_t)now.tv_nsec) return false;
    printf("{\"monotonic_ns\":%" PRIu64, ns + (uint64_t)now.tv_nsec);
    write_cpu();
    write_memory();
    write_collector();
    write_volume();
    puts("}");
    return !ferror(stdout);
}
