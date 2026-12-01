#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00

#include <winsock2.h>
#include <ws2tcpip.h>
#include <iphlpapi.h>
#include <netioapi.h>
#include <icmpapi.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { reply_timeout_ms = 750, reply_spacing_ms = 250, payload_size = 16 };

static int check_ipv4_destination(IN_ADDR destination) {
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

static int ipv6_destination(const char *address, SOCKADDR_IN6 *destination) {
    const char *separator = strchr(address, '%');
    size_t length = separator ? (size_t)(separator - address) : strlen(address);
    char literal[INET6_ADDRSTRLEN];
    if (length == 0 || length >= sizeof(literal)) return 0;
    memcpy(literal, address, length);
    literal[length] = '\0';
    if (InetPtonA(AF_INET6, literal, &destination->sin6_addr) != 1) return 0;
    destination->sin6_family = AF_INET6;

    if (IN6_IS_ADDR_LINKLOCAL(&destination->sin6_addr)) {
        if (!separator) return 0;
        const char *index = separator + 1;
        if (*index < '1' || *index > '9' || index[strspn(index, "0123456789")] != '\0') return 0;
        errno = 0;
        destination->sin6_scope_id = strtoul(index, NULL, 10);
        return errno == 0 && destination->sin6_scope_id != 0;
    }
    unsigned char first = destination->sin6_addr.s6_addr[0];
    return !separator && (IN6_IS_ADDR_LOOPBACK(&destination->sin6_addr) ||
                         (first & 0xe0) == 0x20 || (first & 0xfe) == 0xfc);
}

static DWORD echo4(HANDLE handle, IN_ADDR destination, unsigned char *payload, DWORD *latency) {
    union {
        ICMP_ECHO_REPLY32 reply;
        unsigned char buffer[sizeof(ICMP_ECHO_REPLY32) + payload_size + 64];
    } response = {0};
    if (!IcmpSendEcho(handle, destination.s_addr, payload, payload_size, NULL, response.buffer,
                      sizeof(response.buffer), reply_timeout_ms)) {
        DWORD error = GetLastError();
        return error ? error : IP_GENERAL_FAILURE;
    }
    if (response.reply.Status == IP_SUCCESS && response.reply.Address != destination.s_addr) return IP_REQ_TIMED_OUT;
    *latency = response.reply.RoundTripTime;
    return response.reply.Status;
}

static DWORD echo6(HANDLE handle, SOCKADDR_IN6 *destination, unsigned char *payload, DWORD *latency) {
    union {
        ICMPV6_ECHO_REPLY reply;
        unsigned char buffer[sizeof(ICMPV6_ECHO_REPLY) + payload_size + 64];
    } response = {0};
    SOCKADDR_IN6 source = {0};
    source.sin6_family = AF_INET6;
    if (!Icmp6SendEcho2(handle, NULL, NULL, NULL, &source, destination, payload, payload_size,
                        NULL, response.buffer, sizeof(response.buffer), reply_timeout_ms)) {
        DWORD error = GetLastError();
        return error ? error : IP_GENERAL_FAILURE;
    }
    if (response.reply.Status == IP_SUCCESS &&
        memcmp(response.reply.Address.sin6_addr, &destination->sin6_addr, sizeof(destination->sin6_addr)) != 0) {
        return IP_REQ_TIMED_OUT;
    }
    *latency = response.reply.RoundTripTime;
    return response.reply.Status;
}

static int no_echo_reply(DWORD status) {
    return status == IP_REQ_TIMED_OUT || status == IP_DEST_NET_UNREACHABLE ||
           status == IP_DEST_HOST_UNREACHABLE || status == IP_DEST_PROT_UNREACHABLE ||
           status == IP_DEST_PORT_UNREACHABLE || status == IP_DEST_UNREACHABLE ||
           status == IP_TTL_EXPIRED_TRANSIT || status == IP_TTL_EXPIRED_REASSEM;
}

int run_windows_icmp(const char *address, const char *count) {
    if (strlen(count) != 1 || count[0] < '3' || count[0] > '5') return 64;
    IN_ADDR ipv4;
    SOCKADDR_IN6 ipv6 = {0};
    int v4 = InetPtonA(AF_INET, address, &ipv4) == 1;
    if (v4) {
        int result = check_ipv4_destination(ipv4);
        if (result != 0) return result;
    } else if (!ipv6_destination(address, &ipv6)) {
        return 64;
    }
    HANDLE handle = v4 ? IcmpCreateFile() : Icmp6CreateFile();
    if (handle == INVALID_HANDLE_VALUE) return 1;
    int requests = count[0] - '0';
    unsigned int replies = 0;
    unsigned long total_ms = 0;
    int exit_code = 0;
    unsigned char payload[payload_size] = {0};
    for (int sent = 0; sent < requests; sent++) {
        if (sent) Sleep(reply_spacing_ms);
        DWORD latency = 0;
        DWORD status = v4 ? echo4(handle, ipv4, payload, &latency) : echo6(handle, &ipv6, payload, &latency);
        if (status == IP_SUCCESS && latency <= 12000) {
            replies++;
            total_ms += latency;
        } else if (!no_echo_reply(status)) {
            exit_code = 1;
            break;
        }
    }
    IcmpCloseHandle(handle);
    if (exit_code) return exit_code;
    printf("{\"requests\":%d,\"replies\":%u,\"total_ms\":%lu}\n", requests, replies, total_ms);
    return ferror(stdout) ? 1 : 0;
}
