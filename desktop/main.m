#import <AppKit/AppKit.h>
#import <CommonCrypto/CommonHMAC.h>
#import <Security/Security.h>
#import <WebKit/WebKit.h>
#include <signal.h>

static NSString *Hex(const unsigned char *bytes, NSUInteger length) {
    static const char alphabet[] = "0123456789abcdef";
    NSMutableData *output = [NSMutableData dataWithLength:2 * length];
    char *digits = output.mutableBytes;
    for (NSUInteger i = 0; i < length; i++) {
        digits[2 * i] = alphabet[bytes[i] >> 4];
        digits[2 * i + 1] = alphabet[bytes[i] & 15];
    }
    return [[NSString alloc] initWithData:output encoding:NSASCIIStringEncoding];
}

static NSString *RandomHex(void) {
    unsigned char bytes[32];
    if (SecRandomCopyBytes(kSecRandomDefault, sizeof bytes, bytes) != errSecSuccess) return nil;
    return Hex(bytes, sizeof bytes);
}

static NSString *ExpectedProof(NSString *key, NSString *challenge) {
    NSData *secret = [key dataUsingEncoding:NSASCIIStringEncoding];
    NSData *message = [[@"overwatch-desktop/v1/" stringByAppendingString:challenge]
        dataUsingEncoding:NSASCIIStringEncoding];
    unsigned char digest[32];
    CCHmac(kCCHmacAlgSHA256, secret.bytes, secret.length, message.bytes, message.length, digest);
    return Hex(digest, sizeof digest);
}

@interface OverwatchApp : NSObject <NSApplicationDelegate, NSOpenSavePanelDelegate, WKNavigationDelegate, WKDownloadDelegate, NSURLSessionTaskDelegate>
@property (nonatomic, strong) NSWindow *window;
@property (nonatomic, strong) NSTextField *status;
@property (nonatomic, strong) WKWebView *web;
@property (nonatomic, strong) NSTask *backend;
@property (nonatomic, strong) NSURLSession *session;
@property (nonatomic, strong) NSURL *origin;
@property (nonatomic, strong) WKDownload *exportDownload;
@property (nonatomic, copy) NSString *key;
@property (nonatomic, copy) NSString *challenge;
@property (nonatomic, copy) NSString *stateOverride;
@property (nonatomic) BOOL authenticated;
@property (nonatomic) BOOL terminating;
@property (nonatomic) BOOL failed;
@property (nonatomic) BOOL smoke;
@property (nonatomic) BOOL emptySmoke;
@property (nonatomic) BOOL streamSmoke;
@property (nonatomic) BOOL downloadSmoke;
@property (nonatomic) BOOL checkingSmokeDownload;
@property (nonatomic) BOOL smokePageHidden;
@property (nonatomic) int exitStatus;
@end

@implementation OverwatchApp

- (void)stopSmokeRunLoop {
    [NSApp stop:nil];
    // A locked session may deliver no further window events.
    NSEvent *wake = [NSEvent otherEventWithType:NSEventTypeApplicationDefined
        location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0
        context:nil subtype:0 data1:0 data2:0];
    [NSApp postEvent:wake atStart:YES];
}

- (void)fail:(NSString *)message {
    if (self.terminating || self.failed) return;
    self.failed = YES;
    if (self.smoke) {
        fprintf(stderr, "%s\n", message.UTF8String);
        self.exitStatus = 1;
        self.terminating = YES;
        [self.session invalidateAndCancel];
        if (self.backend.running) kill(self.backend.processIdentifier, SIGTERM);
        else [self stopSmokeRunLoop];
        return;
    }
    self.status.stringValue = message;
    self.window.contentView = self.status;
    if (self.backend.running) kill(self.backend.processIdentifier, SIGTERM);
}

- (BOOL)bundledOrigin:(NSURL *)url {
    return [url.scheme isEqualToString:@"http"] && [url.host isEqualToString:@"127.0.0.1"]
        && [url.port isEqual:self.origin.port] && !url.user && !url.password;
}

