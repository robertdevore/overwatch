#define _DEFAULT_SOURCE

#include <arpa/inet.h>
#include <linux/rtnetlink.h>
#include <net/if.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

enum { max_routes = 128, max_datagrams = 128 };

bool valid_linux_interface_name(const char *name);

struct route {
    int family;
    unsigned int prefix;
    unsigned char destination[16];
    unsigned char gateway[16];
    bool has_gateway;
    uint32_t index;
    const char *state;
};

struct routes {
    size_t count;
    bool truncated;
    struct route rows[max_routes];
};

static const char *route_state(const struct rtmsg *message) {
    switch (message->rtm_type) {
    case RTN_UNICAST:
        return (message->rtm_flags & (RTNH_F_DEAD | RTNH_F_LINKDOWN)) ? "inactive" : "active";
    case RTN_BLACKHOLE:
        return "blackhole";
    case RTN_UNREACHABLE:
    case RTN_PROHIBIT:
        return "reject";
    default:
        return NULL;
    }
}

static bool append_route(struct routes *routes, const struct nlmsghdr *header) {
    if (header->nlmsg_len < NLMSG_LENGTH(sizeof(struct rtmsg))) return false;
    const struct rtmsg *message = NLMSG_DATA(header);
    int family = message->rtm_family;
    if (family != AF_INET && family != AF_INET6) return true;
    unsigned int length = family == AF_INET ? 4 : 16;
    if (message->rtm_dst_len > length * 8) return false;
    struct route route = {.family = family, .prefix = message->rtm_dst_len, .state = route_state(message)};
    uint32_t table = message->rtm_table;
    bool has_destination = false;
    bool unsupported = message->rtm_src_len != 0 || message->rtm_tos != 0;
    int remaining = RTM_PAYLOAD(header);
    for (const struct rtattr *attr = RTM_RTA(message); RTA_OK(attr, remaining); attr = RTA_NEXT(attr, remaining)) {
        unsigned int size = RTA_PAYLOAD(attr);
        switch (attr->rta_type) {
        case RTA_TABLE:
            if (size != sizeof(table)) return false;
            memcpy(&table, RTA_DATA(attr), size);
            break;
        case RTA_OIF:
            if (size != sizeof(route.index)) return false;
            memcpy(&route.index, RTA_DATA(attr), size);
            break;
        case RTA_DST:
        case RTA_GATEWAY:
            if (size != length) return false;
            if (attr->rta_type == RTA_DST) {
                memcpy(route.destination, RTA_DATA(attr), size);
                has_destination = true;
            } else {
                memcpy(route.gateway, RTA_DATA(attr), size);
                route.has_gateway = true;
            }
            break;
        case RTA_MULTIPATH:
        case RTA_VIA:
        case RTA_NH_ID:
        case RTA_NEWDST:
        case RTA_ENCAP_TYPE:
        case RTA_ENCAP:
            unsupported = true;
            break;
        }
    }
    if (remaining != 0) return false;
    if (table != RT_TABLE_MAIN || (message->rtm_flags & RTM_F_CLONED)) return true;
    if (unsupported || !route.state || routes->count == max_routes) {
        routes->truncated = true;
    } else {
        if (!has_destination && route.prefix != 0) return false;
        routes->rows[routes->count++] = route;
    }
    return true;
}

static bool collect_routes(int fd, struct routes *routes) {
    struct {
        struct nlmsghdr header;
        struct rtmsg route;
    } request = {
        .header = {
            .nlmsg_len = NLMSG_LENGTH(sizeof(struct rtmsg)),
            .nlmsg_type = RTM_GETROUTE,
            .nlmsg_flags = NLM_F_REQUEST | NLM_F_DUMP,
            .nlmsg_seq = 1,
        },
        .route = {.rtm_family = AF_UNSPEC},
    };
    struct sockaddr_nl kernel = {.nl_family = AF_NETLINK};
    if (sendto(fd, &request, request.header.nlmsg_len, 0, (struct sockaddr *)&kernel, sizeof(kernel)) !=
        (ssize_t)request.header.nlmsg_len) return false;
    for (int datagram = 0; datagram < max_datagrams; datagram++) {
        _Alignas(struct nlmsghdr) unsigned char buffer[32768];
        struct sockaddr_nl peer = {0};
        struct iovec part = {.iov_base = buffer, .iov_len = sizeof(buffer)};
        struct msghdr reply = {.msg_name = &peer, .msg_namelen = sizeof(peer), .msg_iov = &part, .msg_iovlen = 1};
        ssize_t received = recvmsg(fd, &reply, 0);
        if (received <= 0 || (reply.msg_flags & MSG_TRUNC) || reply.msg_namelen != sizeof(peer) ||
            peer.nl_family != AF_NETLINK || peer.nl_pid != 0 || peer.nl_groups != 0) return false;
        unsigned int remaining = (unsigned int)received;
        for (const struct nlmsghdr *item = (const struct nlmsghdr *)buffer;
             NLMSG_OK(item, remaining); item = NLMSG_NEXT(item, remaining)) {
            if (item->nlmsg_len > remaining || NLMSG_ALIGN(item->nlmsg_len) > remaining ||
                item->nlmsg_seq != request.header.nlmsg_seq ||
                (item->nlmsg_flags & NLM_F_DUMP_INTR)) return false;
            if (item->nlmsg_type == NLMSG_DONE) {
                int error = 0;
                if (NLMSG_PAYLOAD(item, 0) < sizeof(error)) return false;
                memcpy(&error, NLMSG_DATA(item), sizeof(error));
                return error == 0;
            }
            if (item->nlmsg_type != RTM_NEWROUTE || !append_route(routes, item)) return false;
        }
        if (remaining != 0) return false;
    }
    return false;
}

void write_linux_routes(void) {
    struct routes routes = {0};
    int fd = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC, NETLINK_ROUTE);
    struct timeval timeout = {.tv_sec = 1};
    bool ready = fd >= 0 && setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) == 0 &&
        collect_routes(fd, &routes);
    if (fd >= 0) close(fd);
    if (!ready) {
        puts("{\"version\":1,\"status\":\"route-query-failed\",\"rows\":[]}");
        return;
    }

    printf("{\"version\":1,\"status\":\"ready\",\"truncated\":%s,\"rows\":[", routes.truncated ? "true" : "false");
    for (size_t i = 0; i < routes.count; i++) {
        const struct route *row = &routes.rows[i];
        char destination[INET6_ADDRSTRLEN];
        char gateway[INET6_ADDRSTRLEN];
        char interface[IF_NAMESIZE];
        inet_ntop(row->family, row->destination, destination, sizeof(destination));
        printf("%s{\"family\":\"%s\",\"destination\":\"%s\",\"prefix_length\":%u,\"gateway\":",
            i ? "," : "", row->family == AF_INET ? "IPv4" : "IPv6", destination, row->prefix);
        if (row->has_gateway && inet_ntop(row->family, row->gateway, gateway, sizeof(gateway))) printf("\"%s\"", gateway);
        else printf("null");
        printf(",\"interface\":");
        if (row->index && if_indextoname(row->index, interface) && valid_linux_interface_name(interface)) printf("\"%s\"", interface);
        else printf("null");
        printf(",\"scoped\":false,\"state\":\"%s\"}", row->state);
    }
    puts("]}");
}
