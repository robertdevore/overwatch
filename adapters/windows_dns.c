#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00
#define _CRT_RAND_S

#include <winsock2.h>
#include <ws2tcpip.h>
#include <windns.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { udp_limit = 512, tcp_limit = 65535, header_size = 12, socket_wait_ms = 1000 };

int check_windows_ipv4_destination(IN_ADDR destination);

union dns_message {
    DNS_MESSAGE_BUFFER message;
    char bytes[tcp_limit];
};

static bool ascii_alnum(char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9');
}

static bool valid_name(const char *name) {
    size_t length = strlen(name);
    if (length == 0 || length > 254 || name[length - 1] != '.') return false;
    unsigned int labels = 0;
    for (const char *label = name; *label;) {
        const char *dot = strchr(label, '.');
        if (dot == label || dot - label > 63 || !ascii_alnum(*label) || !ascii_alnum(dot[-1])) return false;
        for (const char *c = label + 1; c < dot; c++) {
            if (!ascii_alnum(*c) && *c != '-') return false;
        }
        labels++;
        label = dot + 1;
    }
    return labels >= 2;
}

static int transfer_socket(SOCKET connection, char *buffer, int length, bool sending) {
    while (length > 0) {
        int count = sending ? send(connection, buffer, length, 0) : recv(connection, buffer, length, 0);
        if (count <= 0) return count;
        length -= count;
        buffer += count;
    }
    return 1;
}

static int receive_tcp(SOCKET connection, const char *request, int size, union dns_message *response) {
    char frame[udp_limit + 2];
    frame[0] = (char)(size >> 8);
    frame[1] = (char)(size & 0xff);
    memcpy(frame + 2, request, (size_t)size);
    int result = transfer_socket(connection, frame, size + 2, true);
    if (result > 0) result = transfer_socket(connection, frame, 2, false);
    if (result <= 0) return result;
    int length = ((unsigned char)frame[0] << 8) | (unsigned char)frame[1];
    if (length < header_size) return 1; /* The DNS header is required. */
    result = transfer_socket(connection, response->bytes, length, false);
    return result > 0 ? length : result;
}

/* The caller also bounds the entire UDP/TCP exchange with a subprocess deadline. */
static int exchange(const SOCKADDR *resolver, int address_length, const char *request, int size,
                    union dns_message *response, bool stream) {
    SOCKET connection = socket(resolver->sa_family, stream ? SOCK_STREAM : SOCK_DGRAM, 0);
    if (connection == INVALID_SOCKET) {
        fprintf(stderr, "DNS socket initialization failed (%d).\n", WSAGetLastError());
        return -1;
    }
    DWORD timeout = socket_wait_ms;
    int received = SOCKET_ERROR;
    if (setsockopt(connection, SOL_SOCKET, SO_RCVTIMEO, (const char *)&timeout, sizeof(timeout)) == 0 &&
        setsockopt(connection, SOL_SOCKET, SO_SNDTIMEO, (const char *)&timeout, sizeof(timeout)) == 0 &&
        connect(connection, resolver, address_length) == 0) {
        if (stream) {
            received = receive_tcp(connection, request, size, response);
        } else if (send(connection, request, size, 0) == size) {
            received = recv(connection, response->bytes, udp_limit, 0);
        }
    }
    int error = WSAGetLastError();
    closesocket(connection);
    if (received > 0) return received;
    if (received == SOCKET_ERROR &&
        (error == WSAETIMEDOUT || error == WSAECONNRESET || error == WSAECONNREFUSED)) return 0;
    if (received == SOCKET_ERROR) fprintf(stderr, "DNS socket exchange failed (%d).\n", error);
    return -1;
}

static bool matches_request(const char *reply, int length, const char *request, int size) {
    return length >= size && reply[0] == request[0] && reply[1] == request[1] &&
           ((unsigned char)reply[2] & 0xf8) == 0x80 && reply[4] == 0 && reply[5] == 1 &&
           _memicmp(reply + header_size, request + header_size, (size_t)(size - header_size)) == 0;
}

static bool same_name(const char *left, const char *right) {
    size_t lhs = strlen(left), rhs = strlen(right);
    if (lhs && left[lhs - 1] == '.') lhs--;
    if (rhs && right[rhs - 1] == '.') rhs--;
    return lhs == rhs && _strnicmp(left, right, lhs) == 0;
}

static bool has_answer(const DNS_RECORDA *records, const char *name, WORD type) {
    for (unsigned int depth = 0; depth <= 32; depth++) {
        const char *next = NULL;
        for (const DNS_RECORDA *entry = records; entry; entry = entry->pNext) {
            if (entry->Flags.S.Section != DnsSectionAnswer || !entry->pName || !same_name(entry->pName, name)) continue;
            if (entry->wType == type) return true;
            if (entry->wType == DNS_TYPE_CNAME && entry->Data.CNAME.pNameHost) next = entry->Data.CNAME.pNameHost;
        }
        if (!next) break;
        name = next;
    }
    return false;
}

