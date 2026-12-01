#import <Foundation/Foundation.h>
#import "../adapters/macos_bluetooth_window.h"
#include <assert.h>

int main(void) {
    @autoreleasepool {
        BluetoothWindow late = bluetoothWindow(10.0);
        assert(!bluetoothWindowUpdate(&late, CBManagerStateResetting, 10.5));
        assert(bluetoothWindowUpdate(&late, CBManagerStatePoweredOn, 11.75));
        assert(!bluetoothWindowAcceptsDiscovery(late, 15.75));
        assert(bluetoothWindowAcceptsDiscovery(late, 15.74));
        assert([bluetoothWindowStatus(late, 15.75) isEqualToString:@"ready"]);

        BluetoothWindow interrupted = bluetoothWindow(10.0);
        assert(bluetoothWindowUpdate(&interrupted, CBManagerStatePoweredOn, 10.25));
        assert(!bluetoothWindowUpdate(&interrupted, CBManagerStateResetting, 11.5));
        assert(!bluetoothWindowUpdate(&interrupted, CBManagerStatePoweredOn, 11.75));
        assert(!bluetoothWindowAcceptsDiscovery(interrupted, 12.0));
        assert([bluetoothWindowStatus(interrupted, 14.25) isEqualToString:@"bluetooth-controller-resetting"]);

        BluetoothWindow lostState = bluetoothWindow(10.0);
        assert(bluetoothWindowUpdate(&lostState, CBManagerStatePoweredOn, 10.25));
        assert(!bluetoothWindowUpdate(&lostState, CBManagerStateUnknown, 11.5));
        assert([bluetoothWindowStatus(lostState, 11.5) isEqualToString:@"bluetooth-controller-state-unknown"]);

        BluetoothWindow timeout = bluetoothWindow(10.0);
        assert(!bluetoothWindowUpdate(&timeout, CBManagerStatePoweredOn, 12.0));
        assert([bluetoothWindowStatus(timeout, 12.0) isEqualToString:@"bluetooth-initialization-timeout"]);

        BluetoothWindow unpowered = bluetoothWindow(10.0);
        assert(!bluetoothWindowUpdate(&unpowered, CBManagerStatePoweredOff, 10.1));
        assert([bluetoothWindowStatus(unpowered, 12.0) isEqualToString:@"bluetooth-powered-off"]);
        assert(!bluetoothWindowUpdate(&unpowered, CBManagerStateUnauthorized, 10.2));
        assert([bluetoothWindowStatus(unpowered, 10.2) isEqualToString:@"bluetooth-permission-required"]);
    }
    return 0;
}
