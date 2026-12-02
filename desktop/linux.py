#!/usr/bin/env python3
"""Linux GTK host for the private Kujo command center."""
import argparse
import hmac
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time


SERVICE_STARTUP_SECONDS = 30
VIEW_STARTUP_SECONDS = 60


def private_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def service_proof_status(port, key):
    challenge = secrets.token_hex(32)
    expected = hmac.digest(key.encode(), f"overwatch-desktop/v1/{challenge}".encode(), "sha256").hex()
    connection = HTTPConnection("127.0.0.1", port, timeout=0.4)
    try:
        connection.request("GET", f"/api/v1/desktop-proof?challenge={challenge}")
        with connection.getresponse() as response:
            if response.status != 200:
                return f"HTTP {response.status}"
            data = json.loads(response.read(512))
            proof = data.get("proof") if isinstance(data, dict) else None
            if not isinstance(proof, str) or not proof.isascii():
                return "invalid proof response"
            return "verified" if hmac.compare_digest(proof, expected) else "proof mismatch"
    except ConnectionRefusedError:
        return "connection refused"
    except TimeoutError:
        return "HTTP probe timed out"
    except (OSError, HTTPException):
        return "HTTP transport error"
    except ValueError:
        return "invalid proof response"
    finally:
        connection.close()


def wait_for_verified_service(port, key, deadline, backend, record_status):
    while time.monotonic() < deadline and backend.poll() is None:
        status = service_proof_status(port, key)
        record_status(status)
        if status == "verified":
            return time.monotonic() < deadline and backend.poll() is None
        time.sleep(0.15)
    return False


