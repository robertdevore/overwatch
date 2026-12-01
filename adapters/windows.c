#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00

#include <winsock2.h>
#include <ws2tcpip.h>
#include <iphlpapi.h>
#include <netioapi.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { max_interfaces = 32, max_addresses = 8, max_routes = 128, max_adapter_bytes = 1024 * 1024 };

struct address {
    int family;
    unsigned int prefix;
    char text[INET6_ADDRSTRLEN];
};

struct interface {
    char name[16];
    const char *link;
    size_t address_count;
    struct address addresses[max_addresses];
};

struct inventory {
    size_t count;
    bool truncated;
    struct interface rows[max_interfaces];
};

static bool read_address(const IP_ADAPTER_UNICAST_ADDRESS *entry, struct address *row) {
    const SOCKET_ADDRESS *address = &entry->Address;
    if (!address->lpSockaddr || address->iSockaddrLength < (int)sizeof(struct sockaddr)) return false;
    row->family = address->lpSockaddr->sa_family;
    row->prefix = entry->OnLinkPrefixLength;
    const void *bytes = NULL;
    if (row->family == AF_INET && address->iSockaddrLength >= (int)sizeof(struct sockaddr_in)) {
        bytes = &((const struct sockaddr_in *)address->lpSockaddr)->sin_addr;
    } else if (row->family == AF_INET6 && address->iSockaddrLength >= (int)sizeof(struct sockaddr_in6)) {
        bytes = &((const struct sockaddr_in6 *)address->lpSockaddr)->sin6_addr;
    }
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

static bool read_inventory(struct inventory *inventory) {
    ULONG size = 16384;
    const ULONG flags = GAA_FLAG_SKIP_ANYCAST | GAA_FLAG_SKIP_MULTICAST | GAA_FLAG_SKIP_DNS_SERVER;
    for (int attempt = 0; attempt < 3 && size <= max_adapter_bytes; attempt++) {
        IP_ADAPTER_ADDRESSES *buffer = malloc(size);
        if (!buffer) return false;
        ULONG status = GetAdaptersAddresses(AF_UNSPEC, flags, NULL, buffer, &size);
        if (status == NO_ERROR) {
            for (const IP_ADAPTER_ADDRESSES *entry = buffer; entry; entry = entry->Next) {
                if (entry->IfType == IF_TYPE_SOFTWARE_LOOPBACK) continue;
                ULONG index = entry->IfIndex ? entry->IfIndex : entry->Ipv6IfIndex;
                if (!index) continue;
                if (inventory->count == max_interfaces) {
                    inventory->truncated = true;
                    break;
                }
                struct interface *row = &inventory->rows[inventory->count++];
                snprintf(row->name, sizeof(row->name), "if-%lu", index);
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

static void write_interfaces(const struct inventory *inventory, bool configuration) {
    printf("{\"version\":1,\"status\":\"ready\",");
    if (configuration) {
        printf("\"configuration\":\"unavailable\",\"gateways\":[],\"dns_servers\":[],\"search_domains\":[],\"truncated\":%s,",
            inventory->truncated ? "true" : "false");
    }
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
    const unsigned char zero[16] = {0};
    bool has_gateway = hop_bytes && memcmp(hop_bytes, zero, family == AF_INET ? 4U : 16U) != 0;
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

int main(int argc, char **argv) {
    if (argc != 2) return 64;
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
    if (!configuration && !routes && strcmp(argv[1], "network-interfaces") != 0) return 64;
    WSADATA winsock;
    if (WSAStartup(MAKEWORD(2, 2), &winsock) != 0) return 1;
    if (routes) {
        write_routes();
    } else {
        struct inventory inventory = {0};
        if (read_inventory(&inventory)) write_interfaces(&inventory, configuration);
        else puts("{\"version\":1,\"status\":\"interface-query-failed\",\"rows\":[]}");
    }
    WSACleanup();
    return ferror(stdout) ? 1 : 0;
}
