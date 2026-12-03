#import <libproc.h>
#import <mach/mach.h>
#import <sys/resource.h>
#import <sys/statvfs.h>
#import <time.h>
#import <unistd.h>
#import <Foundation/Foundation.h>
#import <CoreBluetooth/CoreBluetooth.h>
#import <CoreWLAN/CoreWLAN.h>
#import <IOKit/IOKitLib.h>
#import <SystemConfiguration/SystemConfiguration.h>
#import "macos_bluetooth_window.h"
#include <arpa/inet.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <net/route.h>
#include <stddef.h>
#include <sys/socket.h>
#include <sys/sysctl.h>
#include <sys/time.h>

static NSDictionary *readingAt(NSString *module, NSString *metric, NSString *unit, NSInteger value, long long timestamp) {
    return @{
        @"module": module, @"subject": @"workstation", @"metric": metric, @"unit": unit,
        @"ts": @(timestamp), @"value": @(value), @"quality": @"good",
    };
}

static NSDictionary *reading(NSString *module, NSString *metric, NSString *unit, NSInteger value) {
    return readingAt(module, metric, unit, value, (long long)NSDate.date.timeIntervalSince1970);
}

static void appendWifi(NSMutableArray *rows, NSString *metric, NSString *unit, NSInteger value, long long timestamp) {
    [rows addObject:readingAt(@"wifi", metric, unit, value, timestamp)];
}

@interface BluetoothCounter : NSObject <CBCentralManagerDelegate> {
@public
    BluetoothWindow window;
}
@property CBCentralManager *manager;
@property CBCentralManager *startupAlternate;
@property NSUInteger count;
@property NSDictionary<NSUUID *, NSString *> *allowed;
@property NSMutableDictionary<NSString *, NSDictionary *> *matched;
@property NSUUID *connectionIdentifier;
@property NSString *connectionStatus;
- (CBCentralManager *)newStartupManager;
- (void)checkReadinessAt:(NSTimeInterval)now;
@end

static NSTimeInterval bluetoothUptime(void) {
    return (NSTimeInterval)clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / NSEC_PER_SEC;
}

static NSString *bluetoothConnectionState(CBPeripheral *peripheral) {
    if (!peripheral) return @"peripheral-not-known";
    switch (peripheral.state) {
        case CBPeripheralStateDisconnected: return @"disconnected";
        case CBPeripheralStateConnecting: return @"connecting";
        case CBPeripheralStateConnected: return @"connected";
        case CBPeripheralStateDisconnecting: return @"disconnecting";
    }
    return @"unknown";
}

@implementation BluetoothCounter
- (CBCentralManager *)newStartupManager {
    return [[CBCentralManager alloc] initWithDelegate:self queue:nil
        options:@{CBCentralManagerOptionShowPowerAlertKey: @NO}];
}
- (void)checkReadinessAt:(NSTimeInterval)now {
    CBCentralManager *selected = self.manager;
    CBManagerState state = selected.state;
    if (!window.observing && self.startupAlternate &&
        state != CBManagerStateUnauthorized && state != CBManagerStateUnsupported) {
        CBManagerState alternateState = self.startupAlternate.state;
        if (alternateState == CBManagerStateUnauthorized || alternateState == CBManagerStateUnsupported) {
            state = alternateState;
        } else if (state != CBManagerStatePoweredOn && alternateState == CBManagerStatePoweredOn) {
            selected = self.startupAlternate;
            state = alternateState;
        } else if (state == CBManagerStateUnknown) {
            state = alternateState;
        }
    }
    if (!bluetoothWindowUpdate(&window, state, now)) return;
    CBCentralManager *unused = selected == self.manager ? self.startupAlternate : self.manager;
    unused.delegate = nil;
    self.manager = selected;
    self.startupAlternate = nil;
    if (self.connectionIdentifier) {
        CBPeripheral *peripheral = [selected retrievePeripheralsWithIdentifiers:@[self.connectionIdentifier]].firstObject;
        if (peripheral && ![peripheral.identifier isEqual:self.connectionIdentifier]) peripheral = nil;
        self.connectionStatus = bluetoothConnectionState(peripheral);
    } else {
        [selected scanForPeripheralsWithServices:nil options:nil];
    }
}
- (void)centralManagerDidUpdateState:(CBCentralManager *)manager {
    if (manager == self.manager || manager == self.startupAlternate) [self checkReadinessAt:bluetoothUptime()];
}
- (void)centralManager:(CBCentralManager *)manager didDiscoverPeripheral:(CBPeripheral *)peripheral
    advertisementData:(NSDictionary *)advertisementData RSSI:(NSNumber *)RSSI {
    if (manager != self.manager || !bluetoothWindowAcceptsDiscovery(window, bluetoothUptime())) return;
    self.count++;
    NSString *equipment = self.allowed[peripheral.identifier];
    if (!equipment) return;
    long long stamp = (long long)NSDate.date.timeIntervalSince1970;
    NSMutableDictionary *sample = [NSMutableDictionary dictionaryWithDictionary:@{@"id": equipment, @"ts": @(stamp)}];
    if (RSSI.integerValue >= -127 && RSSI.integerValue < 0) sample[@"rssi"] = RSSI;
    NSNumber *connectable = advertisementData[CBAdvertisementDataIsConnectable];
    if (connectable) sample[@"connectable"] = @([connectable boolValue]);
    self.matched[equipment] = sample;
}
@end

