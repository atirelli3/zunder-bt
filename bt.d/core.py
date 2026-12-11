# bt core: process helpers, the one BlueZ read, the device model, glyph tables, toasts, the last-connected-device file.
import html, json, os, re, shlex, shutil, subprocess, sys, syslog, tempfile, time, traceback
from pathlib import Path

SCANNING_TTL = 25  # bt scan runs ~10s; a BlueZ "Discovering" that outlives this is treated as stale, not active

SELF_PATH = os.path.realpath(sys.argv[0])
SELF = shlex.quote(SELF_PATH)
ZUNDER_FALLBACK = "~/.cache/zunder-trial/zunder-0.3.6/zunder"
MAC = re.compile(r"([0-9A-F]{2}:){5}[0-9A-F]{2}")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
BUSCTL = ("busctl", "--json=short", "call", "org.bluez", "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
CTL_TIMEOUT, BUS_TIMEOUT, QUICK_TIMEOUT, MAX_MESSAGE = 30, 10, 5, 200
NO_ANSWER = "No answer from bluetoothctl"
NO_ADAPTER, CORRUPT_LAST = "no adapter", "the last-device file is corrupt"
MAC_VERBS = ("connect", "disconnect", "forget", "trust", "refresh")
HUMAN = (("ConnectionAttemptFailed", "Device unreachable. Ensure it's in pairing mode and in range."),
         ("AuthenticationFailed", "Pairing was rejected or failed. Try again."),
         ("NotReady", "Bluetooth adapter not ready. Try turning it off and on."),
         ("Not Ready", "Bluetooth adapter not ready. Try Rescan in a moment."),
         ("NotAvailable", "Device is not available. It may be off or out of range."),
         ("NotPaired", "Device is not paired. Pair it first."),
         ("AlreadyExists", "Device is already paired."),
         ("Failed to pair", "Pairing failed. Ensure the device is in pairing mode."),
         ("Failed to connect", "Connection failed. Try again."),
         ("Failed to disconnect", "Disconnection failed."),
         ("Failed to set trust", "Failed to trust device."),
         ("Failed to set discoverable", "Failed to change discoverable state."))
TYPES = (("headset", "Headphones"), ("headphones", "Headphones"), ("audio-card", "Headphones"), ("keyboard", "Keyboard"), ("mouse", "Mouse"),
         ("phone", "Phone"), ("mobile", "Phone"), ("gaming", "Gamepad"), ("gamepad", "Gamepad"), ("joystick", "Gamepad"), ("camera", "Camera"),
         ("video", "Camera"), ("printer", "Printer"), ("network", "Network"), ("wireless", "Network"), ("computer", "Computer"), ("laptop", "Computer"))
GLYPHS = {"Headphones": (0xF02CB, 0xF0970), "Keyboard": (0xF097B, 0xF030C), "Mouse": (0xF037D, 0xF098B), "Phone": (0xF011C, 0xF0121),
          "Gamepad": (0xF1919, 0xF0296), "Camera": (0xF0D5D, 0xF0100), "Printer": (0xF1786, 0xF042A), "Network": (0xF0C9D, 0xF06F3),
          "Computer": (0xF01C5, 0xF0AAB), "Bluetooth": (0xF00AF, 0xF00B1)}


# ═══ text
def clean(s): return "".join(c for c in str(s) if c.isprintable()).strip()
def mark(s): return " ".join("".join(" " if c in "<>&" else c for c in clean(s)).split())
def valid_mac(s): return isinstance(s, str) and MAC.fullmatch(s) is not None
def valid_act(a):
    if a[:1] == ["discoverable"]: return a[1:] in (["on"], ["off"])
    if a[:1] in (["on"], ["off"], ["scan"]): return len(a) == 1
    return len(a) == 2 and a[0] in MAC_VERBS and valid_mac(a[1])
def humanize(raw):
    text = ANSI.sub("", raw)
    for needle, message in HUMAN:
        if needle.lower() in text.lower(): return message
    lines = [" ".join(l.split()) for l in text.splitlines() if l.strip()]
    return clean(lines[-1])[:MAX_MESSAGE] if lines else NO_ANSWER
def device_type(icon):
    low = icon.lower()
    return next((label for needle, label in TYPES if needle in low), "Bluetooth")
def glyph(icon, connected): return chr(GLYPHS[device_type(icon)][connected])


# ═══ processes and toasts
def run(cmd, timeout=CTL_TIMEOUT):
    try: done = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as e:
        partial = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else e.stdout or ""
        return None, ANSI.sub("", partial) or f"{cmd[0]} could not run: TimeoutExpired"
    except OSError as e: return None, f"{cmd[0]} could not run: {type(e).__name__}"
    return done.returncode, ANSI.sub("", done.stdout + done.stderr)
def ctl(*args, timeout=CTL_TIMEOUT): return run(("bluetoothctl",) + args, timeout)
def matched(pattern, out): return re.search(rf"(?mi)^[ \t\r]*(?:{pattern})[ \t\r]*$", out) is not None
def succeeded(pattern, rc, out): return rc == 0 and matched(pattern, out)
def notify(title, body=""):
    cmd = ["notify-send", "-a", "Bluetooth", "--", html.escape(clean(title), quote=False)]
    if body: cmd.append(html.escape(clean(body), quote=False))
    try: failed = subprocess.run(cmd, timeout=QUICK_TIMEOUT).returncode != 0
    except (OSError, subprocess.TimeoutExpired): failed = True
    if failed: syslog.syslog(" ".join(["bt:", title] + ([body] if body else []))[:1000])
def report(e):
    syslog.syslog(traceback.format_exc()[:2000])
    notify(f"bt: {type(e).__name__}: {e}"[:MAX_MESSAGE])
def undiscover(reason=""):
    rc, out = ctl("discoverable", "off")
    if succeeded("Changing discoverable off succeeded", rc, out):
        if reason: notify("Pairing agent did not start", f"{reason}; Discoverable turned off")
    else: notify("Undiscoverable Failed", humanize(out))
def zunder(): return shutil.which("zunder") or os.path.expanduser(ZUNDER_FALLBACK)
def reopen(view): return f"{shlex.quote(zunder())} show {shlex.quote('bt ' + view)}"
def me(*args): return " ".join([SELF] + [shlex.quote(a) for a in args])
def then(cmd, view): return f"{cmd}; {reopen(view)}"
def act(view, *args): return then(me("--act", *args), view)


# ═══ BlueZ: one GetManagedObjects, parsed into the adapter and the devices
def unwrap(v):
    if isinstance(v, dict):
        return unwrap(v["data"]) if v.keys() == {"type", "data"} else {k: unwrap(x) for k, x in v.items()}
    return [unwrap(x) for x in v] if isinstance(v, list) else v
class BadData(Exception): pass
def flag(props, key, what):
    if not isinstance(props.get(key), bool): raise BadData(f"{what}: {key} is not a boolean")
    return props[key]
def device(ifs):
    d = ifs.get("org.bluez.Device1")
    if not isinstance(d, dict) or not valid_mac(d.get("Address")): return None
    mac = d["Address"]
    shown = clean(d.get("Alias") or d.get("Name") or "")
    real = bool(shown) and shown != mac.replace(":", "-")
    batt = ifs.get("org.bluez.Battery1")
    battery = batt.get("Percentage") if isinstance(batt, dict) else None
    return {"mac": mac, "name": shown if real else mac, "real": real, "icon": str(d.get("Icon") or ""), "paired": flag(d, "Paired", mac),
            "connected": flag(d, "Connected", mac), "trusted": flag(d, "Trusted", mac),
            "battery": battery if isinstance(battery, int) and 0 <= battery <= 100 else None, "props": d}
def parse(text):
    objs = {path: {i: unwrap(p) for i, p in ifs.items()} for path, ifs in json.loads(text)["data"][0].items()}
    adapter = next((ifs["org.bluez.Adapter1"] for ifs in objs.values() if "org.bluez.Adapter1" in ifs), None)
    if adapter is None: raise BadData(NO_ADAPTER)
    for key in ("Powered", "Discoverable"): flag(adapter, key, "Adapter1")
    return {"adapter": adapter, "devices": [d for d in map(device, objs.values()) if d]}
def failed_read(reason):
    syslog.syslog(f"bt: {reason}"[:1000])
    return None, reason
def read():
    try: done = subprocess.run(BUSCTL, capture_output=True, text=True, errors="replace", timeout=BUS_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e: return failed_read(f"busctl could not run: {type(e).__name__}")
    if done.returncode: return failed_read(clean(next((l for l in done.stderr.splitlines() if l.strip()), ""))[:MAX_MESSAGE] or f"busctl exited {done.returncode}")
    try: return parse(done.stdout), ""
    except (ValueError, KeyError, IndexError, TypeError): return failed_read("busctl answered unreadably")
    except BadData as e: return failed_read(str(e))


# ═══ the last connected device: ~/.local/state/zunder-bt/last, "mac<TAB>name"
def last_path(): return Path.home() / ".local" / "state" / "zunder-bt" / "last"
def save_last(mac, name):
    path = last_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".last-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f: f.write(f"{mac}\t{clean(name)}\n")
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise
def remember(mac, name):
    try: save_last(mac, name)
    except OSError as e: notify("Could not remember the last device", str(e))
def load_last():
    try: text = last_path().read_text(encoding="utf-8")
    except FileNotFoundError: return None
    except UnicodeDecodeError: raise ValueError(CORRUPT_LAST) from None
    mac, _, name = text.rstrip("\n").partition("\t")
    if not valid_mac(mac): raise ValueError(CORRUPT_LAST)
    return mac, name or mac


# ═══ the scanning marker: ~/.local/state/zunder-bt/scanning, a bare unix timestamp
def scanning_path(): return Path.home() / ".local" / "state" / "zunder-bt" / "scanning"
def mark_scanning():
    path = scanning_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(str(time.time()))
def scanning_recently():
    try: started = float(scanning_path().read_text())
    except (OSError, ValueError): return False
    return time.time() - started < SCANNING_TTL
