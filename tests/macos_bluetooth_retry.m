#define main overwatchAdapterMain
#import "../adapters/macos.m"
#undef main
#include <assert.h>

@interface StartupManagerFixture : NSObject
@property CBManagerState state;
@property NSUInteger scans;
@property NSObject *delegate;
@end

@implementation StartupManagerFixture
- (void)scanForPeripheralsWithServices:(NSArray *)services options:(NSDictionary *)options {
    self.scans++;
}
@end

static void checkWinner(BOOL originalWins) {
    BluetoothCounter *counter = [BluetoothCounter new];
    StartupManagerFixture *original = [StartupManagerFixture new];
    StartupManagerFixture *alternate = [StartupManagerFixture new];
    original.delegate = [NSObject new];
    alternate.delegate = [NSObject new];
    counter->window = bluetoothWindow(10.0);
    counter.manager = (CBCentralManager *)original;
    [counter checkReadinessAt:11.25];
    assert(bluetoothWindowRetryStartup(&counter->window,11.25));
    counter.startupAlternate = (CBCentralManager *)alternate;
    [counter checkReadinessAt:11.30];
    assert(original.scans == 0 && alternate.scans == 0);

    StartupManagerFixture *winner = originalWins ? original : alternate;
    StartupManagerFixture *unused = originalWins ? alternate : original;
    winner.state = CBManagerStatePoweredOn;
    [counter checkReadinessAt:12.0];
    assert(counter.manager == (CBCentralManager *)winner);
    assert(counter.startupAlternate == nil && unused.delegate == nil);
    unused.state = CBManagerStatePoweredOn;
    [counter checkReadinessAt:12.1];
    assert(winner.scans == 1 && unused.scans == 0);
    assert(bluetoothWindowAcceptsDiscovery(counter->window,15.99));
    assert([bluetoothWindowStatus(counter->window,16.0) isEqualToString:@"ready"]);
}

int main(void) {
    @autoreleasepool {
        checkWinner(YES);
        checkWinner(NO);
        BluetoothCounter *counter = [BluetoothCounter new];
        StartupManagerFixture *original = [StartupManagerFixture new];
        counter->window = bluetoothWindow(20.0);
        counter.manager = (CBCentralManager *)original;
        assert(bluetoothWindowRetryStartup(&counter->window,21.25));
        original.state = CBManagerStatePoweredOn;
        [counter checkReadinessAt:22.5];
        assert(original.scans == 0);
        assert([bluetoothWindowStatus(counter->window,22.5) isEqualToString:@"bluetooth-initialization-timeout"]);

        counter->window = bluetoothWindow(30.0);
        StartupManagerFixture *alternate = [StartupManagerFixture new];
        counter.startupAlternate = (CBCentralManager *)alternate;
        alternate.state = CBManagerStateUnauthorized;
        [counter checkReadinessAt:31.5];
        assert(original.scans == 0 && alternate.scans == 0);
        assert([bluetoothWindowStatus(counter->window,31.5) isEqualToString:@"bluetooth-permission-required"]);
    }
    return 0;
}