static BOOL validInterfaceName(NSString *name) {
    if (!name.length || name.length > 15) return NO;
    NSCharacterSet *allowed = [NSCharacterSet characterSetWithCharactersInString:@"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-"];
    return [name rangeOfCharacterFromSet:allowed.invertedSet].location == NSNotFound;
}

static NSArray<NSString *> *boundedInterfaceNames(NSSet<NSString *> *names) {
    NSArray<NSString *> *sorted = [[names allObjects] sortedArrayUsingSelector:@selector(compare:)];
    return sorted.count <= 32 ? sorted : [sorted subarrayWithRange:NSMakeRange(0, 32)];
}

static const void *ipBytes(const struct sockaddr *address) {
    if (address->sa_family == AF_INET && address->sa_len >= sizeof(struct sockaddr_in)) {
        return &((const struct sockaddr_in *)address)->sin_addr;
    }
    if (address->sa_family == AF_INET6 && address->sa_len >= sizeof(struct sockaddr_in6)) {
        return &((const struct sockaddr_in6 *)address)->sin6_addr;
    }
    return NULL;
}

static NSNumber *prefixLength(const struct sockaddr *netmask, int family) {
    BOOL v4 = family == AF_INET;
    NSNumber *prefix = nil;
    if (netmask && (netmask->sa_family == AF_UNSPEC || netmask->sa_family == family)) {
        // Darwin may return a compact sockaddr with the zero mask tail omitted.
        size_t first = v4 ? offsetof(struct sockaddr_in, sin_addr) : offsetof(struct sockaddr_in6, sin6_addr);
        size_t length = v4 ? 4 : 16;
        uint8_t mask[16] = {0};
        if (netmask->sa_len > first) {
            size_t provided = MIN(length, netmask->sa_len - first);
            memcpy(mask, (const uint8_t *)netmask + first, provided);
        }
        NSUInteger bits = 0;
        BOOL gap = NO;
        BOOL contiguous = YES;
        for (size_t offset = 0; offset < length; offset++) {
            for (uint8_t bit = 0x80; bit; bit >>= 1) {
                if (mask[offset] & bit) {
                    if (gap) contiguous = NO;
                    bits++;
                } else {
                    gap = YES;
                }
            }
        }
        if (contiguous) prefix = @(bits);
    }
    return prefix;
}

static NSDictionary *interfaceAddress(const struct sockaddr *address, const struct sockaddr *netmask) {
    if (!address) return nil;
    const void *bytes = ipBytes(address);
    char rendered[INET6_ADDRSTRLEN];
    if (!bytes || !inet_ntop(address->sa_family, bytes, rendered, sizeof(rendered))) return nil;
    BOOL v4 = address->sa_family == AF_INET;
    NSNumber *prefix = prefixLength(netmask, address->sa_family);
    return @{@"family": v4 ? @"IPv4" : @"IPv6", @"address": @(rendered), @"prefix_length": prefix ?: NSNull.null};
}

static NSString *configurationIP(id value, int family) {
    if (![value isKindOfClass:NSString.class]) return nil;
    NSArray<NSString *> *parts = [value componentsSeparatedByString:@"%"];
    if (parts.count > 2 || (parts.count == 2 && !validInterfaceName(parts[1]))) return nil;
    uint8_t bytes[16];
    if (family != AF_INET && inet_pton(AF_INET6, parts[0].UTF8String, bytes) == 1) return value;
    if (family != AF_INET6 && parts.count == 1 && inet_pton(AF_INET, parts[0].UTF8String, bytes) == 1) return value;
    return nil;
}

static void addGateway(NSMutableArray *rows, NSDictionary *configuration, int family) {
    if (![configuration isKindOfClass:NSDictionary.class]) return;
    NSString *address = configurationIP(configuration[@"Router"], family);
    id interface = configuration[@"PrimaryInterface"];
    if (!address) return;
    BOOL named = [interface isKindOfClass:NSString.class] && validInterfaceName(interface);
    [rows addObject:@{@"family": family == AF_INET ? @"IPv4" : @"IPv6", @"address": address,
                       @"interface": named ? interface : NSNull.null}];
}

static NSArray *dnsValues(id values, BOOL domains, BOOL *truncated) {
    NSMutableArray *out = [NSMutableArray array];
    if (![values isKindOfClass:NSArray.class]) return out;
    NSCharacterSet *domainChars = [NSCharacterSet characterSetWithCharactersInString:@"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._"];
    for (id value in values) {
        if (![value isKindOfClass:NSString.class] || ![value length] || [value length] > 253) continue;
        BOOL valid = domains ? [value rangeOfCharacterFromSet:domainChars.invertedSet].location == NSNotFound
                             : configurationIP(value, AF_UNSPEC) != nil;
        if (valid && ![out containsObject:value]) {
            if (out.count == 8) {
                *truncated = YES;
                break;
            }
            [out addObject:value];
        }
    }
    return out;
}