static int reply_state(union dns_message *response, int length, int question_end, const char *name, WORD type) {
    unsigned int code = (unsigned char)response->bytes[3] & 0x0f;
    int empty_state = code == DNS_RCODE_NOERROR ? 3 : code == DNS_RCODE_NXDOMAIN ? 2 : 4;
    if (length == question_end && memcmp(response->bytes + 6, "\0\0\0\0\0\0", 6) == 0) {
        return empty_state;
    }
    DNS_RECORDA *records = NULL;
    DNS_BYTE_FLIP_HEADER_COUNTS(&response->message.MessageHead);
    DNS_STATUS parsed = DnsExtractRecordsFromMessage_UTF8(&response->message, (WORD)length, (PDNS_RECORD *)&records);
    int state = -1;
    if (parsed == ERROR_SUCCESS) {
        state = code == DNS_RCODE_NOERROR && has_answer(records, name, type) ? 1 : empty_state;
    } else if ((code != DNS_RCODE_NOERROR && parsed == DNS_ERROR_RESPONSE_CODES_BASE + (DNS_STATUS)code) ||
               (code == DNS_RCODE_NOERROR && parsed == DNS_INFO_NO_RECORDS)) {
        state = empty_state;
    }
    if (records) DnsRecordListFree((PDNS_RECORD)records, DnsFreeRecordList);
    return state;
}

static int probe(const SOCKADDR *resolver, int address_length, const char *name, WORD type) {
    char request[udp_limit] = {0};
    unsigned int random;
    if (rand_s(&random) != 0) {
        fputs("DNS transaction identifier generation failed.\n", stderr);
        return 1;
    }
    request[0] = (char)(random >> 8);
    request[1] = (char)random;
    request[2] = 1; /* Recursion desired. */
    request[5] = 1; /* One question. */
    int size = header_size;
    for (const char *label = name; *label;) {
        const char *dot = strchr(label, '.');
        int length = (int)(dot - label);
        request[size++] = (char)length;
        memcpy(request + size, label, (size_t)length);
        size += length;
        label = dot + 1;
    }
    request[size++] = 0;
    request[size++] = 0;
    request[size++] = (char)type;
    request[size++] = 0;
    request[size++] = 1; /* IN class. */

    union dns_message response;
    ULONGLONG start = GetTickCount64();
    int length = exchange(resolver, address_length, request, size, &response, false);
    if (matches_request(response.bytes, length, request, size) &&
        ((unsigned char)response.bytes[2] & 0x02)) {
        length = exchange(resolver, address_length, request, size, &response, true);
    }
    if (length == 0) {
        puts("{\"state\":0,\"latency\":null}");
    } else if (!matches_request(response.bytes, length, request, size) ||
               ((unsigned char)response.bytes[2] & 0x02)) {
        return 1;
    } else {
        ULONGLONG elapsed = GetTickCount64() - start;
        int state = reply_state(&response, length, size, name, type);
        if (state < 0 || elapsed > 2500) return 1;
        printf("{\"state\":%d,\"latency\":%llu}\n", state, elapsed);
    }
    return ferror(stdout) ? 1 : 0;
}

int run_windows_dns(const char *address, const char *port, const char *name, const char *record_type) {
    WORD type;
    if (strcmp(record_type, "A") == 0) type = DNS_TYPE_A;
    else if (strcmp(record_type, "AAAA") == 0) type = DNS_TYPE_AAAA;
    else return 64;
    size_t digits = strspn(port, "0123456789");
    if (!digits || digits > 5 || port[digits] || !valid_name(name)) return 64;
    unsigned long number = strtoul(port, NULL, 10);
    if (number < 1 || number > 65535) return 64;

    SOCKADDR_INET resolver = {0};
    int address_length;
    if (InetPtonA(AF_INET, address, &resolver.Ipv4.sin_addr) == 1) {
        int status = check_windows_ipv4_destination(resolver.Ipv4.sin_addr);
        if (status != 0) return status;
        resolver.Ipv4.sin_family = AF_INET;
        resolver.Ipv4.sin_port = htons((u_short)number);
        address_length = sizeof(resolver.Ipv4);
    } else if (InetPtonA(AF_INET6, address, &resolver.Ipv6.sin6_addr) == 1) {
        unsigned char first = resolver.Ipv6.sin6_addr.s6_addr[0];
        if (!IN6_IS_ADDR_LOOPBACK(&resolver.Ipv6.sin6_addr) &&
            (first & 0xe0) != 0x20 && (first & 0xfe) != 0xfc) return 64;
        resolver.Ipv6.sin6_family = AF_INET6;
        resolver.Ipv6.sin6_port = htons((u_short)number);
        address_length = sizeof(resolver.Ipv6);
    } else {
        return 64;
    }
    /* Winsock provider paths use SystemRoot after the launcher clears the environment. */
    wchar_t root[MAX_PATH];
    UINT root_length = GetSystemWindowsDirectoryW(root, ARRAYSIZE(root));
    if (root_length == 0 || root_length >= ARRAYSIZE(root) || !SetEnvironmentVariableW(L"SystemRoot", root)) {
        fputs("Windows system directory unavailable.\n", stderr);
        return 1;
    }
    WSADATA winsock;
    int startup = WSAStartup(MAKEWORD(2, 2), &winsock);
    if (startup != 0) {
        fprintf(stderr, "Winsock initialization failed (%d).\n", startup);
        return 1;
    }
    int result = probe((const SOCKADDR *)&resolver, address_length, name, type);
    WSACleanup();
    return result;
}
