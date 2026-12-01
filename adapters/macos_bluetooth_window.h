#pragma once

#import <CoreBluetooth/CoreBluetooth.h>

static const NSTimeInterval BluetoothStartupLimit = 2.5;
static const NSTimeInterval BluetoothStartupRetryDelay = 1.25;
static const NSTimeInterval BluetoothObservationDuration = 4.0;

typedef struct {
    NSTimeInterval deadline;
    NSTimeInterval retryAt;
    CBManagerState state;
    BOOL startupRetried;
    BOOL observing;
    BOOL interrupted;
} BluetoothWindow;

static inline BluetoothWindow bluetoothWindow(NSTimeInterval start) {
    return (BluetoothWindow){ .deadline = start + BluetoothStartupLimit,
                              .retryAt = start + BluetoothStartupRetryDelay, .state = CBManagerStateUnknown };
}

static inline BOOL bluetoothWindowRetryStartup(BluetoothWindow *window, NSTimeInterval now) {
    if (window->observing || window->startupRetried || window->state != CBManagerStateUnknown ||
        now < window->retryAt || now >= window->deadline) return NO;
    window->startupRetried = YES;
    return YES;
}

// Return YES once, when an on-time powered-on transition starts the observation.
static inline BOOL bluetoothWindowUpdate(BluetoothWindow *window, CBManagerState state, NSTimeInterval now) {
    if (window->interrupted || now >= window->deadline) return NO;
    window->state = state;
    if (window->observing) {
        if (state != CBManagerStatePoweredOn) window->interrupted = YES;
        return NO;
    }
    if (state != CBManagerStatePoweredOn) return NO;
    window->observing = YES;
    window->deadline = now + BluetoothObservationDuration;
    return YES;
}

static inline BOOL bluetoothWindowAcceptsDiscovery(BluetoothWindow window, NSTimeInterval now) {
    return window.observing && !window.interrupted && now < window.deadline;
}

static inline NSString *bluetoothWindowStatus(BluetoothWindow window, NSTimeInterval now) {
    if (window.observing && !window.interrupted && now >= window.deadline) return @"ready";
    switch (window.state) {
        case CBManagerStateResetting: return @"bluetooth-controller-resetting";
        case CBManagerStateUnsupported: return @"bluetooth-unsupported";
        case CBManagerStateUnauthorized: return @"bluetooth-permission-required";
        case CBManagerStatePoweredOff: return @"bluetooth-powered-off";
        case CBManagerStatePoweredOn: return @"bluetooth-scan-incomplete";
        case CBManagerStateUnknown:
            return window.interrupted ? @"bluetooth-controller-state-unknown" : @"bluetooth-initialization-timeout";
    }
    return @"bluetooth-initialization-timeout";
}