static NSDictionary *networkConfiguration(void) {
    struct ifaddrs *entries = NULL;
    if (getifaddrs(&entries) != 0) return @{@"status": @"interface-query-failed", @"rows": @[]};
    NSMutableDictionary<NSString *, NSMutableDictionary *> *interfaces = [NSMutableDictionary dictionary];
    BOOL truncated = NO;
    for (const struct ifaddrs *entry = entries; entry; entry = entry->ifa_next) {
        if (!entry->ifa_name || (entry->ifa_flags & IFF_LOOPBACK)) continue;
        NSString *name = @(entry->ifa_name);
        if (!validInterfaceName(name)) continue;
        NSMutableDictionary *row = interfaces[name];
        if (!row) {
            if (interfaces.count == 32) {
                truncated = YES;
                continue;
            }
            NSString *link = !(entry->ifa_flags & IFF_UP) ? @"down" : (entry->ifa_flags & IFF_RUNNING) ? @"running" : @"up";
            row = [@{@"name": name, @"link": link, @"addresses": [NSMutableArray array]} mutableCopy];
            interfaces[name] = row;
        }
        NSDictionary *address = interfaceAddress(entry->ifa_addr, entry->ifa_netmask);
        NSMutableArray *addresses = row[@"addresses"];
        if (address && ![addresses containsObject:address]) {
            if (addresses.count < 8) [addresses addObject:address];
            else truncated = YES;
        }
    }
    freeifaddrs(entries);
    NSMutableArray *rows = [NSMutableArray array];
    for (NSString *name in [[interfaces allKeys] sortedArrayUsingSelector:@selector(compare:)]) [rows addObject:interfaces[name]];
    NSArray *keys = @[@"State:/Network/Global/IPv4", @"State:/Network/Global/IPv6", @"State:/Network/Global/DNS"];
    SCDynamicStoreRef store = SCDynamicStoreCreate(NULL, CFSTR("Overwatch"), NULL, NULL);
    NSDictionary *configuration = store ? CFBridgingRelease(SCDynamicStoreCopyMultiple(store, (__bridge CFArrayRef)keys, NULL)) : nil;
    if (store) CFRelease(store);
    NSMutableArray *gateways = [NSMutableArray array];
    addGateway(gateways, configuration[keys[0]], AF_INET);
    addGateway(gateways, configuration[keys[1]], AF_INET6);
    NSDictionary *dns = configuration[keys[2]];
    if (![dns isKindOfClass:NSDictionary.class]) dns = nil;
    NSArray *servers = dnsValues(dns[@"ServerAddresses"], NO, &truncated);
    NSArray *domains = dnsValues(dns[@"SearchDomains"], YES, &truncated);
    return @{@"version": @1, @"status": @"ready", @"rows": rows, @"gateways": gateways, @"dns_servers": servers,
             @"search_domains": domains, @"configuration": configuration ? @"ready" : @"unavailable", @"truncated": @(truncated)};
}

static BOOL routeAddresses(const uint8_t *bytes, size_t size, int slots, struct sockaddr_storage addresses[RTAX_MAX]) {
    size_t offset = 0;
    for (int slot = 0; slot < RTAX_MAX; slot++) {
        if (!(slots & (1 << slot))) continue;
        if (offset >= size) return NO;
        size_t length = bytes[offset];
        // The Darwin routing ABI uses 32-bit alignment, including empty masks.
        size_t padded = length ? (length + 3) & ~(size_t)3 : 4;
        if (padded > size - offset || length > sizeof(addresses[slot])) return NO;
        memcpy(&addresses[slot], bytes + offset, length);
        offset += padded;
    }
    return YES;
}

static NSString *routeIP(const struct sockaddr *address) {
    const void *bytes = ipBytes(address);
    if (!bytes) return nil;
    struct in6_addr ipv6;
    if (address->sa_family == AF_INET6) {
        memcpy(&ipv6, bytes, sizeof(ipv6));
        if (IN6_IS_ADDR_LINKLOCAL(&ipv6) || IN6_IS_ADDR_MC_LINKLOCAL(&ipv6)) {
            // The interface is returned separately from Darwin's embedded IPv6 zone.
            ipv6.s6_addr[2] = ipv6.s6_addr[3] = 0;
        }
        bytes = &ipv6;
    }
    char rendered[INET6_ADDRSTRLEN];
    return inet_ntop(address->sa_family, bytes, rendered, sizeof(rendered)) ? @(rendered) : nil;
}

static NSDictionary *routeRow(const struct rt_msghdr2 *header, struct sockaddr_storage addresses[RTAX_MAX]) {
    const struct sockaddr *destination = (const struct sockaddr *)&addresses[RTAX_DST];
    const struct sockaddr *gateway = (const struct sockaddr *)&addresses[RTAX_GATEWAY];
    if (destination->sa_family != AF_INET && destination->sa_family != AF_INET6) return nil;
    NSString *address = routeIP(destination);
    if (!address) return nil;
    BOOL v4 = destination->sa_family == AF_INET;
    NSNumber *prefix = header->rtm_flags & RTF_HOST ? @(v4 ? 32 : 128) :
        prefixLength((const struct sockaddr *)&addresses[RTAX_NETMASK], destination->sa_family);
    if (!(header->rtm_addrs & RTA_NETMASK) && !(header->rtm_flags & RTF_HOST) &&
        ![address isEqualToString:v4 ? @"0.0.0.0" : @"::"]) prefix = nil;
    NSString *nextHop = (header->rtm_flags & RTF_GATEWAY) && gateway->sa_family == destination->sa_family ? routeIP(gateway) : nil;
    char interface[IF_NAMESIZE];
    NSString *name = if_indextoname(header->rtm_index, interface) ? @(interface) : nil;
    NSString *state = @"inactive";
    if (header->rtm_flags & RTF_BLACKHOLE) state = @"blackhole";
    else if (header->rtm_flags & RTF_REJECT) state = @"reject";
    else if (header->rtm_flags & RTF_UP) state = @"active";
    return @{@"family": v4 ? @"IPv4" : @"IPv6", @"destination": address, @"prefix_length": prefix ?: NSNull.null,
             @"gateway": nextHop ?: NSNull.null, @"interface": validInterfaceName(name) ? name : NSNull.null,
             @"scoped": @((BOOL)((header->rtm_flags & RTF_IFSCOPE) != 0)), @"state": state};
}