- (BOOL)bundledExport:(NSURL *)url {
    if (!self.authenticated || ![url.scheme isEqualToString:@"blob"]) return NO;
    NSURL *source = [NSURL URLWithString:[url.absoluteString substringFromIndex:5]];
    return [self bundledOrigin:source] && !source.query && !source.fragment
        && source.pathComponents.count == 2 && [[NSUUID alloc] initWithUUIDString:source.lastPathComponent] != nil;
}

- (void)requestProof {
    if (self.terminating || self.authenticated || self.failed) return;
    if (!self.backend.running) {
        [self fail:@"The local dashboard could not be started. Check private state and available disk space."];
        return;
    }
    NSString *path = [@"/api/v1/desktop-proof?challenge=" stringByAppendingString:self.challenge];
    NSURL *endpoint = [NSURL URLWithString:path relativeToURL:self.origin];
    [[self.session dataTaskWithURL:endpoint completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (self.terminating || self.authenticated || self.failed) return;
            NSHTTPURLResponse *http = [response isKindOfClass:NSHTTPURLResponse.class] ? (id)response : nil;
            id decoded = data.length > 0 && data.length < 1024 ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
            NSString *expected = ExpectedProof(self.key, self.challenge);
            if (!error && http.statusCode == 200 && [self bundledOrigin:http.URL] && self.backend.running &&
                [decoded isKindOfClass:NSDictionary.class] && [expected isEqual:decoded[@"proof"]]) {
                self.authenticated = YES;
                [self openDashboard];
            } else {
                dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 150 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
                    [self requestProof];
                });
            }
        });
    }] resume];
}

- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task
        willPerformHTTPRedirection:(NSHTTPURLResponse *)response
        newRequest:(NSURLRequest *)request completionHandler:(void (^)(NSURLRequest *))completionHandler {
    completionHandler(nil);
}

- (void)openDashboard {
    WKWebViewConfiguration *configuration = [WKWebViewConfiguration new];
    configuration.websiteDataStore = WKWebsiteDataStore.nonPersistentDataStore;
    self.web = [[WKWebView alloc] initWithFrame:self.window.contentView.bounds configuration:configuration];
    self.web.navigationDelegate = self;
    self.window.contentView = self.web;
    self.window.initialFirstResponder = self.web;
    [self.window makeFirstResponder:self.web];
    [self.web loadRequest:[NSURLRequest requestWithURL:self.origin cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:8]];
}

- (void)loadBackend {
    self.key = RandomHex();
    self.challenge = RandomHex();
    if (!self.key || !self.challenge) {
        [self fail:@"Could not initialize the desktop session."];
        return;
    }
    NSInteger port = 32768 + (NSInteger)arc4random_uniform(25000);
    self.origin = [NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%ld/", (long)port]];
    NSString *home = NSHomeDirectory();
    NSString *state = self.stateOverride ?: [home stringByAppendingPathComponent:@"Library/Application Support/Overwatch"];
    NSURL *cli = [NSBundle.mainBundle.resourceURL URLByAppendingPathComponent:@"Overwatch/cli"];
    self.backend = [NSTask new];
    self.backend.executableURL = cli;
    self.backend.arguments = @[@"start"];
    NSMutableDictionary<NSString *, NSString *> *environment = [@{@"HOME":home, @"PATH":@"/usr/bin:/bin:/usr/sbin:/sbin",
        @"OVERWATCH_STATE":state, @"OVERWATCH_PORT":[@(port) stringValue], @"OVERWATCH_DESKTOP_KEY":self.key} mutableCopy];
    NSString *dashboardLimit = NSProcessInfo.processInfo.environment[@"OVERWATCH_DASHBOARD_MAX_IN_FLIGHT"];
    if (dashboardLimit) environment[@"OVERWATCH_DASHBOARD_MAX_IN_FLIGHT"] = dashboardLimit;
    NSString *radioDriver = NSProcessInfo.processInfo.environment[@"OVERWATCH_RTL_POWER"];
    if (radioDriver) environment[@"OVERWATCH_RTL_POWER"] = radioDriver;
    if ([NSProcessInfo.processInfo.environment[@"OVERWATCH_RADIO_RECORDING"] isEqualToString:@"1"]) {
        environment[@"OVERWATCH_RADIO_RECORDING"] = @"1";
    }
    self.backend.environment = environment;
    self.backend.standardOutput = NSFileHandle.fileHandleWithNullDevice;
    self.backend.standardError = NSFileHandle.fileHandleWithNullDevice;
    __weak OverwatchApp *weakApp = self;
    self.backend.terminationHandler = ^(NSTask *task) {
        dispatch_async(dispatch_get_main_queue(), ^{
            OverwatchApp *app = weakApp;
            if (app.terminating) {
                if (app.smoke && app.failed) [app stopSmokeRunLoop];
                else [NSApp replyToApplicationShouldTerminate:YES];
            }
            else [app fail:@"The local service stopped. Quit Overwatch and launch it again."];
        });
    };
    if (![self.backend launchAndReturnError:nil]) {
        [self fail:@"Could not launch the bundled Overwatch service."];
        return;
    }
    NSURLSessionConfiguration *settings = NSURLSessionConfiguration.ephemeralSessionConfiguration;
    settings.connectionProxyDictionary = @{};
    settings.URLCache = nil;
    settings.timeoutIntervalForRequest = 1;
    self.session = [NSURLSession sessionWithConfiguration:settings delegate:self delegateQueue:nil];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (self.downloadSmoke ? 25 : 12) * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        [weakApp checkStartupDeadline];
    });
    [self requestProof];
}

