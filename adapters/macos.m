#import <Foundation/Foundation.h>
#import <CoreBluetooth/CoreBluetooth.h>
#import <CoreWLAN/CoreWLAN.h>
#import <IOKit/IOKitLib.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <sys/socket.h>

static NSDictionary *reading(NSString *module, NSString *metric, NSString *unit, NSInteger value) {
    return @{
        @"module": module, @"subject": @"workstation", @"metric": metric, @"unit": unit,
        @"ts": @((long long)NSDate.date.timeIntervalSince1970), @"value": @(value), @"quality": @"good",
    };
}

@interface BluetoothCounter : NSObject <CBCentralManagerDelegate>
@property CBCentralManager *manager;
@property NSUInteger count;
@property BOOL scanned;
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
}
@end

static NSDictionary *network(void) {
    struct ifaddrs *entries = NULL;
    if (getifaddrs(&entries) != 0) {
        return @{@"status": @"interface-query-failed", @"rows": @[]};
    }
    NSMutableSet *active = [NSMutableSet set];
    for (struct ifaddrs *entry = entries; entry; entry = entry->ifa_next) {
        if (entry->ifa_addr && (entry->ifa_flags & (IFF_UP | IFF_RUNNING)) == (IFF_UP | IFF_RUNNING)
            && !(entry->ifa_flags & IFF_LOOPBACK)
            && (entry->ifa_addr->sa_family == AF_INET || entry->ifa_addr->sa_family == AF_INET6)) {
            [active addObject:@(entry->ifa_name)];
        }
    }
    freeifaddrs(entries);
    return @{@"status": @"ready", @"rows": @[reading(@"network", @"interfaces_up", @"count", active.count)]};
}

static NSDictionary *wifi(void) {
    CWInterface *interface = CWWiFiClient.sharedWiFiClient.interface;
    if (!interface || !interface.powerOn) {
        return @{@"status": @"wifi-unavailable", @"rows": @[]};
    }
    NSInteger rssi = interface.rssiValue;
    if (rssi >= 0 || rssi < -127) {
        return @{@"status": @"associated-signal-unavailable", @"rows": @[]};
    }
    NSMutableArray *rows = [NSMutableArray arrayWithObject:reading(@"wifi", @"signal", @"dBm", rssi)];
    NSInteger noise = interface.noiseMeasurement;
    if (noise >= -127 && noise < 0) {
        [rows addObject:reading(@"wifi", @"noise", @"dBm", noise)];
    }
    CWChannel *channel = interface.wlanChannel;
    if (channel.channelNumber > 0) {
        [rows addObject:reading(@"wifi", @"channel", @"channel", channel.channelNumber)];
    }
    double rate = interface.transmitRate;
    if (rate > 0 && rate <= 100000) {
        [rows addObject:reading(@"wifi", @"link_rate", @"Mbps", lround(rate))];
    }
    return @{@"status": @"ready", @"rows": rows};
}

static NSDictionary *bluetooth(void) {
    BluetoothCounter *counter = [BluetoothCounter new];
    counter.manager = [[CBCentralManager alloc] initWithDelegate:counter queue:nil
        options:@{CBCentralManagerOptionShowPowerAlertKey: @NO}];
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:4]];
    if (!counter.scanned || counter.manager.state != CBManagerStatePoweredOn) {
        return @{@"status": @"bluetooth-unavailable-or-permission-required", @"rows": @[]};
    }
    [counter.manager stopScan];
    return @{@"status": @"ready", @"rows": @[reading(@"bluetooth", @"advertisements", @"count", counter.count)]};
}

static NSDictionary *radio(void) {
    io_iterator_t devices = IO_OBJECT_NULL;
    kern_return_t result = IOServiceGetMatchingServices(kIOMainPortDefault,
        IOServiceMatching("IOUSBHostDevice"), &devices);
    if (result != KERN_SUCCESS) {
        return @{@"status": @"usb-query-unavailable", @"rtl_candidates": @0, @"live_sampling": @NO};
    }
    NSUInteger candidates = 0;
    io_service_t device;
    while ((device = IOIteratorNext(devices)) != IO_OBJECT_NULL) {
        NSNumber *vendor = CFBridgingRelease(IORegistryEntryCreateCFProperty(device, CFSTR("idVendor"), kCFAllocatorDefault, 0));
        NSNumber *product = CFBridgingRelease(IORegistryEntryCreateCFProperty(device, CFSTR("idProduct"), kCFAllocatorDefault, 0));
        if (vendor.unsignedIntValue == 0x0bda && (product.unsignedIntValue == 0x2832 || product.unsignedIntValue == 0x2838)) {
            candidates++;
        }
        IOObjectRelease(device);
    }
    IOObjectRelease(devices);
    return @{@"status": candidates > 0 ? @"possible-rtl-receiver" : @"no-known-rtl-usb-id",
             @"rtl_candidates": @(candidates), @"live_sampling": @NO};
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc != 2) return 64;
        NSString *module = @(argv[1]);
        NSDictionary *result = nil;
        if ([module isEqualToString:@"wifi"]) result = wifi();
        if ([module isEqualToString:@"bluetooth"]) result = bluetooth();
        if ([module isEqualToString:@"network"]) result = network();
        if ([module isEqualToString:@"radio"]) result = radio();
        if (!result) return 64;
        NSData *json = [NSJSONSerialization dataWithJSONObject:result options:0 error:nil];
        if (!json) return 1;
        if (fwrite(json.bytes, 1, json.length, stdout) != json.length) return 1;
    }
    return 0;
}