static NSDictionary *networkRoutes(void) {
    NSDictionary *unavailable = @{@"status": @"route-query-failed", @"rows": @[]};
    int mib[] = {CTL_NET, PF_ROUTE, 0, AF_UNSPEC, NET_RT_DUMP2, 0};
    size_t size = 0;
    size_t limit = 2 * 1024 * 1024;
    if (sysctl(mib, 6, NULL, &size, NULL, 0) || size > limit) return unavailable;
    size = MIN(limit, size + size / 2);
    NSMutableData *buffer = [NSMutableData dataWithLength:size];
    if (size && sysctl(mib, 6, buffer.mutableBytes, &size, NULL, 0)) return unavailable;
    NSMutableArray *rows = [NSMutableArray array];
    const uint8_t *bytes = buffer.bytes;
    BOOL truncated = NO;
    for (size_t offset = 0; offset < size;) {
        struct rt_msghdr2 header;
        if (size - offset < sizeof(header)) return unavailable;
        memcpy(&header, bytes + offset, sizeof(header));
        if (header.rtm_msglen < sizeof(header) || header.rtm_msglen > size - offset) return unavailable;
        const uint8_t *items = bytes + offset + sizeof(header);
        offset += header.rtm_msglen;
        if (header.rtm_version != RTM_VERSION || (header.rtm_flags & RTF_LLINFO) ||
            ((header.rtm_flags & RTF_WASCLONED) && (header.rtm_parentflags & RTF_PRCLONING))) continue;
        struct sockaddr_storage addresses[RTAX_MAX] = {0};
        if (!routeAddresses(items, header.rtm_msglen - sizeof(header), header.rtm_addrs, addresses)) return unavailable;
        NSDictionary *row = routeRow(&header, addresses);
        if (!row) continue;
        if (rows.count == 128) {
            truncated = YES;
            break;
        }
        [rows addObject:row];
    }
    return @{@"version": @1, @"status": @"ready", @"rows": rows, @"truncated": @(truncated)};
}

static NSDictionary *trafficCounters(NSSet<NSString *> *active) {
    if (!active.count || active.count > 32) return nil;
    struct timeval boot = {0};
    size_t bootSize = sizeof(boot);
    struct timespec stamp = {0};
    if (sysctlbyname("kern.boottime", &boot, &bootSize, NULL, 0) ||
        clock_gettime(CLOCK_MONOTONIC_RAW, &stamp) || boot.tv_sec <= 0) return nil;
    int mib[] = {CTL_NET, PF_ROUTE, 0, 0, NET_RT_IFLIST2, 0};
    size_t size = 0;
    if (sysctl(mib, 6, NULL, &size, NULL, 0) || !size || size > 2 * 1024 * 1024) return nil;
    NSMutableData *buffer = [NSMutableData dataWithLength:size];
    if (sysctl(mib, 6, buffer.mutableBytes, &size, NULL, 0)) return nil;
    const uint8_t *bytes = buffer.bytes;
    NSMutableDictionary *rows = [NSMutableDictionary dictionary];
    for (size_t offset = 0; offset < size;) {
        struct { uint16_t length; uint8_t version; uint8_t type; } header;
        if (size - offset < sizeof(header)) return nil;
        memcpy(&header, bytes + offset, sizeof(header));
        if (header.length < sizeof(header) || header.length > size - offset) return nil;
        if (header.version == RTM_VERSION && header.type == RTM_IFINFO2 && header.length >= sizeof(struct if_msghdr2)) {
            struct if_msghdr2 info;
            memcpy(&info, bytes + offset, sizeof(info));
            char name[IF_NAMESIZE];
            if (if_indextoname(info.ifm_index, name)) {
                NSString *label = @(name);
                if ([active containsObject:label]) {
                    if (info.ifm_data.ifi_ibytes > INT64_MAX || info.ifm_data.ifi_obytes > INT64_MAX) return nil;
                    rows[label] = @[@(info.ifm_index), @(info.ifm_data.ifi_ibytes), @(info.ifm_data.ifi_obytes)];
                }
            }
        }
        offset += header.length;
    }
    if (rows.count != active.count) return nil;
    return @{@"boot": @(boot.tv_sec * 1000000LL + boot.tv_usec), @"milliseconds": @(stamp.tv_sec * 1000LL + stamp.tv_nsec / 1000000), @"interfaces": rows};
}

