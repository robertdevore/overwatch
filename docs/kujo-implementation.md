# Kujo implementation report

Kujo owns initialization, SQLite schema, authorized observation validation, scheduling, retention, statistical analysis, alert transitions, evidence verification, inventory filtering, application API, reported summaries and the CLI. Apple Objective-C code is limited to supported OS APIs for associated Wi-Fi, Bluetooth callbacks, interface flags and USB identification. POSIX shell creates private state, launches services and coordinates shutdown. PowerShell applies owner-private NTFS permissions and launches the Windows headless preview. HTML, CSS and browser JavaScript handle the interface and charts. Verification code uses Kujo for analytical checks and Python and JavaScript for subprocess and browser supervision.

The desktop hosts use AppKit and WebKit on macOS, Win32 and WebView2 on Windows, and GTK and WebKitGTK through Python GObject bindings on Linux. They create the window, authenticate the loopback service, and coordinate exit with the existing shell or PowerShell launcher. They run the same Kujo backend and frontend assets.

Reused primitives include SQLite prepared operations and immediate transactions, bounded argv execution, JSON, HTTP routing and upload preflight, time functions, and Kujo SHA-256 and HMAC. Spec, Eval and RunLedger are verification tools and are not runtime dependencies. No separate reusable package was published. The source audit records the inspected revisions and integration boundaries.

The service supervisor uses explicit cooperative cancellation because Kujo 1.10.0's process helper installs signal handling for subprocess cancellation. The loopback API accepts both ordinary and upload preflight header shapes. Useful upstream improvements include coordinated service shutdown and one header contract for ordinary and upload-preflight requests. Those issues were recorded separately against the Kujo runtime.

Kujo 1.10.0 can use the integer default for both absent and malformed environment values. Its parsing error without a default can include the original value. Overwatch checks the numeric syntax and range before conversion and reports the setting name. An upstream API that distinguishes absence from invalid input and emits a redacted error would support direct validation.

The [composition artifact](../artifacts/source-composition.json) counts physical lines in checked-in production and verification sources, including blank lines and comments. Data fixtures, metadata, documentation and generated outputs are omitted from source-code counts.
