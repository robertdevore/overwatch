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
#include <ifaddrs.h>
#include <net/if.h>
#include <net/route.h>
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

@interface BluetoothCounter : NSObject <CBCentralManagerDelegate>
@property CBCentralManager *manager;
@property NSUInteger count;
@property BOOL scanned;
@property NSDictionary<NSUUID *, NSString *> *allowed;
@property NSMutableDictionary<NSString *, NSDictionary *> *matched;
@end

@implementation BluetoothCounter
- (void)centralManagerDidUpdateState:(CBCentralManager *)manager {
    if (manager.state == CBManagerStatePoweredOn && !self.scanned) {
        self.scanned = YES;
        [manager scanForPeripheralsWithServices:nil options:nil];
    }
}
- (void)centralManager:(CBCentralManager *)manager didDiscoverPeripheral:(CBPeripheral *)peripheral
    advertisementData:(NSDictionary *)advertisementData RSSI:(NSNumber *)RSSI {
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

static NSDictionary *bluetooth(NSDictionary<NSUUID *, NSString *> *allowed) {
    BluetoothCounter *counter = [BluetoothCounter new];
    counter.allowed = allowed;
    counter.matched = [NSMutableDictionary dictionary];
    counter.manager = [[CBCentralManager alloc] initWithDelegate:counter queue:nil
        options:@{CBCentralManagerOptionShowPowerAlertKey: @NO}];
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:4]];
    if (!counter.scanned || counter.manager.state != CBManagerStatePoweredOn) {
        return @{@"status": @"bluetooth-unavailable-or-permission-required", @"rows": @[], @"matches": @[]};
    }
    [counter.manager stopScan];
    return @{@"status": @"ready", @"rows": @[reading(@"bluetooth", @"advertisements", @"count", counter.count)],
             @"matches": counter.matched.allValues};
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
        if (selected && (!validInterfaceName(selected) || ![@[@"wifi", @"wifi-registered", @"network"] containsObject:module])) return 64;
        NSDictionary *result = nil;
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
        if ([module isEqualToString:@"bluetooth"]) result = bluetooth(nil);
        if ([module isEqualToString:@"bluetooth-registered"]) {
            NSDictionary *allowed = bluetoothAllowlist();
            if (!allowed) return 65;
            result = bluetooth(allowed);
        }
        if ([module isEqualToString:@"network"]) result = network(selected,NO);
        if ([module isEqualToString:@"network-interfaces"]) result = network(nil,YES);
        if ([module isEqualToString:@"radio"]) result = radio();
        if ([module isEqualToString:@"resources"]) result = resources();
        if (!result) return 64;
        if (selected) {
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