static NSDictionary *network(NSString *selected, BOOL discovery) {
    struct ifaddrs *entries = NULL;
    if (getifaddrs(&entries) != 0) {
        return @{@"status": @"interface-query-failed", @"rows": @[]};
    }
    NSMutableSet *active = [NSMutableSet set];
    NSMutableSet *available = [NSMutableSet set];
    for (struct ifaddrs *entry = entries; entry; entry = entry->ifa_next) {
        if ((entry->ifa_flags & IFF_LOOPBACK) || !entry->ifa_name) continue;
        NSString *name = @(entry->ifa_name);
        if (validInterfaceName(name)) [available addObject:name];
        if (entry->ifa_addr && (entry->ifa_flags & (IFF_UP | IFF_RUNNING)) == (IFF_UP | IFF_RUNNING)
            && (entry->ifa_addr->sa_family == AF_INET || entry->ifa_addr->sa_family == AF_INET6)) {
            [active addObject:name];
        }
    }
    freeifaddrs(entries);
    if (discovery) return @{@"version":@1, @"status":@"ready", @"rows":boundedInterfaceNames(available)};
    if (selected && ![available containsObject:selected]) return @{@"status":@"interface-selection-unavailable", @"rows":@[]};
    if (selected) [active intersectSet:[NSSet setWithObject:selected]];
    NSMutableDictionary *result = [@{@"status": @"ready", @"rows": @[reading(@"network", @"interfaces_up", @"count", active.count)]} mutableCopy];
    NSDictionary *counters = trafficCounters(active);
    if (counters) result[@"counters"] = counters;
    return result;
}

static NSDictionary *wifiSurvey(NSString *selected, BOOL scan) {
    CWWiFiClient *client = CWWiFiClient.sharedWiFiClient;
    CWInterface *interface = selected ? [client interfaceWithName:selected] : client.interface;
    NSString *name = interface.interfaceName;
    NSString *status = @"wifi-unavailable";
    NSMutableArray *rows = [NSMutableArray array];
    NSUInteger discarded = 0;
    if (selected && ![name isEqualToString:selected]) {
        status = @"interface-selection-unavailable";
    } else if (interface.powerOn) {
        NSSet<CWNetwork *> *networks = scan ? [interface scanForNetworksWithName:nil includeHidden:NO error:nil]
                                            : interface.cachedScanResults;
        if (!networks) {
            status = scan ? @"scan-unavailable" : @"cache-unavailable";
        } else if (networks.count > 512) {
            status = @"survey-record-limit";
        } else {
            NSUInteger counts[3][234] = {0};
            for (CWNetwork *network in networks) {
                CWChannel *channel = network.wlanChannel;
                NSInteger number = channel.channelNumber;
                switch (channel.channelBand) {
                    case kCWChannelBand2GHz:
                        if (number >= 1 && number <= 14) { counts[0][number]++; continue; }
                        break;
                    case kCWChannelBand5GHz:
                        if ((number >= 32 && number <= 177) || (number >= 182 && number <= 196)) {
                            counts[1][number]++;
                            continue;
                        }
                        break;
                    case kCWChannelBand6GHz:
                        if (number >= 1 && number <= 233) { counts[2][number]++; continue; }
                        break;
                    default: break;
                }
                discarded++;
            }
            const int bands[] = {2, 5, 6};
            for (NSUInteger band = 0; band < 3; band++) {
                for (NSUInteger channel = 1; channel < 234; channel++) {
                    NSUInteger records = counts[band][channel];
                    if (records) [rows addObject:@{@"band": @(bands[band]), @"channel": @(channel), @"records": @(records)}];
                }
            }
            status = rows.count ? @"ready" : @"empty";
        }
    }
    id label = selected ?: (validInterfaceName(name) ? (id)name : NSNull.null);
    return @{@"version": @1, @"status": status, @"interface": label, @"rows": rows,
             @"read_at": @((long long)NSDate.date.timeIntervalSince1970), @"discarded_records": @(discarded)};
}

