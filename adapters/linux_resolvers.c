#define _DEFAULT_SOURCE

#include "linux_network.h"

#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

enum { resolver_file_limit = 32768 };

static bool read_resolver_file(char content[resolver_file_limit + 1]) {
    int fd = open("/etc/resolv.conf", O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return false;
    struct stat file_stat;
    if (fstat(fd, &file_stat) != 0 || !S_ISREG(file_stat.st_mode)) {
        close(fd);
        return false;
    }
    FILE *file = fdopen(fd, "r");
    if (!file) {
        close(fd);
        return false;
    }
    size_t size = fread(content, 1, resolver_file_limit + 1, file);
    bool valid = !ferror(file) && size <= resolver_file_limit && !memchr(content, '\0', size);
    fclose(file);
    if (valid) content[size] = '\0';
    return valid;
}

static bool valid_server(char *value) {
    if (strlen(value) >= resolver_address_size) return false;
    unsigned char address[16];
    char *scope = strchr(value, '%');
    if (!scope) {
        return inet_pton(AF_INET, value, address) == 1 || inet_pton(AF_INET6, value, address) == 1;
    }
    *scope = '\0';
    bool valid = valid_linux_interface_name(scope + 1) && inet_pton(AF_INET6, value, address) == 1;
    *scope = '%';
    return valid;
}

bool read_linux_resolvers(struct linux_resolvers *resolvers) {
    char content[resolver_file_limit + 1];
    if (!read_resolver_file(content)) return false;
    char *lines = NULL;
    bool search_truncated = false;
    for (char *line = strtok_r(content, "\n", &lines); line; line = strtok_r(NULL, "\n", &lines)) {
        char *comment = strpbrk(line, "#;");
        if (comment) *comment = '\0';
        char *fields = NULL;
        const char *space = " \t\r";
        const char *directive = strtok_r(line, space, &fields);
        if (!directive) continue;
        if (strcmp(directive, "nameserver") == 0) {
            char *server = strtok_r(NULL, space, &fields);
            if (!server || !valid_server(server) || strtok_r(NULL, space, &fields) ||
                resolvers->server_count == resolver_entries) {
                resolvers->truncated = true;
            } else {
                strcpy(resolvers->servers[resolvers->server_count++], server);
            }
            continue;
        }
        bool single = strcmp(directive, "domain") == 0;
        if (!single && strcmp(directive, "search") != 0) continue;
        resolvers->domain_count = 0;
        search_truncated = false;
        for (const char *domain = strtok_r(NULL, space, &fields); domain; domain = strtok_r(NULL, space, &fields)) {
            size_t length = strlen(domain);
            if (length >= search_domain_size ||
                strspn(domain, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-") != length ||
                resolvers->domain_count == resolver_entries) {
                search_truncated = true;
            } else {
                strcpy(resolvers->domains[resolvers->domain_count++], domain);
            }
            if (single) break;
        }
    }
    resolvers->truncated |= search_truncated;
    return true;
}

void write_linux_resolver_fields(const struct linux_resolvers *resolvers) {
    printf("\"dns_servers\":[");
    for (size_t i = 0; i < resolvers->server_count; i++) {
        printf("%s\"%s\"", i ? "," : "", resolvers->servers[i]);
    }
    printf("],\"search_domains\":[");
    for (size_t i = 0; i < resolvers->domain_count; i++) {
        printf("%s\"%s\"", i ? "," : "", resolvers->domains[i]);
    }
    printf("]");
}