- (void)checkStartupDeadline {
    if (self.terminating || self.failed) return;
    if (!self.authenticated) {
        [self fail:@"The local dashboard could not be started. Check private state and available disk space."];
    } else if (self.smoke) {
        if (self.streamSmoke && self.smokePageHidden) {
            [self fail:@"The WebKit stream check requires a visible window in an unlocked desktop session."];
        } else if (self.checkingSmokeDownload) {
            [self fail:@"The embedded command center did not save the report export."];
        } else {
            [self fail:self.streamSmoke ? @"The embedded command center did not receive the persistent event feed." : @"The embedded command center did not render the synthetic replay."];
        }
    }
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    NSMenu *menu = [NSMenu new];
    NSMenuItem *appItem = [NSMenuItem new];
    [menu addItem:appItem];
    NSMenu *appMenu = [NSMenu new];
    [appMenu addItemWithTitle:@"Quit Overwatch" action:@selector(terminate:) keyEquivalent:@"q"];
    appItem.submenu = appMenu;
    NSMenuItem *editItem = [NSMenuItem new];
    [menu addItem:editItem];
    NSMenu *editMenu = [[NSMenu alloc] initWithTitle:@"Edit"];
    [editMenu addItemWithTitle:@"Cut" action:@selector(cut:) keyEquivalent:@"x"];
    [editMenu addItemWithTitle:@"Copy" action:@selector(copy:) keyEquivalent:@"c"];
    [editMenu addItemWithTitle:@"Paste" action:@selector(paste:) keyEquivalent:@"v"];
    [editMenu addItemWithTitle:@"Select All" action:@selector(selectAll:) keyEquivalent:@"a"];
    editItem.submenu = editMenu;
    NSApp.mainMenu = menu;
    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 1180, 800)
        styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable|NSWindowStyleMaskResizable|NSWindowStyleMaskMiniaturizable
        backing:NSBackingStoreBuffered defer:NO];
    self.window.title = @"Overwatch";
    self.window.minSize = NSMakeSize(700, 540);
    self.status = [NSTextField wrappingLabelWithString:@"Starting the local workstation…"];
    self.status.alignment = NSTextAlignmentCenter;
    self.window.contentView = self.status;
    [self.window center];
    if (!self.smoke || self.streamSmoke) [self.window makeKeyAndOrderFront:nil];
    [self loadBackend];
}

- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)action
        decisionHandler:(void (^)(WKNavigationActionPolicy))decisionHandler {
    if (!self.exportDownload && action.shouldPerformDownload && action.sourceFrame.mainFrame
        && [self bundledOrigin:action.sourceFrame.request.URL] && [self bundledExport:action.request.URL]) {
        decisionHandler(WKNavigationActionPolicyDownload);
        return;
    }
    decisionHandler(action.targetFrame != nil && [self bundledOrigin:action.request.URL]
        ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}

- (void)webView:(WKWebView *)webView navigationAction:(WKNavigationAction *)action didBecomeDownload:(WKDownload *)download {
    if (self.exportDownload || ![self bundledExport:action.request.URL]) {
        [download cancel:^(NSData *resumeData) {}];
        return;
    }
    self.exportDownload = download;
    download.delegate = self;
}

- (BOOL)panel:(id)sender validateURL:(NSURL *)url error:(NSError **)error {
    if (![NSFileManager.defaultManager fileExistsAtPath:url.path]) return YES;
    if (error) *error = [NSError errorWithDomain:NSCocoaErrorDomain code:NSFileWriteFileExistsError userInfo:nil];
    return NO;
}

- (void)download:(WKDownload *)download decideDestinationUsingResponse:(NSURLResponse *)response
        suggestedFilename:(NSString *)suggestedFilename completionHandler:(void (^)(NSURL *))completionHandler {
    if (download != self.exportDownload || ![self bundledExport:response.URL] || self.terminating) {
        self.exportDownload = nil;
        completionHandler(nil);
        return;
    }
    if (self.downloadSmoke) {
        completionHandler([NSURL fileURLWithPath:[self.stateOverride stringByAppendingPathComponent:@"report-smoke.json"]]);
        return;
    }
    NSSavePanel *panel = [NSSavePanel savePanel];
    panel.delegate = self;
    panel.nameFieldStringValue = suggestedFilename.lastPathComponent.length ? suggestedFilename.lastPathComponent : @"overwatch-export";
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result) {
        NSURL *destination = result == NSModalResponseOK && !self.terminating ? panel.URL : nil;
        if (!destination) self.exportDownload = nil;
        completionHandler(destination);
    }];
}

- (void)downloadDidFinish:(WKDownload *)download {
    if (download != self.exportDownload) return;
    self.exportDownload = nil;
    if (self.downloadSmoke) {
        puts("Desktop WebKit saved the authenticated report bundle");
        self.exitStatus = 0;
        [NSApp terminate:nil];
    }
}

- (void)download:(WKDownload *)download didFailWithError:(NSError *)error resumeData:(NSData *)resumeData {
    if (download != self.exportDownload) return;
    self.exportDownload = nil;
    if (self.terminating) return;
    if (self.downloadSmoke) {
        [self fail:@"Could not save the embedded report export."];
    } else {
        NSAlert *alert = [NSAlert new];
        alert.messageText = @"Could not save the export.";
        [alert beginSheetModalForWindow:self.window completionHandler:nil];
    }
}

- (void)webView:(WKWebView *)webView decidePolicyForNavigationResponse:(WKNavigationResponse *)navigation
        decisionHandler:(void (^)(WKNavigationResponsePolicy))decisionHandler {
    decisionHandler([self bundledOrigin:navigation.response.URL]
        ? WKNavigationResponsePolicyAllow : WKNavigationResponsePolicyCancel);
}

- (void)webView:(WKWebView *)webView didFinishNavigation:(WKNavigation *)navigation {
    if (![self bundledOrigin:webView.URL] || ![webView.URL.path isEqualToString:@"/"] || !self.key) return;
    if (!self.backend.running) {
        [self fail:@"The bundled service stopped before authentication."];
        return;
    }
    NSString *script = [NSString stringWithFormat:
        @"(() => { const key = document.querySelector('#key'); const form = document.querySelector('#unlock');"
         " if (!key || !form) return false; key.value = '%@'; form.requestSubmit(); return true; })()", self.key];
    self.key = nil;
    [webView evaluateJavaScript:script completionHandler:^(id value, NSError *error) {
        if (error || ![value isEqual:@YES]) {
            [self fail:@"Could not unlock the bundled command center."];
        } else if (self.smoke) {
            [self checkSmoke:NO];
        }
    }];
}

