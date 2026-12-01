#ifndef OVERWATCH_LINUX_NETWORK_H
#define OVERWATCH_LINUX_NETWORK_H

#include <arpa/inet.h>
#include <net/if.h>
#include <stdbool.h>
#include <stddef.h>

enum { resolver_entries = 8, resolver_address_size = INET6_ADDRSTRLEN + IF_NAMESIZE, search_domain_size = 254 };

struct linux_resolvers {
    char servers[resolver_entries][resolver_address_size];
    char domains[resolver_entries][search_domain_size];
    size_t server_count;
    size_t domain_count;
    bool truncated;
};

struct linux_gateway {
    char address[INET6_ADDRSTRLEN];
    char interface[IF_NAMESIZE];
};

bool valid_linux_interface_name(const char *name);
void write_linux_routes(void);
bool read_linux_gateways(struct linux_gateway gateways[2], bool *incomplete);
bool read_linux_resolvers(struct linux_resolvers *resolvers);
void write_linux_resolver_fields(const struct linux_resolvers *resolvers);

#endif