def run(launcher, smoke, Gtk, GLib, WebKit):
    port = private_port()
    origin = f"http://127.0.0.1:{port}/"
    key = secrets.token_hex(32)
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "overwatch"
    env = dict(os.environ, OVERWATCH_PORT=str(port), OVERWATCH_DESKTOP_KEY=key,
               OVERWATCH_STATE=os.environ.get("OVERWATCH_STATE") or str(state))
    backend = subprocess.Popen([launcher, "start"], env=env, start_new_session=True)
    env.pop("OVERWATCH_DESKTOP_KEY")
    service_deadline = time.monotonic() + SERVICE_STARTUP_SECONDS
    view_deadline = None
    status = 1
    finished = False
    ready = False
    checking = False
    last_proof_status = "no completed probe"
    window = Gtk.Window(title="Overwatch")
    window.set_default_size(1180, 800)
    message = Gtk.Label(label="Starting the local workstation…")
    window.add(message)
    window.connect("destroy", lambda *_: Gtk.main_quit())
    window.show_all()

    def fail(text):
        nonlocal finished, status
        if finished:
            return
        finished = True
        status = 1
        if backend.poll() is None:
            backend.terminate()
        print(text, file=sys.stderr)
        if smoke:
            window.destroy()
        else:
            window.remove(window.get_child())
            message.set_text(text)
            window.add(message)
            window.show_all()

    def record_proof_status(value):
        nonlocal last_proof_status
        last_proof_status = value

    def checked(view, result, *_):
        nonlocal ready, checking, status
        checking = False
        if finished:
            return
        try:
            ready = view.evaluate_javascript_finish(result).to_boolean()
        except GLib.Error:
            fail("Could not inspect the embedded command center.")
            return
        if ready:
            status = 0
            if smoke:
                print(f"Linux WebKitGTK authenticated, focused and rendered 36 replay records on port {port}", flush=True)
                if smoke == "stream":
                    print("Linux WebKitGTK received an authenticated persistent event page", flush=True)
                window.destroy()

    def monitor():
        nonlocal checking
        if finished:
            return False
        exit_status = backend.poll()
        if exit_status is not None:
            fail(f"The local workstation stopped with status {exit_status}. Check the private state directory.")
            return False
        now = time.monotonic()
        if view_deadline is None and now >= service_deadline:
            fail(f"The local workstation did not verify its service within {SERVICE_STARTUP_SECONDS} seconds ({last_proof_status}).")
            return False
        if view_deadline is not None and not ready and now >= view_deadline:
            fail(f"The local service verified, but the embedded command center did not become ready within {VIEW_STARTUP_SECONDS} seconds.")
            return False
        if not ready and not checking and not key:
            checking = True
            connected = "document.querySelector('#workspace')?.hidden === false && document.querySelector('#connection').textContent === 'Connected'"
            script = connected
            if smoke:
                script = f"""(() => {{
                    if (!({connected}) || document.documentElement.dataset.dashboardAccess !== 'read-write') return false;
                    const source = document.getElementById('source');
                    if (source.value !== 'synthetic') {{
                        if (document.activeElement.id !== 'dashboard-destination') return false;
                        source.value = 'synthetic';
                        source.dispatchEvent(new Event('change'));
                        return false;
                    }}
                    return document.getElementById('source-status').textContent === 'Synthetic replay' &&
                        document.getElementById('observation-count').textContent === '36';
                }})()"""
                if smoke == "stream":
                    script += " && document.getElementById('diagnostics-events')?.dataset.delivery === 'stream'"
            window.get_child().evaluate_javascript(script, -1, None, None, None, checked, None)
        return True

    def decide(_view, decision, kind):
        if kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            request = decision.get_navigation_action().get_request()
            if request.get_uri().startswith("blob:" + origin):
                decision.download()
                return True
        elif kind == WebKit.PolicyDecisionType.RESPONSE:
            request = decision.get_request()
            if decision.get_response().get_uri() != origin or not decision.is_mime_type_supported():
                decision.ignore()
                return True
        else:
            decision.ignore()
            return True
        if request.get_uri() != origin:
            decision.ignore()
            return True
        return False

    def inject(view):
        nonlocal key, checking
        if finished:
            return False
        if backend.poll() is not None or view.get_uri() != origin:
            fail("Could not verify the loaded dashboard.")
            return False
        script = f"(() => {{const form = document.getElementById('unlock'), field = document.getElementById('key'); if (!form || !field) return false; field.value = {json.dumps(key)}; form.requestSubmit(); return true;}})()"
        key = ""
        checking = True

        def submitted(_view, result, *_):
            nonlocal checking
            checking = False
            if finished:
                return
            try:
                if view.evaluate_javascript_finish(result).to_boolean():
                    return
            except GLib.Error:
                pass
            fail("Could not unlock the embedded command center.")

        view.evaluate_javascript(script, -1, None, None, None, submitted, None)
        return False

    def loaded(view, event):
        nonlocal checking
        if event != WebKit.LoadEvent.FINISHED or not key or checking or finished:
            return
        checking = True

        def confirm():
            if wait_for_verified_service(port, key, view_deadline, backend, record_proof_status):
                GLib.idle_add(inject, view)
            else:
                GLib.idle_add(fail, f"Could not verify the loaded dashboard ({last_proof_status}).")

        threading.Thread(target=confirm, daemon=True).start()

    def deny_permission(_view, request):
        request.deny()
        return True

    def check_download(_context, download):
        if not download.get_request().get_uri().startswith("blob:" + origin):
            download.cancel()

    def open_view():
        nonlocal view_deadline
        now = time.monotonic()
        if finished or now >= service_deadline:
            return False
        view_deadline = now + VIEW_STARTUP_SECONDS
        context = WebKit.WebContext.new_ephemeral()
        context.get_website_data_manager().set_network_proxy_settings(WebKit.NetworkProxyMode.NO_PROXY, None)
        context.connect("download-started", check_download)
        view = WebKit.WebView.new_with_context(context)
        view.get_settings().set_enable_developer_extras(False)
        view.connect("decide-policy", decide)
        view.connect("create", lambda *_: None)
        view.connect("permission-request", deny_permission)
        view.connect("load-changed", loaded)
        view.connect("web-process-terminated", lambda *_: fail("The embedded dashboard stopped. Reopen Overwatch."))
        window.remove(message)
        window.add(view)
        window.show_all()
        view.grab_focus()
        view.load_uri(origin)
        return False

    def wait_for_service():
        if wait_for_verified_service(port, key, service_deadline, backend, record_proof_status):
            GLib.idle_add(open_view)

    def close():
        window.destroy()
        return False

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, close)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, close)
    GLib.timeout_add(150, monitor)
    threading.Thread(target=wait_for_service, daemon=True).start()
    try:
        Gtk.main()
    finally:
        finished = True
        if backend.poll() is None:
            backend.terminate()
        try:
            backend.wait(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(backend.pid, signal.SIGKILL)
            backend.wait()
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launcher", type=Path, default=Path(__file__).resolve().parents[1] / "overwatch")
    smoke = parser.add_mutually_exclusive_group()
    smoke.add_argument("--smoke", dest="smoke", action="store_const", const="replay")
    smoke.add_argument("--smoke-stream", dest="smoke", action="store_const", const="stream")
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.exit(1, "This desktop launcher requires Linux.\n")
    os.environ.pop("WEBKIT_INSPECTOR_SERVER", None)
    os.environ.pop("WEBKIT_INSPECTOR_HTTP_SERVER", None)
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gtk, GLib, WebKit2
    except (ImportError, ValueError):
        parser.exit(1, "Install Python GObject, GTK 3 and WebKitGTK 4.1 introspection packages.\n")
    if not Gtk.init_check()[0]:
        parser.exit(1, "A graphical session is required. Use the headless Overwatch launcher instead.\n")
    try:
        return run(args.launcher.absolute(), args.smoke, Gtk, GLib, WebKit2)
    except OSError:
        parser.exit(1, "Could not start the bundled Overwatch launcher.\n")


if __name__ == "__main__":
    sys.exit(main())