- (void)checkReportDownload {
    if (self.terminating || self.failed) return;
    NSString *script = @"(() => {"
        " document.querySelector('#evidence').close(); document.querySelector('#review').close();"
        " document.querySelector('#report-tools').open = true;"
        " const kind = document.querySelector('#report-type'); if (!kind.options.length) return false;"
        " const form = document.querySelector('#generate-report');"
        " if (!form.dataset.smokeRequested) { kind.value = 'daily'; form.dataset.smokeRequested = '1'; form.requestSubmit(); return false; }"
        " const download = document.querySelector('#export-report'); if (download.disabled) return false;"
        " document.querySelector('#report-format').value = 'bundle'; download.click(); return true; })()";
    [self.web evaluateJavaScript:script completionHandler:^(id value, NSError *error) {
        if (!error && [value isEqual:@YES]) return;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 150 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
            [self checkReportDownload];
        });
    }];
}

- (void)checkSmoke:(BOOL)selected {
    if (self.terminating || self.failed) return;
    NSString *script = selected
        ? @"(() => { if (document.querySelector('#workspace').hidden || document.querySelector('#observation-count').textContent !== '36') return false;"
         " const activity = document.querySelector('#activity-view'); if (!activity.open) activity.open = true;"
         " const kind = document.querySelector('#history-chart-type');"
         " if (kind.value !== 'area') { kind.value = 'area'; kind.dispatchEvent(new Event('change')); }"
         " if (document.querySelector('#activity-summary').hidden || document.querySelectorAll('#activity-rows tr').length !== 4"
         " || !document.querySelector('#history-legend').textContent.includes('Area')) return false;"
         " const review = document.querySelector('#review');"
         " if (!review.open) { const row = Array.from(document.querySelectorAll('#findings .row')).find(item => item.textContent.includes('signal departed from its baseline'));"
         " if (!row) return false; row.querySelector('button:last-child').click(); }"
         " if (!document.querySelector('#finding-hypotheses').open) document.querySelector('#finding-hypotheses').open = true;"
         " if (document.querySelector('#replay-output').hidden) document.querySelector('#replay-finding').click();"
         " if (document.querySelector('#finding-baseline').hidden || document.querySelector('#finding-correlation').hidden) return false;"
         " const evidence = document.querySelector('#evidence');"
         " const inspect = document.querySelector('#review-observation');"
         " if (!evidence.open) {"
         " if (!inspect.dataset.smokeRequested) { inspect.dataset.smokeRequested = '1'; inspect.click(); }"
         " return false; }"
         " const integrity = document.getElementById(evidence.getAttribute('aria-describedby'));"
         " const disclosure = document.querySelector('#evidence-json');"
         " if (!disclosure.open) disclosure.querySelector('summary').click();"
         " const payload = JSON.parse(document.querySelector('#evidence-body').textContent);"
         " const measurement = Array.from(document.querySelectorAll('#evidence-summary dt')).find(term => term.textContent === 'Measurement');"
         " return disclosure.open && integrity?.textContent === 'Stored digest verified.' && payload.verified === true"
         " && payload.record.source === 'synthetic' && measurement?.nextElementSibling.textContent ==="
         " payload.record.value + ' ' + payload.record.unit + ' · ' + payload.record.quality + ' quality'; })()"
        : @"(() => { if (document.querySelector('#workspace').hidden || document.activeElement.id !== 'dashboard-destination') return false;"
          " const url = location.href; const skip = document.querySelector('#skip-to-filters'); skip.focus(); skip.click();"
          " if (document.activeElement.id !== 'view-filters' || location.href !== url) return false;"
          " const source = document.querySelector('#source'); source.value = 'synthetic'; source.dispatchEvent(new Event('change')); return true; })()";
    if (self.emptySmoke) {
        script = @"(() => { if (document.querySelector('#workspace').hidden || document.querySelector('#observation-count').textContent !== '0') return false;"
          " const matrix = document.querySelector('#availability-matrix'); if (!matrix.open) matrix.open = true;"
          " const policy = document.querySelector('#retention-settings'); if (!policy.open) policy.open = true;"
          " const observation = document.querySelector('#observation-settings'); if (!observation.open) observation.open = true;"
          " const topology = document.querySelector('#topology-tools'); if (!topology.open) topology.open = true;"
          " const configuration = document.querySelector('#network-configuration'); if (!configuration.open) configuration.open = true;"
          " const routes = document.querySelector('#network-routes'); if (!routes) return false; if (!routes.open) routes.open = true;"
          " if (!routes.querySelector('tbody tr') && !routes.querySelector('[role=status]').textContent.includes('No routes reported')) return false;"
          " const dns = document.querySelector('#dns-configuration'); if (!dns) return false; if (!dns.open) dns.open = true;"
          " if (!dns.querySelector('tbody tr') && !dns.querySelector('[role=status]').textContent.includes('unavailable')) return false;"
          " return document.querySelector('#availability-table').hidden && document.querySelector('#availability-status').textContent.includes('No entries for this time range.')"
          " && document.querySelector('#network-configuration-data').textContent.includes('Primary DNS servers')"
          " && !document.querySelector('#retention-form').hidden && document.querySelector('#retention-module').options.length === 4"
          " && document.querySelector('#intelligence-wifi')?.value === 'full'"
          " && document.querySelector('#log-level-wifi')?.value === ''"
          " && document.querySelector('#adapter-limits-wifi input[name=timeout_ms]')?.placeholder === '7000'"
          " && document.querySelector('#adapter-interface-wifi select')?.value === ''"
          " && document.querySelector('#identity-policy-wifi')?.value === 'authorized'"
          " && document.querySelector('#configuration-history-network')?.value === 'off'"
          " && !document.querySelector('#observation-policy-form').hidden && document.querySelector('#observation-policy-module').options.length === 4; })()";
    }
    if (selected && self.streamSmoke) {
        script = [NSString stringWithFormat:@"document.hidden ? 'hidden' : ((%@) && document.querySelector('#diagnostics-events').dataset.delivery === 'stream')", script];
    }
    [self.web evaluateJavaScript:script completionHandler:^(id value, NSError *error) {
        if (self.terminating || self.failed) return;
        if (selected && self.streamSmoke && !error) self.smokePageHidden = [value isEqual:@"hidden"];
        BOOL success = !error && [value isEqual:@YES];
        if (success && (selected || self.emptySmoke)) {
            puts(self.emptySmoke ? "Desktop WebKit rendered a fresh private workstation, availability matrix and module policy controls" :
                "Desktop WebKit checked dashboard focus and rendered the authenticated 36-sample synthetic replay and finding evidence plots");
            if (self.streamSmoke) puts("Desktop WebKit received a page on the authenticated persistent event stream");
            if (self.downloadSmoke) {
                self.checkingSmokeDownload = YES;
                [self checkReportDownload];
                return;
            }
            self.exitStatus = 0;
            [NSApp terminate:nil];
        } else {
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 150 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
                [self checkSmoke:selected || success];
            });
        }
    }];
}

