#define main OverwatchNativeMain
#include "../desktop/main.m"
#undef main

@interface TimerProbe : OverwatchApp
@property(nonatomic) NSTimeInterval started;
@end

@implementation TimerProbe
- (void)requestProof {
    self.authenticated = YES;
    // Leave navigation and JavaScript pending without delivering callbacks.
}

- (void)fail:(NSString *)message {
    NSTimeInterval elapsed = NSProcessInfo.processInfo.systemUptime - self.started;
    BOOL active = self.backend.running;
    if (active) [self.backend terminate];
    printf("Desktop deadline at %.3f seconds: %s\n", elapsed, message.UTF8String);
    exit(active && elapsed >= 11.9 && [message containsString:@"did not render the synthetic replay"] ? 0 : 1);
}
@end

int main(int argc, const char **argv) {
    if (argc != 2) return 2;
    @autoreleasepool {
        TimerProbe *probe = [TimerProbe new];
        probe.started = NSProcessInfo.processInfo.systemUptime;
        probe.stateOverride = @(argv[1]);
        probe.smoke = YES;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 25 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
            if (probe.backend.running) [probe.backend terminate];
            fputs("The desktop deadline did not fire.\n", stderr);
            exit(2);
        });
        [probe loadBackend];
        dispatch_main();
    }
}
