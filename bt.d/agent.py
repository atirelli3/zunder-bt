# bt agent: pinentry helpers, the org.bluez.Agent1 decisions, pairing (bt --pair MAC) and the incoming-pairing helper (bt --discoverable-helper).
import signal, subprocess, syslog, urllib.parse

import core as C

AGENT_PATH = "/archx/zunder/btagent"
AGENT_XML = """<node><interface name="org.bluez.Agent1">
<method name="Release"/><method name="Cancel"/>
<method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
<method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
<method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
<method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/><arg type="q" direction="in"/></method>
<method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
<method name="RequestAuthorization"><arg type="o" direction="in"/></method>
<method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
</interface></node>"""
REQUESTS = ("RequestConfirmation", "RequestAuthorization", "RequestPinCode", "RequestPasskey")
PINENTRY_TIMEOUT, PAIR_TIMEOUT, CONNECT_MS, PAIR_MS, MAX_PASSKEY, HELPER_MAX, MAX_NAME, MAX_PROMPTS = 55, 150, 30000, 90000, 999999, 300, 64, 3
CANCELLED = "ERR 83886179"
DEVICE, ADAPTER, PROPS = "org.bluez.Device1", "org.bluez.Adapter1", "org.freedesktop.DBus.Properties"


# ═══ pinentry
class PinentryError(Exception): pass
def pin_text(s): return C.mark(s)[:MAX_NAME].replace("%", "%25")
def pinentry(desc, command):
    try:
        done = subprocess.run(["pinentry-gnome3"], capture_output=True, text=True, timeout=PINENTRY_TIMEOUT,
                              input=f"SETTITLE Bluetooth\nSETDESC {desc}\nSETPROMPT PIN:\n{command}\n")
    except (OSError, subprocess.TimeoutExpired) as e:
        raise PinentryError(type(e).__name__) from None
    lines = done.stdout.splitlines()
    return lines, next((l for l in reversed(lines) if l.startswith(("OK", "ERR"))), "")
def answer(desc, command):
    try: lines, status = pinentry(desc, command)
    except PinentryError as e: lines, status = [], str(e)
    if status.startswith("OK"): return lines
    if not status.startswith(CANCELLED):
        syslog.syslog(f"bt: pinentry failed: {status or 'no answer'}")
        C.notify(f"pinentry failed: {status or 'no answer'}")
    return None
def confirm(desc): return answer(desc, "CONFIRM") is not None
def ask(desc): return next((urllib.parse.unquote(l[2:]) for l in answer(desc, "GETPIN") or [] if l.startswith("D ")), "")


# ═══ the agent's decisions: None = reject, ("ok",) = accept, ("s", pin) / ("u", passkey) = answer
def mac_of(path):
    mac = path.rsplit("dev_", 1)[-1].replace("_", ":")
    return mac if C.valid_mac(mac) else None
class Agent:
    def __init__(self, bluez, name_of, path=None, max_prompts=None):
        self.bluez, self.name_of, self.path, self.max_prompts, self.prompts = bluez, name_of, path, max_prompts, 0
    def reply(self, sender, method, args):
        if sender != self.bluez: return None
        if method == "AuthorizeService": return ("ok",) if self.path is not None and args[0] == self.path else None
        if method in REQUESTS: return self.request(method, args)
        self.display(method, args)
        return ("ok",)
    def display(self, method, args):
        name = self.name_of(args[0]) if args else ""
        if method == "DisplayPinCode": C.notify(f"Type {args[1]} on {name}, then Enter")
        elif method == "DisplayPasskey" and args[2] == 0: C.notify(f"Type {args[1]:06d} on {name}, then Enter")
    def request(self, method, args):
        mac = mac_of(args[0])
        if mac is None or (self.path is not None and args[0] != self.path): return None
        if self.max_prompts is not None and self.prompts >= self.max_prompts: return None
        self.prompts += 1
        result = self.user_answer(method, f"{pin_text(self.name_of(args[0]))} [{mac}]", args)
        if result is not None and self.path is None: self.path = args[0]
        return result
    def user_answer(self, method, who, args):
        if method == "RequestConfirmation": return ("ok",) if confirm(f"Pair with {who}?%0ACheck that {args[1]:06d} is shown on the device.") else None
        if method == "RequestAuthorization": return ("ok",) if confirm(f"Pair with {who}?") else None
        pin = ask(f"PIN for {who}")
        if method == "RequestPinCode" and pin: return ("s", pin)
        if method == "RequestPasskey" and pin.isascii() and pin.isdigit() and int(pin) <= MAX_PASSKEY: return ("u", int(pin))
        return None


# ═══ callback bodies, kept free of Gio so the selftest can drive them
def error_text(e): return getattr(e, "message", None) or f"{type(e).__name__}: {e}"
def paired_step(finish, name, trust, connect):
    try: finish()
    except Exception as e:
        C.notify("Pairing Failed", C.humanize(error_text(e)))
        return False
    C.notify("Device Paired Successfully", f"Successfully paired with {name}")
    try: trust()
    except Exception as e: C.notify("Trust Failed", C.humanize(error_text(e)))
    connect()
    return True
def connected_step(finish, mac, name):
    try: finish()
    except Exception as e: return C.notify("Connection Failed", C.humanize(error_text(e)))
    C.notify("Connected", f"Connected to {name}")
    C.remember(mac, name)
def guarded(loop, step):
    def callback(*args):
        try: step(*args)
        except Exception as e:
            C.report(e)
            loop.quit()
    return callback