- (void)webView:(WKWebView *)webView didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    [self fail:@"Could not load the bundled command center."];
}

- (void)applicationWillTerminate:(NSNotification *)notification {
    if (self.smoke && self.exitStatus != 0) exit(self.exitStatus);
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender { return YES; }

- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender {
    self.terminating = YES;
    [self.session invalidateAndCancel];
    if (!self.backend.running) return NSTerminateNow;
    kill(self.backend.processIdentifier, SIGTERM);
    return NSTerminateLater;
}

@end

int main(int argc, const char **argv) {
    @autoreleasepool {
        OverwatchApp *app = [OverwatchApp new];
        if (argc == 3 && (strcmp(argv[1], "--smoke") == 0 || strcmp(argv[1], "--smoke-empty") == 0
            || strcmp(argv[1], "--smoke-stream") == 0 || strcmp(argv[1], "--smoke-report-download") == 0)) {
            app.emptySmoke = strcmp(argv[1], "--smoke-empty") == 0;
            app.downloadSmoke = strcmp(argv[1], "--smoke-report-download") == 0;
            app.streamSmoke = app.downloadSmoke || strcmp(argv[1], "--smoke-stream") == 0;
            app.smoke = YES;
            app.exitStatus = 1;
            app.stateOverride = @(argv[2]);
        } else if (argc != 1) {
            return 64;
        }
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:app.smoke ? NSApplicationActivationPolicyAccessory : NSApplicationActivationPolicyRegular];
        NSApp.delegate = app;
        [NSApp run];
        return app.exitStatus;
    }
}
