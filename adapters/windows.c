#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00

#include <winsock2.h>
#include <ws2tcpip.h>
#include <iphlpapi.h>
#include <netioapi.h>
#include <stdbool.h>
#include <inttypes.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

bool write_windows_resources(void);
int run_windows_icmp(const char *address, const char *count);
int run_windows_dns(const char *address, const char *port, const char *name, const char *record_type);

int check_windows_ipv4_destination(IN_ADDR destination) {
    unsigned char first = destination.S_un.S_un_b.s_b1;
    if (first == 0 || first >= 224) return 64;

    MIB_UNICASTIPADDRESS_TABLE *table = NULL;
    if (GetUnicastIpAddressTable(AF_INET, &table) != NO_ERROR) return 1;
    uint32_t target = ntohl(destination.s_addr);
    int result = 0;
    for (ULONG i = 0; i < table->NumEntries; i++) {
        const MIB_UNICASTIPADDRESS_ROW *row = &table->Table[i];
        unsigned int prefix = row->OnLinkPrefixLength;
        if (prefix == 0 || prefix > 30) continue;
        uint32_t local = ntohl(row->Address.Ipv4.sin_addr.s_addr);
        uint32_t broadcast = local | (UINT32_MAX >> prefix);
        if (target == broadcast) {
            result = 64;
            break;
        }
    }
    FreeMibTable(table);
    return result;
}

enum { max_interfaces = 32, max_addresses = 8, max_routes = 128, max_adapter_bytes = 1024 * 1024 };

struct address {
    int family;
    unsigned int prefix;
    char text[INET6_ADDRSTRLEN];
};

enum { max_dns = 8, dns_value_size = 254 };

struct dns_list {
    size_t count;
    char values[max_dns][dns_value_size];
};

struct resolver {
    struct dns_list servers;
    struct dns_list domains;
    bool truncated;
};

struct interface {
    char name[16];
    ULONG index;
    NET_LUID identity;
    ULONG metrics[2];
    const char *link;
    struct resolver dns;
    size_t address_count;
    struct address addresses[max_addresses];
};

struct inventory {
    size_t count;
    bool truncated;
    bool interface_truncated;
    struct interface rows[max_interfaces];
};

static const void *socket_bytes(const SOCKET_ADDRESS *address, int *family) {
    if (!address->lpSockaddr || address->iSockaddrLength < (int)sizeof(struct sockaddr)) return NULL;
    *family = address->lpSockaddr->sa_family;
    if (*family == AF_INET && address->iSockaddrLength >= (int)sizeof(struct sockaddr_in)) {
        return &((const struct sockaddr_in *)address->lpSockaddr)->sin_addr;
    }
    if (*family == AF_INET6 && address->iSockaddrLength >= (int)sizeof(struct sockaddr_in6)) {
        return &((const struct sockaddr_in6 *)address->lpSockaddr)->sin6_addr;
    }
    return NULL;
}

static bool read_address(const IP_ADAPTER_UNICAST_ADDRESS *entry, struct address *row) {
    const void *bytes = socket_bytes(&entry->Address, &row->family);
    row->prefix = entry->OnLinkPrefixLength;
    return bytes && InetNtopA(row->family, bytes, row->text, sizeof(row->text));
}

static void append_addresses(struct interface *interface, const IP_ADAPTER_UNICAST_ADDRESS *entry, bool *truncated) {
    for (; entry; entry = entry->Next) {
        struct address row = {0};
        if (!read_address(entry, &row)) {
            *truncated = true;
            continue;
        }
        bool duplicate = false;
        for (size_t i = 0; i < interface->address_count; i++) {
            const struct address *other = &interface->addresses[i];
            if (row.family == other->family && row.prefix == other->prefix && strcmp(row.text, other->text) == 0) {
                duplicate = true;
                break;
            }
        }
        if (duplicate) continue;
        if (interface->address_count == max_addresses) {
            *truncated = true;
            break;
        }
        interface->addresses[interface->address_count++] = row;
    }
}

