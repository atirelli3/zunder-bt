# bt verbs: the actions behind `bt --act <verb> [arg]`, run with bluetoothctl argv lists, judged on exit code plus an exact output line, reported as toasts.
import subprocess, sys, tempfile, time

import core as C

DISCONNECT_OK = r"Disconnection successful|Device disconnected"
DEVICE_VERBS = {"connect": ("Connecting to {}", "Connected", "Connected to {}", "Connection Failed", "connect",
                            r"Connection successful|Device [0-9A-F:]{17} already connected"),
                "disconnect": ("Disconnecting from {}", "Disconnected", "Disconnected from {}", "Disconnection Failed", "disconnect", DISCONNECT_OK),
                "forget": ("Removing {}", "Removed", "{} removed successfully", "Removal Failed", "remove", r"Device has been removed"),
                "trust": ("Trusting {}", "Trusted", "{} trusted successfully", "Trust Failed", "trust", r"Changing [0-9A-F:]{17} trust succeeded")}
POWER_TOASTS = {"on": ("Bluetooth On", "Bluetooth adapter powered on", "Failed to turn Bluetooth on"),
                "off": ("Bluetooth Off", "Bluetooth adapter powered off", "Failed to turn Bluetooth off")}
SCAN_SECONDS, REFRESH_WAIT = 10, 2
REFRESH_WARNING = "Failed to disconnect. Reconnecting anyway…"


def name_of(objs, mac): return next((d["name"] for d in objs["devices"] if d["mac"] == mac), mac) if objs else mac
def spawn_helper(popen=subprocess.Popen):
    popen([sys.executable, C.SELF_PATH, "--discoverable-helper"], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def spawn_scan_ticker(popen=subprocess.Popen):
    popen([sys.executable, C.SELF_PATH, "--scan-ticker"], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def device_flow(verb, mac, objs, report=True):
    progress, ok_title, ok_body, fail_title, cmd, pattern = DEVICE_VERBS[verb]
    name = name_of(objs, mac)
    C.notify(progress.format(name))
    rc, out = C.ctl(cmd, mac)
    if not C.succeeded(pattern, rc, out):
        if report: C.notify(fail_title, C.humanize(out))
        return False
    C.notify(ok_title, ok_body.format(name))
    return True
def connect(mac, objs, report=True):
    if device_flow("connect", mac, objs, report): C.remember(mac, name_of(objs, mac))
def refresh(mac):
    objs, _ = C.read()
    rc, out = C.ctl("disconnect", mac)
    if not C.succeeded(DISCONNECT_OK, rc, out): C.notify(REFRESH_WARNING)
    time.sleep(REFRESH_WAIT)
    connect(mac, objs)

def power(state, quiet=False):
    if state == "on": C.run(("rfkill", "unblock", "bluetooth"), C.QUICK_TIMEOUT)
    done, said, fail_title = POWER_TOASTS[state]
    rc, out = C.ctl("power", state)
    if not C.succeeded(f"Changing power {state} succeeded", rc, out):
        C.notify(fail_title, C.humanize(out))
        return False
    if not quiet: C.notify(done, said)
    return True
def reconnect_last():
    try: last = C.load_last()
    except (OSError, ValueError) as e: return C.notify("Could not read the last device", str(e))
    if last is None: return
    objs, _ = C.read()
    device = next((d for d in objs["devices"] if d["mac"] == last[0]), None) if objs else None
    if device and not device["connected"]: connect(last[0], objs, report=False)
def scan(spawn=spawn_scan_ticker):
    objs, reason = C.read()
    if objs is None: return C.notify("Bluetooth service unavailable", reason)
    if not objs["adapter"]["Powered"] and not power("on", quiet=True): return
    if objs["adapter"].get("Discovering") and C.scanning_recently(): return
    C.mark_scanning()
    try: spawn()
    except OSError as e: C.notify("Scan Failed", str(e))
def scan_ticker(sleep=time.sleep, popen=subprocess.Popen, run=subprocess.run):
    # ponytail: a PIPE nobody drains until the end can fill and block bluetoothctl's own write,
    # stalling its event loop past its own --timeout; a real file never blocks a writer.
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as log:
        proc = popen(("bluetoothctl", "--timeout", str(SCAN_SECONDS), "scan", "on"), stdout=log, stderr=subprocess.STDOUT)
        for _ in range(SCAN_SECONDS + 2):
            sleep(1)
            try: run((C.zunder(), "refresh", "bt scan"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=C.QUICK_TIMEOUT)
            except (OSError, subprocess.TimeoutExpired): pass
        try: proc.wait(timeout=SCAN_SECONDS + 20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        log.seek(0)
        out = log.read()
    try: run((C.zunder(), "refresh", "bt scan"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=C.QUICK_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired): pass
    if not C.matched("Discovery started", C.ANSI.sub("", out)): C.notify("Scan Failed", C.humanize(out))
def discoverable(state, spawn):
    objs, _ = C.read() if state == "on" else (None, "")
    already = objs is not None and objs["adapter"]["Discoverable"]
    rc, out = C.ctl("discoverable", state)
    if not C.succeeded(f"Changing discoverable {state} succeeded", rc, out):
        return C.notify("Discoverable Failed" if state == "on" else "Undiscoverable Failed", C.humanize(out))
    if state == "off": return C.notify("Undiscoverable", "Device is no longer discoverable")
    C.notify("Device is now discoverable", "Other devices can now find and pair with this device")
    if already: return
    try: spawn()
    except OSError as e: C.undiscover(str(e))

def run(verb, arg="", spawn=spawn_helper, scan_spawn=spawn_scan_ticker):
    if verb == "on":
        if power("on"): reconnect_last()
    elif verb == "off": power("off")
    elif verb == "scan": scan(scan_spawn)
    elif verb == "discoverable": discoverable(arg, spawn)
    elif verb == "refresh": refresh(arg)
    elif verb == "connect": connect(arg, C.read()[0])
    else: device_flow(verb, arg, C.read()[0])
