#define _DEFAULT_SOURCE

#include "linux_network.h"
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <ifaddrs.h>
#include <inttypes.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

bool write_linux_resources(void);

enum { max_interfaces = 32, max_addresses = 8 };

struct address {
    int family;
    char text[INET6_ADDRSTRLEN];
    int prefix;
};

struct interface {
    char name[IF_NAMESIZE];
    unsigned int flags;
    size_t address_count;
    bool has_ip;
    struct address addresses[max_addresses];
};

struct inventory {
    struct interface interfaces[max_interfaces];
    size_t count;
    bool interface_truncated;
    bool address_truncated;
};

bool valid_linux_interface_name(const char *name) {
    size_t length = strlen(name);
    return length > 0 && length < IF_NAMESIZE && length <= 15 &&
        strspn(name, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-") == length &&
        strcmp(name, ".") != 0 && strcmp(name, "..") != 0;
}

static const void *ip_bytes(const struct sockaddr *address, int family) {
    if (!address || address->sa_family != family) return NULL;
    if (family == AF_INET) return &((const struct sockaddr_in *)address)->sin_addr;
    return &((const struct sockaddr_in6 *)address)->sin6_addr;
}

static int prefix_length(const struct sockaddr *mask, int family) {
    const unsigned char *bytes = ip_bytes(mask, family);
    if (!bytes) return -1;
    int length = family == AF_INET ? 4 : 16;
    int prefix = 0;
    bool zero = false;
    for (int i = 0; i < length; i++) {
        for (unsigned int bit = 128; bit; bit >>= 1) {
            if ((bytes[i] & bit) == 0) zero = true;
            else if (zero) return -1;
            else prefix++;
        }
    }
    return prefix;
}

static struct interface *find_interface(struct inventory *inventory, const char *name) {
    for (size_t i = 0; i < inventory->count; i++) {
        if (strcmp(inventory->interfaces[i].name, name) == 0) return &inventory->interfaces[i];
    }
    return NULL;
}

static bool read_inventory(struct inventory *inventory, const char *selected) {
    struct ifaddrs *list = NULL;
    if (getifaddrs(&list) != 0) return false;
    for (const struct ifaddrs *entry = list; entry; entry = entry->ifa_next) {
        const char *name = entry->ifa_name;
        if (!name || !valid_linux_interface_name(name) || (entry->ifa_flags & IFF_LOOPBACK) ||
            (selected && strcmp(name, selected) != 0)) continue;
        struct interface *interface = find_interface(inventory, name);
        if (!interface) {
            if (inventory->count == max_interfaces) {
                inventory->interface_truncated = true;
                continue;
            }
            interface = &inventory->interfaces[inventory->count++];
            memcpy(interface->name, name, strlen(name) + 1);
        }
        interface->flags |= entry->ifa_flags;
        if (!entry->ifa_addr) continue;
        int family = entry->ifa_addr->sa_family;
        if (family != AF_INET && family != AF_INET6) continue;
        interface->has_ip = true;
        struct address candidate = {.family = family, .prefix = prefix_length(entry->ifa_netmask, family)};
        if (!inet_ntop(family, ip_bytes(entry->ifa_addr, family), candidate.text, sizeof(candidate.text))) {
            inventory->address_truncated = true;
            continue;
        }
        bool duplicate = false;
        for (size_t i = 0; i < interface->address_count; i++) {
            const struct address *prior = &interface->addresses[i];
            if (prior->family == family && prior->prefix == candidate.prefix && strcmp(prior->text, candidate.text) == 0) {
                duplicate = true;
                break;
            }
        }
        if (duplicate) continue;
        if (interface->address_count == max_addresses) inventory->address_truncated = true;
        else interface->addresses[interface->address_count++] = candidate;
    }
    freeifaddrs(list);
    return true;
}

static bool read_counter(const char *name, const char *counter, uint64_t *value) {
    char path[96];
    int length = snprintf(path, sizeof(path), "/sys/class/net/%s/statistics/%s", name, counter);
    if (length < 0 || (size_t)length >= sizeof(path)) return false;
    FILE *file = fopen(path, "r");
    if (!file) return false;
    char line[32];
    bool read = fgets(line, sizeof(line), file) != NULL;
    fclose(file);
    if (!read || !isdigit((unsigned char)line[0])) return false;
    char *end = NULL;
    errno = 0;
    unsigned long long parsed = strtoull(line, &end, 10);
    if (errno || strcmp(end, "\n") != 0 || parsed > INT64_MAX) return false;
    *value = parsed;
    return true;
}

static uint64_t boot_identity(void) {
    FILE *file = fopen("/proc/sys/kernel/random/boot_id", "r");
    if (!file) return 0;
    char line[40];
    bool read = fgets(line, sizeof(line), file) != NULL;
    fclose(file);
    if (!read || strlen(line) != 37 || line[36] != '\n' ||
        strspn(line, "0123456789abcdef-") != 36) return 0;
    uint64_t hash = UINT64_C(14695981039346656037);
    for (size_t i = 0; i < 36; i++) hash = (hash ^ (unsigned char)line[i]) * UINT64_C(1099511628211);
    return hash & INT64_MAX;
}

static bool ip_active(const struct interface *interface) {
    return interface->has_ip && (interface->flags & (IFF_UP | IFF_RUNNING)) == (IFF_UP | IFF_RUNNING);
}

static void write_counters(const struct inventory *inventory, size_t count) {
    if (count == 0) return;
    uint64_t boot = boot_identity();
    struct timespec stamp;
    if (!boot || clock_gettime(CLOCK_MONOTONIC, &stamp) != 0) return;

    struct counters {
        const char *name;
        unsigned int index;
        uint64_t rx;
        uint64_t tx;
    } counters[max_interfaces];
    size_t used = 0;
    for (size_t i = 0; i < inventory->count; i++) {
        const struct interface *interface = &inventory->interfaces[i];
        if (!ip_active(interface)) continue;
        const char *name = interface->name;
        struct counters row = {.name = name, .index = if_nametoindex(name)};
        if (row.index == 0 || row.index > 65535 ||
            !read_counter(name, "rx_bytes", &row.rx) || !read_counter(name, "tx_bytes", &row.tx) ||
            row.index != if_nametoindex(name)) return;
        counters[used++] = row;
    }
    uint64_t milliseconds = (uint64_t)stamp.tv_sec * 1000 + (uint64_t)stamp.tv_nsec / 1000000;
    if (milliseconds == 0) return;
    printf(",\"counters\":{\"boot\":%" PRIu64 ",\"milliseconds\":%" PRIu64 ",\"interfaces\":{", boot, milliseconds);
    for (size_t i = 0; i < used; i++) {
        const struct counters *row = &counters[i];
        printf("%s\"%s\":[%u,%" PRIu64 ",%" PRIu64 "]", i ? "," : "", row->name, row->index, row->rx, row->tx);
    }
    printf("}}");
}

static void write_poll(const struct inventory *inventory, const char *selected) {
    if (selected && inventory->count == 0) {
        printf("{\"version\":1,\"interface\":\"%s\",\"status\":\"interface-selection-unavailable\",\"rows\":[]}\n", selected);
        return;
    }
    size_t active = 0;
    for (size_t i = 0; i < inventory->count; i++) {
        if (ip_active(&inventory->interfaces[i])) active++;
    }
    printf("{\"version\":1");
    if (selected) printf(",\"interface\":\"%s\"", selected);
    printf(",\"status\":\"ready\",\"rows\":[{\"module\":\"network\",\"subject\":\"workstation\","
        "\"metric\":\"interfaces_up\",\"unit\":\"count\",\"ts\":%jd,\"value\":%zu,\"quality\":\"good\"}]",
        (intmax_t)time(NULL), active);
    write_counters(inventory, active);
    puts("}");
}

static void write_configuration(const struct inventory *inventory) {
    struct linux_gateway gateways[2] = {0};
    struct linux_resolvers resolvers = {0};
    bool gateway_incomplete = false;
    bool gateway_ready = read_linux_gateways(gateways, &gateway_incomplete);
    bool dns_ready = read_linux_resolvers(&resolvers);
    bool truncated = inventory->interface_truncated || inventory->address_truncated ||
        gateway_incomplete || resolvers.truncated;
    printf("{\"version\":1,\"status\":\"ready\",\"configuration\":\"%s\",\"truncated\":%s,\"gateways\":[",
        gateway_ready && dns_ready ? "ready" : "unavailable", truncated ? "true" : "false");
    bool emitted = false;
    for (size_t i = 0; gateway_ready && i < 2; i++) {
        const struct linux_gateway *gateway = &gateways[i];
        if (!gateway->address[0]) continue;
        printf("%s{\"family\":\"%s\",\"address\":\"%s\",\"interface\":",
            emitted ? "," : "", i == 0 ? "IPv4" : "IPv6", gateway->address);
        if (gateway->interface[0]) printf("\"%s\"", gateway->interface);
        else printf("null");
        printf("}");
        emitted = true;
    }
    printf("],");
    write_linux_resolver_fields(&resolvers);
    printf(",\"rows\":[");
    for (size_t i = 0; i < inventory->count; i++) {
        const struct interface *interface = &inventory->interfaces[i];
        const char *link = !(interface->flags & IFF_UP) ? "down" : (interface->flags & IFF_RUNNING) ? "running" : "up";
        printf("%s{\"name\":\"%s\",\"link\":\"%s\",\"addresses\":[", i ? "," : "", interface->name, link);
        for (size_t j = 0; j < interface->address_count; j++) {
            const struct address *address = &interface->addresses[j];
            printf("%s{\"family\":\"%s\",\"address\":\"%s\",\"prefix_length\":", j ? "," : "",
                address->family == AF_INET ? "IPv4" : "IPv6", address->text);
            if (address->prefix < 0) printf("null");
            else printf("%d", address->prefix);
            printf("}");
        }
        printf("]}");
    }
    puts("]}");
}

static void write_dns_configuration(void) {
    struct linux_resolvers resolvers = {0};
    bool ready = read_linux_resolvers(&resolvers);
    printf("{\"version\":1,\"status\":\"%s\",\"rows\":[],\"truncated\":%s,",
        ready ? "ready" : "resolver-state-unavailable", resolvers.truncated ? "true" : "false");
    write_linux_resolver_fields(&resolvers);
    puts("}");
}

static int usb_id(int device, const char *attribute) {
    int fd = openat(device, attribute, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return -1;
    char value[6] = {0};
    ssize_t length = read(fd, value, sizeof(value));
    close(fd);
    if ((length != 4 && length != 5) || (length == 5 && value[4] != '\n') ||
        strspn(value, "0123456789abcdefABCDEF") != 4) return -1;
    return (int)strtol(value, NULL, 16);
}

static void write_radio_candidates(void) {
    DIR *devices = opendir("/sys/bus/usb/devices");
    unsigned int rtl = 0;
    unsigned int airspy = 0;
    unsigned int seen = 0;
    bool available = devices != NULL;
    if (devices) {
        for (;;) {
            errno = 0;
            const struct dirent *entry = readdir(devices);
            if (!entry) {
                available = errno == 0;
                break;
            }
            if (entry->d_name[0] == '.') continue;
            if (++seen > 512) {
                available = false;
                break;
            }
            int device = openat(dirfd(devices), entry->d_name, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
            if (device < 0) continue;
            int vendor = usb_id(device, "idVendor");
            int product = usb_id(device, "idProduct");
            close(device);
            if (vendor == 0x0bda && (product == 0x2832 || product == 0x2838)) rtl++;
            if (vendor == 0x1d50 && product == 0x60a1) airspy++;
        }
        closedir(devices);
    }
    if (!available) {
        rtl = 0;
        airspy = 0;
    }
    const char *status = "no-known-rtl-usb-id";
    if (!available) status = "usb-query-unavailable";
    else if (rtl) status = "possible-rtl-receiver";
    else if (airspy) status = "possible-airspy-receiver";
    printf("{\"status\":\"%s\",\"rtl_candidates\":%u,\"airspy_candidates\":%u,\"live_sampling\":false}\n",
        status, rtl, airspy);
}

int main(int argc, char **argv) {
    if (argc < 2 || argc > 3) return 64;
    const char *mode = argv[1];
    const char *selected = argc == 3 ? argv[2] : NULL;
    bool poll = strcmp(mode, "network") == 0;
    bool discovery = strcmp(mode, "network-interfaces") == 0;
    bool configuration = strcmp(mode, "network-configuration") == 0;
    if (selected && (!poll || !valid_linux_interface_name(selected))) return 64;
    if (strcmp(mode, "capabilities") == 0) {
#if defined(__x86_64__)
        const char *arch = "x86_64";
#elif defined(__aarch64__)
        const char *arch = "arm64";
#else
        const char *arch = "other";
#endif
        printf("{\"version\":1,\"status\":\"ready\",\"rows\":[],\"platform\":\"linux\",\"architecture\":\"%s\"}\n", arch);
        return ferror(stdout) ? 1 : 0;
    }
    if (strcmp(mode, "radio") == 0) {
        write_radio_candidates();
        return ferror(stdout) ? 1 : 0;
    }
    if (strcmp(mode, "resources") == 0) return write_linux_resources() ? 0 : 1;
    if (strcmp(mode, "network-routes") == 0) {
        write_linux_routes();
        return ferror(stdout) ? 1 : 0;
    }
    if (strcmp(mode, "dns-configuration") == 0) {
        write_dns_configuration();
        return ferror(stdout) ? 1 : 0;
    }
    if (!poll && !discovery && !configuration) return 64;

    struct inventory inventory = {0};
    if (!read_inventory(&inventory, selected) || (poll && inventory.interface_truncated)) {
        printf("{\"version\":1");
        if (selected) printf(",\"interface\":\"%s\"", selected);
        puts(",\"status\":\"interface-query-failed\",\"rows\":[]}");
    } else if (poll) {
        write_poll(&inventory, selected);
    } else if (configuration) {
        write_configuration(&inventory);
    } else {
        printf("{\"version\":1,\"status\":\"ready\",\"rows\":[");
        for (size_t i = 0; i < inventory.count; i++) {
            printf("%s\"%s\"", i ? "," : "", inventory.interfaces[i].name);
        }
        puts("]}");
    }
    return ferror(stdout) ? 1 : 0;
}