static NSDictionary *wifi(NSDictionary<NSString *, NSNumber *> *allowed, NSString *selected) {
    CWWiFiClient *client = CWWiFiClient.sharedWiFiClient;
    CWInterface *interface = selected ? [client interfaceWithName:selected] : client.interface;
    if (selected && ![interface.interfaceName isEqualToString:selected]) {
        return @{@"status":@"interface-selection-unavailable", @"rows":@[]};
    }
    if (!interface || !interface.powerOn) {
        return @{@"status": @"wifi-unavailable", @"rows": @[]};
    }
    NSString *before = allowed.count ? interface.bssid.lowercaseString : nil;
    NSInteger rssi = interface.rssiValue;
    if (rssi >= 0 || rssi < -127) {
        return @{@"status": @"associated-signal-unavailable", @"rows": @[]};
    }
    long long stamp = (long long)NSDate.date.timeIntervalSince1970;
    NSMutableArray *rows = [NSMutableArray array];
    appendWifi(rows, @"signal", @"dBm", rssi, stamp);
    NSInteger noise = interface.noiseMeasurement;
    if (noise >= -127 && noise < 0) {
        appendWifi(rows, @"noise", @"dBm", noise, stamp);
    }
    CWChannel *channel = interface.wlanChannel;
    if (channel.channelNumber > 0 && channel.channelNumber <= 233) {
        appendWifi(rows, @"channel", @"channel", channel.channelNumber, stamp);
        switch (channel.channelBand) {
            case kCWChannelBand2GHz: appendWifi(rows, @"channel_band", @"band", 2, stamp); break;
            case kCWChannelBand5GHz: appendWifi(rows, @"channel_band", @"band", 5, stamp); break;
            case kCWChannelBand6GHz: appendWifi(rows, @"channel_band", @"band", 6, stamp); break;
            default: break;
        }
        switch (channel.channelWidth) {
            case kCWChannelWidth20MHz: appendWifi(rows, @"channel_width", @"MHz", 20, stamp); break;
            case kCWChannelWidth40MHz: appendWifi(rows, @"channel_width", @"MHz", 40, stamp); break;
            case kCWChannelWidth80MHz: appendWifi(rows, @"channel_width", @"MHz", 80, stamp); break;
            case kCWChannelWidth160MHz: appendWifi(rows, @"channel_width", @"MHz", 160, stamp); break;
            default: break;
        }
    }
    double rate = interface.transmitRate;
    if (rate > 0 && rate <= 100000) {
        appendWifi(rows, @"link_rate", @"Mbps", lround(rate), stamp);
    }
    CWPHYMode mode = interface.activePHYMode;
    if (mode >= kCWPHYMode11a && mode <= kCWPHYMode11ax) {
        appendWifi(rows, @"phy_mode", @"corewlan-phy", mode, stamp);
    }
    CWSecurity security = interface.security;
    if (security >= kCWSecurityNone && security <= kCWSecurityOWETransition) {
        appendWifi(rows, @"security_mode", @"corewlan-security", security, stamp);
    }
    if (!allowed.count) return @{@"status": @"ready", @"rows": rows};
    NSNumber *binding = before ? allowed[before] : nil;
    NSString *name = nil;
    NSString *device = nil;
    if (binding) {
        name = interface.ssid;
        device = interface.interfaceName;
    }
    NSString *after = interface.bssid.lowercaseString;
    if (!before || !after || ![before isEqualToString:after]) {
        return @{@"status": @"ready", @"rows": rows, @"identity": @{@"status": @"identifier-unavailable"}};
    }
    if (!binding) {
        return @{@"status": @"ready", @"rows": rows, @"identity": @{@"status": @"unregistered"}};
    }
    NSMutableDictionary *identity = [@{@"status": @"matched", @"binding": binding} mutableCopy];
    if (name.length && [name lengthOfBytesUsingEncoding:NSUTF8StringEncoding] <= 32 &&
        [name rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location == NSNotFound) {
        identity[@"network_name"] = name;
    }
    NSRegularExpression *interfaceName = [NSRegularExpression regularExpressionWithPattern:@"^[A-Za-z0-9_.-]{1,16}$" options:0 error:nil];
    if (device && [interfaceName numberOfMatchesInString:device options:0 range:NSMakeRange(0,device.length)] == 1) {
        identity[@"interface"] = device;
    }
    return @{@"status": @"ready", @"rows": rows, @"identity": identity};
}

static NSDictionary<NSString *, NSNumber *> *wifiAllowlist(void) {
    unsigned char bytes[4097];
    size_t length = fread(bytes, 1, sizeof(bytes), stdin);
    if (ferror(stdin) || length == 0 || length == sizeof(bytes)) return nil;
    id decoded = [NSJSONSerialization JSONObjectWithData:[NSData dataWithBytes:bytes length:length] options:0 error:nil];
    if (![decoded isKindOfClass:NSArray.class] || [decoded count] == 0 || [decoded count] > 32) return nil;
    NSMutableDictionary *allowed = [NSMutableDictionary dictionary];
    NSRegularExpression *bssid = [NSRegularExpression regularExpressionWithPattern:@"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$" options:0 error:nil];
    for (id row in decoded) {
        if (![row isKindOfClass:NSDictionary.class] || [row count] != 2) return nil;
        NSString *address = row[@"bssid"];
        NSNumber *binding = row[@"id"];
        if (![address isKindOfClass:NSString.class] || ![binding isKindOfClass:NSNumber.class] ||
            [bssid numberOfMatchesInString:address options:0 range:NSMakeRange(0,address.length)] != 1 ||
            binding.longLongValue < 1 || allowed[address]) return nil;
        allowed[address] = binding;
    }
    return allowed;
}

static NSDictionary<NSUUID *, NSString *> *bluetoothAllowlist(void) {
    unsigned char bytes[4097];
    size_t length = fread(bytes, 1, sizeof(bytes), stdin);
    if (ferror(stdin) || length == 0 || length == sizeof(bytes)) return nil;
    NSData *input = [NSData dataWithBytes:bytes length:length];
    id decoded = [NSJSONSerialization JSONObjectWithData:input options:0 error:nil];
    if (![decoded isKindOfClass:NSArray.class] || [decoded count] > 16) return nil;
    NSMutableDictionary *allowed = [NSMutableDictionary dictionary];
    NSRegularExpression *identifier = [NSRegularExpression regularExpressionWithPattern:@"^[A-Za-z0-9_-]{1,32}$" options:0 error:nil];
    for (id row in decoded) {
        if (![row isKindOfClass:NSDictionary.class]) return nil;
        NSString *raw = row[@"peripheral"];
        NSString *equipment = row[@"id"];
        if (![raw isKindOfClass:NSString.class] || ![equipment isKindOfClass:NSString.class] ||
            [identifier numberOfMatchesInString:equipment options:0 range:NSMakeRange(0, equipment.length)] != 1) return nil;
        NSUUID *uuid = [[NSUUID alloc] initWithUUIDString:raw];
        if (!uuid || allowed[uuid]) return nil;
        allowed[uuid] = equipment;
    }
    return allowed;
}

static NSDictionary *bluetooth(NSDictionary<NSUUID *, NSString *> *allowed, NSUUID *connectionIdentifier) {
    BluetoothCounter *counter = [BluetoothCounter new];
    counter.allowed = allowed;
    counter.connectionIdentifier = connectionIdentifier;
    counter.matched = [NSMutableDictionary dictionary];
    counter->window = bluetoothWindow(bluetoothUptime());
    counter.manager = [counter newStartupManager];
    while (true) {
        // The readiness property can already be resolved when a callback is delayed.
        if (!counter->window.observing) {
            [counter checkReadinessAt:bluetoothUptime()];
            if (bluetoothWindowRetryStartup(&counter->window, bluetoothUptime())) {
                counter.startupAlternate = [counter newStartupManager];
                [counter checkReadinessAt:bluetoothUptime()];
            }
        }
        if (counter.connectionStatus || counter->window.interrupted || counter->window.state == CBManagerStateUnsupported ||
            counter->window.state == CBManagerStateUnauthorized) break;
        NSTimeInterval remaining = counter->window.deadline - bluetoothUptime();
        if (remaining <= 0) break;
        NSTimeInterval wait = counter->window.observing ? remaining : MIN(remaining, 0.1);
        if (CFRunLoopRunInMode(kCFRunLoopDefaultMode, wait, true) == kCFRunLoopRunFinished) {
            if (counter->window.observing) break;
            [NSThread sleepForTimeInterval:MIN(wait, 0.02)];
        }
    }
    NSString *status = bluetoothWindowStatus(counter->window, bluetoothUptime());
    if (connectionIdentifier) {
        if (counter.connectionStatus) {
            return @{@"status": @"ready", @"rows": @[], @"connection": counter.connectionStatus};
        }
        return @{@"status": status, @"rows": @[]};
    }
    if ([status isEqualToString:@"ready"] && !counter.manager.isScanning) {
        status = @"bluetooth-scan-incomplete";
    }
    if (counter.manager.isScanning && counter.manager.state == CBManagerStatePoweredOn) {
        [counter.manager stopScan];
    }
    if (![status isEqualToString:@"ready"]) {
        return @{@"status": status, @"rows": @[], @"matches": @[]};
    }
    return @{@"status": @"ready", @"rows": @[reading(@"bluetooth", @"advertisements", @"count", counter.count)],
             @"matches": counter.matched.allValues, @"startup_retried": @(counter->window.startupRetried)};
}

static NSDictionary *resources(void) {
    NSMutableDictionary *sample = [@{
        @"monotonic_ns": @(clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)),
        @"host_memory_bytes": @(NSProcessInfo.processInfo.physicalMemory)
    } mutableCopy];
    struct rusage_info_v2 usage = {0};
    if (proc_pid_rusage(getppid(), RUSAGE_INFO_V2, (rusage_info_t *)&usage) == 0) {
        sample[@"collector_started"] = @(usage.ri_proc_start_abstime);
        sample[@"collector_cpu_ns"] = @(usage.ri_user_time + usage.ri_system_time);
        sample[@"collector_resident_bytes"] = @(usage.ri_resident_size);
        sample[@"collector_footprint_bytes"] = @(usage.ri_phys_footprint);
    }
    mach_port_t host = mach_host_self();
    host_cpu_load_info_data_t cpu;
    mach_msg_type_number_t count = HOST_CPU_LOAD_INFO_COUNT;
    if (host_statistics(host, HOST_CPU_LOAD_INFO, (host_info_t)&cpu, &count) == KERN_SUCCESS) {
        sample[@"host_cpu_ticks"] = @[@(cpu.cpu_ticks[CPU_STATE_USER]), @(cpu.cpu_ticks[CPU_STATE_SYSTEM]),
            @(cpu.cpu_ticks[CPU_STATE_NICE]), @(cpu.cpu_ticks[CPU_STATE_IDLE])];
    }
    vm_statistics64_data_t vm;
    count = HOST_VM_INFO64_COUNT;
    vm_size_t pageSize = 0;
    if (host_page_size(host, &pageSize) == KERN_SUCCESS &&
        host_statistics64(host, HOST_VM_INFO64, (host_info64_t)&vm, &count) == KERN_SUCCESS) {
        sample[@"memory_wired_bytes"] = @((uint64_t)vm.wire_count * pageSize);
        sample[@"memory_compressed_bytes"] = @((uint64_t)vm.compressor_page_count * pageSize);
    }
    mach_port_deallocate(mach_task_self(), host);
    unsigned char bytes[4097];
    size_t length = fread(bytes, 1, sizeof(bytes), stdin);
    if (length && length < sizeof(bytes) && !ferror(stdin)) {
        NSData *input = [NSData dataWithBytes:bytes length:length];
        id value = [NSJSONSerialization JSONObjectWithData:input options:NSJSONReadingFragmentsAllowed error:nil];
        if ([value isKindOfClass:NSString.class] && [value hasPrefix:@"/"]) {
            const char *path = [value fileSystemRepresentation];
            struct statvfs volume;
            if (path && statvfs(path, &volume) == 0) {
                sample[@"volume_bytes"] = @((uint64_t)volume.f_blocks * volume.f_frsize);
                sample[@"volume_available_bytes"] = @((uint64_t)volume.f_bavail * volume.f_frsize);
            }
        }
    }
    return sample;
}