static void add_dns_value(struct dns_list *list, const char *value, bool *truncated) {
    for (size_t i = 0; i < list->count; i++) {
        if (_stricmp(list->values[i], value) == 0) return;
    }
    if (list->count == max_dns) {
        *truncated = true;
        return;
    }
    memcpy(list->values[list->count++], value, strlen(value) + 1);
}

static void add_dns_domain(struct resolver *dns, const WCHAR *source) {
    if (!source || !*source) return;
    char text[dns_value_size];
    size_t length = 0;
    for (; length < sizeof(text) - 1 && source[length]; length++) {
        WCHAR ch = source[length];
        if (!((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') || (ch >= '0' && ch <= '9') ||
              ch == '.' || ch == '_' || ch == '-')) break;
        text[length] = (char)ch;
    }
    if (source[length]) {
        dns->truncated = true;
        return;
    }
    text[length] = '\0';
    add_dns_value(&dns->domains, text, &dns->truncated);
}

static void read_resolver(struct resolver *dns, const IP_ADAPTER_ADDRESSES *entry) {
    for (const IP_ADAPTER_DNS_SERVER_ADDRESS *server = entry->FirstDnsServerAddress; server; server = server->Next) {
        char text[INET6_ADDRSTRLEN + 11];
        int family = AF_UNSPEC;
        const void *bytes = socket_bytes(&server->Address, &family);
        if (!bytes || !InetNtopA(family, bytes, text, sizeof(text))) {
            dns->truncated = true;
            continue;
        }
        if (family == AF_INET6) {
            const struct sockaddr_in6 *ip = (const struct sockaddr_in6 *)server->Address.lpSockaddr;
            if (ip->sin6_scope_id) {
                size_t length = strlen(text);
                snprintf(text + length, sizeof(text) - length, "%%%lu", (unsigned long)ip->sin6_scope_id);
            }
        }
        add_dns_value(&dns->servers, text, &dns->truncated);
    }
    for (const IP_ADAPTER_DNS_SUFFIX *suffix = entry->FirstDnsSuffix; suffix; suffix = suffix->Next) {
        add_dns_domain(dns, suffix->String);
    }
    add_dns_domain(dns, entry->DnsSuffix);
}

static void write_dns_list(const struct dns_list *list) {
    printf("[");
    for (size_t i = 0; i < list->count; i++) printf("%s\"%s\"", i ? "," : "", list->values[i]);
    printf("]");
}

static bool read_inventory(struct inventory *inventory, bool include_dns, const char *selected) {
    ULONG size = 16384;
    ULONG flags = GAA_FLAG_SKIP_ANYCAST | GAA_FLAG_SKIP_MULTICAST;
    if (!include_dns) flags |= GAA_FLAG_SKIP_DNS_SERVER;
    for (int attempt = 0; attempt < 3 && size <= max_adapter_bytes; attempt++) {
        IP_ADAPTER_ADDRESSES *buffer = malloc(size);
        if (!buffer) return false;
        ULONG status = GetAdaptersAddresses(AF_UNSPEC, flags, NULL, buffer, &size);
        if (status == NO_ERROR) {
            for (const IP_ADAPTER_ADDRESSES *entry = buffer; entry; entry = entry->Next) {
                if (entry->IfType == IF_TYPE_SOFTWARE_LOOPBACK) continue;
                ULONG index = entry->IfIndex ? entry->IfIndex : entry->Ipv6IfIndex;
                if (!index) continue;
                char name[16];
                snprintf(name, sizeof(name), "if-%lu", index);
                if (selected && strcmp(name, selected) != 0) continue;
                if (inventory->count == max_interfaces) {
                    inventory->truncated = true;
                    inventory->interface_truncated = true;
                    break;
                }
                struct interface *row = &inventory->rows[inventory->count++];
                memcpy(row->name, name, strlen(name) + 1);
                row->index = index;
                row->identity = entry->Luid;
                row->metrics[0] = entry->Ipv4Metric;
                row->metrics[1] = entry->Ipv6Metric;
                if (include_dns) read_resolver(&row->dns, entry);
                row->link = entry->OperStatus == IfOperStatusUp ? "running" :
                    entry->OperStatus == IfOperStatusDormant ? "up" : "down";
                append_addresses(row, entry->FirstUnicastAddress, &inventory->truncated);
            }
        }
        free(buffer);
        if (status != ERROR_BUFFER_OVERFLOW) return status == NO_ERROR || status == ERROR_NO_DATA;
    }
    return false;
}

static void write_configuration_fields(const struct inventory *inventory);

static void write_interfaces(const struct inventory *inventory, bool configuration) {
    printf("{\"version\":1,\"status\":\"ready\",");
    if (configuration) write_configuration_fields(inventory);
    printf("\"rows\":[");
    for (size_t i = 0; i < inventory->count; i++) {
        const struct interface *row = &inventory->rows[i];
        if (i) printf(",");
        if (!configuration) {
            printf("\"%s\"", row->name);
            continue;
        }
        printf("{\"name\":\"%s\",\"link\":\"%s\",\"addresses\":[", row->name, row->link);
        for (size_t j = 0; j < row->address_count; j++) {
            const struct address *address = &row->addresses[j];
            bool ipv4 = address->family == AF_INET;
            printf("%s{\"family\":\"%s\",\"address\":\"%s\",\"prefix_length\":",
                j ? "," : "", ipv4 ? "IPv4" : "IPv6", address->text);
            if (address->prefix <= (ipv4 ? 32U : 128U)) printf("%u", address->prefix);
            else printf("null");
            printf("}");
        }
        printf("]}");
    }
    puts("]}");
}

static const void *route_address(const SOCKADDR_INET *address) {
    if (address->si_family == AF_INET) return &address->Ipv4.sin_addr;
    if (address->si_family == AF_INET6) return &address->Ipv6.sin6_addr;
    return NULL;
}

static bool has_hop(const SOCKADDR_INET *hop, int family) {
    const unsigned char zero[16] = {0};
    return hop->si_family == family &&
        memcmp(route_address(hop), zero, family == AF_INET ? 4U : 16U) != 0;
}

struct preferred_route {
    const struct interface *interface;
    uint64_t metric;
    SOCKADDR_INET hop;
    bool tied;
    bool unresolved;
};

static const struct interface *find_interface(const struct inventory *inventory, ULONG index) {
    for (size_t i = 0; i < inventory->count; i++) {
        if (inventory->rows[i].index == index) return &inventory->rows[i];
    }
    return NULL;
}

static bool preferred_routes(const struct inventory *inventory, struct preferred_route routes[2]) {
    MIB_IPFORWARD_TABLE2 *table = NULL;
    DWORD status = GetIpForwardTable2(AF_UNSPEC, &table);
    if (status == ERROR_NOT_FOUND) return true;
    if (status != NO_ERROR || !table) return false;
    for (ULONG i = 0; i < table->NumEntries; i++) {
        const MIB_IPFORWARD_ROW2 *row = &table->Table[i];
        int family = row->DestinationPrefix.Prefix.si_family;
        if ((family != AF_INET && family != AF_INET6) || row->DestinationPrefix.PrefixLength != 0 ||
            row->Loopback || (!row->Immortal && !row->ValidLifetime)) continue;
        size_t index = family == AF_INET ? 0U : 1U;
        struct preferred_route *best = &routes[index];
        const struct interface *interface = find_interface(inventory, row->InterfaceIndex);
        if (!interface) {
            best->unresolved = true;
            continue;
        }
        if (strcmp(interface->link, "running") != 0) continue;
        if (row->Metric == UINT32_MAX || interface->metrics[index] == UINT32_MAX ||
            (row->NextHop.si_family != AF_UNSPEC && row->NextHop.si_family != family)) {
            best->unresolved = true;
            continue;
        }
        uint64_t metric = (uint64_t)row->Metric + interface->metrics[index];
        if (!best->interface || metric < best->metric) {
            best->interface = interface;
            best->metric = metric;
            best->hop = row->NextHop;
            best->tied = false;
        } else if (metric == best->metric) {
            best->tied = true;
        }
    }
    FreeMibTable(table);
    return true;
}

static void add_resolver(struct resolver *summary, const struct resolver *dns) {
    for (size_t i = 0; i < dns->servers.count; i++) {
        add_dns_value(&summary->servers, dns->servers.values[i], &summary->truncated);
    }
    for (size_t i = 0; i < dns->domains.count; i++) {
        add_dns_value(&summary->domains, dns->domains.values[i], &summary->truncated);
    }
    summary->truncated |= dns->truncated;
}

static void write_configuration_fields(const struct inventory *inventory) {
    struct preferred_route routes[2] = {0};
    bool incomplete = inventory->truncated;
    bool ready = preferred_routes(inventory, routes);
    struct resolver summary = {0};
    bool emitted = false;
    bool selected = false;
    printf("\"configuration\":\"%s\",\"gateways\":[", ready ? "ready" : "unavailable");
    for (size_t i = 0; ready && i < 2; i++) {
        const struct preferred_route *route = &routes[i];
        if (route->unresolved || route->tied) {
            incomplete = true;
            continue;
        }
        if (!route->interface) continue;
        selected = true;
        add_resolver(&summary, &route->interface->dns);
        int family = i == 0 ? AF_INET : AF_INET6;
        if (!has_hop(&route->hop, family)) continue;
        char text[INET6_ADDRSTRLEN];
        if (!InetNtopA(family, route_address(&route->hop), text, sizeof(text))) {
            incomplete = true;
            continue;
        }
        printf("%s{\"family\":\"%s\",\"address\":\"%s\",\"interface\":\"%s\"}", emitted ? "," : "",
            i == 0 ? "IPv4" : "IPv6", text, route->interface->name);
        emitted = true;
    }
    if (!selected) {
        for (size_t i = 0; i < inventory->count; i++) {
            const struct interface *interface = &inventory->rows[i];
            if (strcmp(interface->link, "running") == 0) add_resolver(&summary, &interface->dns);
        }
    }
    printf("],\"dns_servers\":");
    write_dns_list(&summary.servers);
    printf(",\"search_domains\":");
    write_dns_list(&summary.domains);
    printf(",\"truncated\":%s,", incomplete || summary.truncated ? "true" : "false");
}

static void write_resolvers(const struct inventory *inventory) {
    bool truncated = inventory->truncated;
    size_t count = 0;
    printf("{\"version\":1,\"status\":\"ready\",\"rows\":[");
    for (size_t i = 0; i < inventory->count; i++) {
        const struct interface *interface = &inventory->rows[i];
        const struct resolver *dns = &interface->dns;
        truncated |= dns->truncated;
        if (!dns->servers.count && !dns->domains.count) continue;
        printf("%s{\"interface\":\"%s\",\"servers\":", count++ ? "," : "", interface->name);
        write_dns_list(&dns->servers);
        printf(",\"search_domains\":");
        write_dns_list(&dns->domains);
        printf("}");
    }
    printf("],\"truncated\":%s}\n", truncated ? "true" : "false");
}

static bool write_route(const MIB_IPFORWARD_ROW2 *row, size_t emitted) {
    const SOCKADDR_INET *destination = &row->DestinationPrefix.Prefix;
    int family = destination->si_family;
    unsigned int prefix = row->DestinationPrefix.PrefixLength;
    const void *bytes = route_address(destination);
    char address[INET6_ADDRSTRLEN];
    if (!bytes || prefix > (family == AF_INET ? 32U : 128U) ||
        !InetNtopA(family, bytes, address, sizeof(address))) return false;

    const SOCKADDR_INET *hop = &row->NextHop;
    const void *hop_bytes = route_address(hop);
    if (hop->si_family != AF_UNSPEC && hop->si_family != family) return false;
    bool has_gateway = has_hop(hop, family);
    char gateway[INET6_ADDRSTRLEN];
    if (has_gateway && !InetNtopA(family, hop_bytes, gateway, sizeof(gateway))) return false;
    bool zoned = family == AF_INET6 &&
        (destination->Ipv6.sin6_scope_id != 0 || (has_gateway && hop->Ipv6.sin6_scope_id != 0));
    printf("%s{\"family\":\"%s\",\"destination\":\"%s\",\"prefix_length\":%u,\"gateway\":",
        emitted ? "," : "", family == AF_INET ? "IPv4" : "IPv6", address, prefix);
    if (has_gateway) printf("\"%s\"", gateway);
    else printf("null");
    printf(",\"interface\":");
    if (row->InterfaceIndex) printf("\"if-%lu\"", (unsigned long)row->InterfaceIndex);
    else printf("null");
    printf(",\"scoped\":%s,\"state\":\"%s\"}", zoned ? "true" : "false",
        row->Immortal || row->ValidLifetime ? "active" : "inactive");
    return true;
}

static void write_routes(void) {
    MIB_IPFORWARD_TABLE2 *table = NULL;
    DWORD status = GetIpForwardTable2(AF_UNSPEC, &table);
    if (status == ERROR_NOT_FOUND) {
        puts("{\"version\":1,\"status\":\"ready\",\"rows\":[],\"truncated\":false}");
        return;
    }
    if (status != NO_ERROR || !table) {
        puts("{\"version\":1,\"status\":\"route-query-failed\",\"rows\":[]}");
        return;
    }
    printf("{\"version\":1,\"status\":\"ready\",\"rows\":[");
    size_t emitted = 0;
    bool truncated = false;
    for (ULONG i = 0; i < table->NumEntries; i++) {
        if (emitted == max_routes) {
            truncated = true;
            break;
        }
        if (write_route(&table->Table[i], emitted)) emitted++;
        else truncated = true;
    }
    printf("],\"truncated\":%s}\n", truncated ? "true" : "false");
    FreeMibTable(table);
}

static bool active_interface(const struct interface *interface) {
    return interface->address_count > 0 && strcmp(interface->link, "running") == 0;
}

static uint64_t collector_boot(void) {
    char text[32];
    DWORD length = GetEnvironmentVariableA("OVERWATCH_NATIVE_BOOT", text, sizeof(text));
    if (!length || length >= sizeof(text) || strspn(text, "0123456789") != length) return 0;
    errno = 0;
    uint64_t boot = strtoull(text, NULL, 10);
    return errno || boot > INT64_MAX ? 0 : boot;
}

static void write_counters(const struct inventory *inventory, size_t active) {
    if (!active) return;
    uint64_t boot = collector_boot();
    uint64_t milliseconds = GetTickCount64();
    if (!boot || !milliseconds) return;

    struct {
        const char *name;
        uint64_t identity;
        uint64_t rx;
        uint64_t tx;
    } counters[max_interfaces];
    size_t count = 0;
    for (size_t i = 0; i < inventory->count; i++) {
        const struct interface *interface = &inventory->rows[i];
        if (!active_interface(interface)) continue;
        MIB_IF_ROW2 statistics = {.InterfaceLuid = interface->identity};
        if (!interface->identity.Value || interface->identity.Value > INT64_MAX ||
            GetIfEntry2(&statistics) != NO_ERROR || statistics.InterfaceIndex != interface->index ||
            statistics.InterfaceLuid.Value != interface->identity.Value || statistics.OperStatus != IfOperStatusUp ||
            statistics.InOctets > INT64_MAX || statistics.OutOctets > INT64_MAX) return;
        counters[count].name = interface->name;
        counters[count].identity = interface->identity.Value;
        counters[count].rx = statistics.InOctets;
        counters[count].tx = statistics.OutOctets;
        count++;
    }
    printf(",\"counters\":{\"boot\":%" PRIu64 ",\"milliseconds\":%" PRIu64 ",\"interfaces\":{", boot, milliseconds);
    for (size_t i = 0; i < count; i++) {
        printf("%s\"%s\":[%" PRIu64 ",%" PRIu64 ",%" PRIu64 "]",
            i ? "," : "", counters[i].name, counters[i].identity, counters[i].rx, counters[i].tx);
    }
    printf("}}");
}

static void write_poll(const struct inventory *inventory, const char *selected) {
    size_t active = 0;
    for (size_t i = 0; i < inventory->count; i++) {
        if (active_interface(&inventory->rows[i])) active++;
    }
    printf("{\"version\":1");
    if (selected) printf(",\"interface\":\"%s\"", selected);
    if (inventory->interface_truncated) {
        puts(",\"status\":\"interface-query-failed\",\"rows\":[]}");
    } else if (selected && inventory->count == 0) {
        puts(",\"status\":\"interface-selection-unavailable\",\"rows\":[]}");
    } else {
        printf(",\"status\":\"ready\",\"rows\":[{\"module\":\"network\",\"subject\":\"workstation\","
            "\"metric\":\"interfaces_up\",\"unit\":\"count\",\"ts\":%" PRId64 ",\"value\":%zu,\"quality\":\"good\"}]",
            (int64_t)time(NULL), active);
        write_counters(inventory, active);
        puts("}");
    }
}

static bool valid_selection(const char *selected) {
    size_t length = strlen(selected);
    return length > 3 && length <= 13 && strncmp(selected, "if-", 3) == 0 &&
        selected[3] != '0' && strspn(selected + 3, "0123456789") == length - 3;
}

int main(int argc, char **argv) {
    if (argc == 6 && strcmp(argv[1], "dns-health") == 0) return run_windows_dns(argv[2], argv[3], argv[4], argv[5]);
    if (argc == 4 && strcmp(argv[1], "icmp-health") == 0) return run_windows_icmp(argv[2], argv[3]);
    if (argc < 2 || argc > 3) return 64;
    bool poll = strcmp(argv[1], "network") == 0;
    const char *selected = argc == 3 ? argv[2] : NULL;
    if (selected && (!poll || !valid_selection(selected))) return 64;
    if (strcmp(argv[1], "resources") == 0) return write_windows_resources() ? 0 : 1;
    if (strcmp(argv[1], "capabilities") == 0) {
#if defined(_M_X64)
        const char *architecture = "x86_64";
#elif defined(_M_ARM64)
        const char *architecture = "arm64";
#else
        const char *architecture = "other";
#endif
        printf("{\"version\":1,\"status\":\"ready\",\"rows\":[],\"platform\":\"windows\",\"architecture\":\"%s\"}\n", architecture);
        return ferror(stdout) ? 1 : 0;
    }
    bool configuration = strcmp(argv[1], "network-configuration") == 0;
    bool routes = strcmp(argv[1], "network-routes") == 0;
    bool resolvers = strcmp(argv[1], "dns-configuration") == 0;
    if (!poll && !configuration && !routes && !resolvers && strcmp(argv[1], "network-interfaces") != 0) return 64;
    WSADATA winsock;
    if (WSAStartup(MAKEWORD(2, 2), &winsock) != 0) return 1;
    if (routes) {
        write_routes();
    } else {
        struct inventory inventory = {0};
        if (!read_inventory(&inventory, configuration || resolvers, selected)) {
            printf("{\"version\":1,\"status\":\"interface-query-failed\",\"rows\":[]");
            if (selected) printf(",\"interface\":\"%s\"", selected);
            puts("}");
        } else if (poll) {
            write_poll(&inventory, selected);
        } else if (resolvers) {
            write_resolvers(&inventory);
        } else {
            write_interfaces(&inventory, configuration);
        }
    }
    WSACleanup();
    return ferror(stdout) ? 1 : 0;
}