def helper_event(what, props, name_of_changed):
    if what == ADAPTER and props.get("Discoverable") is False: return True
    if what == DEVICE and props.get("Paired") is True:
        C.notify(f"Paired with {name_of_changed()}")
        return True
    return False


# ═══ system bus
class Bus:
    def __init__(self):
        import gi
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        self.owner = self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetNameOwner",
                                        GLib.Variant("(s)", ("org.bluez",)), None, Gio.DBusCallFlags.NONE, -1, None).unpack()[0]
    def call(self, path, iface, method, args=None, timeout=PAIR_MS):
        return self.bus.call_sync("org.bluez", path, iface, method, args, None, self.Gio.DBusCallFlags.NONE, timeout, None)
    def call_async(self, path, iface, method, timeout, done):
        self.bus.call("org.bluez", path, iface, method, None, None, self.Gio.DBusCallFlags.NONE, timeout, None, done)
    def objects(self): return self.call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects").unpack()[0]
    def get(self, path, iface, prop): return self.call(path, PROPS, "Get", self.GLib.Variant("(ss)", (iface, prop))).unpack()[0]
    def set(self, path, iface, prop, signature, value):
        self.call(path, PROPS, "Set", self.GLib.Variant("(ssv)", (iface, prop, self.GLib.Variant(signature, value))))
    def alias(self, path):
        try: return C.clean(self.get(path, DEVICE, "Alias"))
        except self.GLib.Error: return path.rsplit("dev_", 1)[-1].replace("_", ":")
    def serve(self, agent, default):
        def method(conn, sender, obj, iface, m, params, inv):
            try: answer = agent.reply(sender, m, params.unpack())
            except Exception:
                syslog.syslog(traceback.format_exc()[:2000])
                answer = None
            if answer is None: return inv.return_dbus_error("org.bluez.Error.Rejected", "rejected")
            inv.return_value(None if answer[0] == "ok" else self.GLib.Variant(f"({answer[0]})", (answer[1],)))
        self.bus.register_object(AGENT_PATH, self.Gio.DBusNodeInfo.new_for_xml(AGENT_XML).interfaces[0], method, None, None)
        self.call("/org/bluez", "org.bluez.AgentManager1", "RegisterAgent", self.GLib.Variant("(os)", (AGENT_PATH, "KeyboardDisplay")))
        if default: self.call("/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent", self.GLib.Variant("(o)", (AGENT_PATH,)))
    def unserve(self):
        try: self.call("/org/bluez", "org.bluez.AgentManager1", "UnregisterAgent", self.GLib.Variant("(o)", (AGENT_PATH,)))
        except self.GLib.Error as e: syslog.syslog(f"bt: UnregisterAgent failed: {e.message}")


def pair(mac):
    try: bus = Bus()
    except Exception as e: return C.notify("Bluetooth service unavailable", str(e))
    GLib = bus.GLib
    try: objs = bus.objects()
    except GLib.Error as e: return C.notify("Bluetooth service unavailable", e.message)
    path = next((p for p, ifs in objs.items() if ifs.get(DEVICE, {}).get("Address") == mac), None)
    if not path: return C.notify("Pairing Failed", f"{mac} is no longer in range, scan again")
    name = C.clean(objs[path][DEVICE].get("Alias", mac))
    loop = GLib.MainLoop()
    try: bus.serve(Agent(bus.owner, lambda p: name, path), default=False)
    except GLib.Error as e: return C.notify("Pairing Failed", f"pairing agent failed ({e.message})")
    def connected(b, res):
        try: connected_step(lambda: b.call_finish(res), mac, name)
        finally: loop.quit()
    def paired(b, res):
        if not paired_step(lambda: b.call_finish(res), name, lambda: bus.set(path, DEVICE, "Trusted", "b", True),
                           lambda: bus.call_async(path, DEVICE, "Connect", CONNECT_MS, guarded(loop, connected))): loop.quit()
    C.notify(f"Pairing to {name}...")
    bus.call_async(path, DEVICE, "Pair", PAIR_MS, guarded(loop, paired))
    GLib.timeout_add_seconds(PAIR_TIMEOUT, lambda: C.notify("Pairing Failed", "Pairing timed out") or loop.quit())
    loop.run()


def helper():
    bus, failure = None, None
    try:
        bus = Bus()
        GLib = bus.GLib
        adapter = next((p for p, ifs in bus.objects().items() if ADAPTER in ifs), None)
        if adapter is None: raise RuntimeError("no Bluetooth adapter")
        window = min(bus.get(adapter, ADAPTER, "DiscoverableTimeout") or HELPER_MAX, HELPER_MAX)
        bus.serve(Agent(bus.owner, bus.alias, max_prompts=MAX_PROMPTS), default=True)
        loop = GLib.MainLoop()
        def changed(conn, sender, path, iface, signal_name, params):
            what, props, _ = params.unpack()
            if helper_event(what, props, lambda: bus.alias(path)): loop.quit()
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP): GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, loop.quit)
        bus.bus.signal_subscribe("org.bluez", PROPS, "PropertiesChanged", None, None, bus.Gio.DBusSignalFlags.NONE, guarded(loop, changed))
        GLib.timeout_add_seconds(window, loop.quit)
        loop.run()
    except Exception as e:
        failure = e
        C.report(e)
    finally:
        if bus is not None: bus.unserve()
        C.undiscover(f"{type(failure).__name__}: {failure}" if failure else "")