static NSDictionary *radio(void) {
    io_iterator_t devices = IO_OBJECT_NULL;
    kern_return_t result = IOServiceGetMatchingServices(kIOMainPortDefault,
        IOServiceMatching("IOUSBHostDevice"), &devices);
    if (result != KERN_SUCCESS) {
        return @{@"status": @"usb-query-unavailable", @"rtl_candidates": @0, @"airspy_candidates": @0, @"live_sampling": @NO};
    }
    NSUInteger rtlCandidates = 0;
    NSUInteger airspyCandidates = 0;
    io_service_t device;
    while ((device = IOIteratorNext(devices)) != IO_OBJECT_NULL) {
        NSNumber *vendor = CFBridgingRelease(IORegistryEntryCreateCFProperty(device, CFSTR("idVendor"), kCFAllocatorDefault, 0));
        NSNumber *product = CFBridgingRelease(IORegistryEntryCreateCFProperty(device, CFSTR("idProduct"), kCFAllocatorDefault, 0));
        if (vendor.unsignedIntValue == 0x0bda && (product.unsignedIntValue == 0x2832 || product.unsignedIntValue == 0x2838)) {
            rtlCandidates++;
        }
        if (vendor.unsignedIntValue == 0x1d50 && product.unsignedIntValue == 0x60a1) {
            airspyCandidates++;
        }
        IOObjectRelease(device);
    }
    IOObjectRelease(devices);
    NSString *status = @"no-known-rtl-usb-id";
    if (rtlCandidates > 0) status = @"possible-rtl-receiver";
    else if (airspyCandidates > 0) status = @"possible-airspy-receiver";
    return @{@"status": status, @"rtl_candidates": @(rtlCandidates), @"airspy_candidates": @(airspyCandidates),
             @"live_sampling": @NO};
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc < 2 || argc > 3) return 64;
        NSString *module = @(argv[1]);
        NSString *selected = argc==3 ? @(argv[2]) : nil;
        BOOL scan = [module isEqualToString:@"wifi-survey-scan"];
        BOOL survey = scan || [module isEqualToString:@"wifi-survey-cache"];
        if (selected && (!validInterfaceName(selected) || (!survey && ![@[@"wifi", @"wifi-registered", @"network"] containsObject:module]))) return 64;
        NSDictionary *result = nil;
        if (survey) result = wifiSurvey(selected,scan);
        if ([module isEqualToString:@"wifi"]) result = wifi(nil,selected);
        if ([module isEqualToString:@"wifi-interfaces"]) {
            NSMutableSet *names = [NSMutableSet set];
            for (NSString *name in [CWWiFiClient.sharedWiFiClient interfaceNames]) {
                if (validInterfaceName(name)) [names addObject:name];
            }
            result = @{@"version":@1, @"status":@"ready", @"rows":boundedInterfaceNames(names)};
        }
        if ([module isEqualToString:@"wifi-registered"]) {
            NSDictionary *allowed = wifiAllowlist();
            if (!allowed) return 65;
            result = wifi(allowed,selected);
        }
        if ([module isEqualToString:@"bluetooth"]) result = bluetooth(nil,nil);
        if ([module isEqualToString:@"bluetooth-registered"]) {
            NSDictionary *allowed = bluetoothAllowlist();
            if (!allowed) return 65;
            result = bluetooth(allowed,nil);
        }
        if ([module isEqualToString:@"bluetooth-connection"]) {
            NSDictionary *allowed = bluetoothAllowlist();
            if (allowed.count != 1) return 65;
            result = bluetooth(nil,allowed.allKeys.firstObject);
        }
        if ([module isEqualToString:@"network"]) result = network(selected,NO);
        if ([module isEqualToString:@"network-interfaces"]) result = network(nil,YES);
        if ([module isEqualToString:@"network-configuration"]) result = networkConfiguration();
        if ([module isEqualToString:@"network-routes"]) result = networkRoutes();
        if ([module isEqualToString:@"radio"]) result = radio();
        if ([module isEqualToString:@"resources"]) result = resources();
        if ([module isEqualToString:@"capabilities"]) {
#if defined(__arm64__)
            NSString *architecture = @"arm64";
#elif defined(__x86_64__)
            NSString *architecture = @"x86_64";
#else
            NSString *architecture = @"other";
#endif
            result = @{@"version": @1, @"status": @"ready", @"rows": @[], @"platform": @"macos", @"architecture": architecture};
        }
        if (!result) return 64;
        if (selected && !survey) {
            NSMutableDictionary *versioned = [result mutableCopy];
            versioned[@"version"] = @1;
            versioned[@"interface"] = selected;
            result = versioned;
        }
        NSData *json = [NSJSONSerialization dataWithJSONObject:result options:0 error:nil];
        if (!json) return 1;
        if (fwrite(json.bytes, 1, json.length, stdout) != json.length) return 1;
    }
    return 0;
}
