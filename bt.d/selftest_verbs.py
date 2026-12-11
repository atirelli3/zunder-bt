# bt selftest: the action verbs (bt --act ...) against fake bluetoothctl / notify-send, toast strings, the humanized errors, the last-device file.
import os, sys, types
from pathlib import Path

import core as C
import verbs as V
from selftest_util import Syslog, edit_devices, env, world

KEYS, BUDS, SOUNDBAR = "02:AA:00:00:00:02", "02:AA:00:00:00:01", "02:AA:00:00:00:10"
BUSCTL = ("busctl", "--json=short", "call", "org.bluez", "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
NOTE = ("notify-send", "-a", "Bluetooth", "--")
WARN_TITLE = "Failed to disconnect. Reconnecting anyway…"


def toast(*parts): return NOTE + parts
def last_file(w): return Path(w.root / "home" / ".local" / "state" / "zunder-bt" / "last")


def t_connect_toasts_and_last_device():
    with world() as w:
        V.run("connect", KEYS)
        assert w.calls() == [BUSCTL, toast("Connecting to Keychron K2"), ("bluetoothctl", "connect", KEYS), toast("Connected", "Connected to Keychron K2")]
        assert last_file(w).read_text() == f"{KEYS}\tKeychron K2\n"
        assert sorted(p.name for p in last_file(w).parent.iterdir()) == ["last"]
        assert C.load_last() == (KEYS, "Keychron K2")


def t_connect_failure_is_humanized_and_keeps_last():
    with world(FAKE_CTL_FAIL_ON="connect") as w:
        V.run("connect", KEYS)
        assert w.calls()[-1] == toast("Connection Failed", "Connection failed. Try again.")
        assert not last_file(w).exists()
    with world(FAKE_CTL_OUT="Failed to connect: org.bluez.Error.NotAvailable") as w:
        V.run("connect", KEYS)
        assert w.calls()[-1] == toast("Connection Failed", "Device is not available. It may be off or out of range.")
    with world(FAKE_CTL_OUT="") as w:
        V.run("connect", KEYS)
        assert w.calls()[-1] == toast("Connection Failed", "No answer from bluetoothctl")


def t_success_is_the_printed_pattern_and_ansi_is_stripped():
    with world(FAKE_CTL_OUT="\x1b[0;92mConnection successful\x1b[0m") as w:
        V.run("connect", KEYS)
        assert w.calls()[-1] == toast("Connected", "Connected to Keychron K2")
    with world(FAKE_CTL_OUT="Device 02:AA:00:00:00:02 already connected") as w:
        V.run("connect", KEYS)
        assert w.calls()[-1] == toast("Connected", "Connected to Keychron K2")
    with world(FAKE_CTL_OUT="Attempting to connect to 02:AA:00:00:00:02", FAKE_CTL_RC="0") as w:
        V.run("connect", KEYS)
        assert w.calls()[-1] == toast("Connection Failed", "Attempting to connect to 02:AA:00:00:00:02")


def t_unknown_device_falls_back_to_its_address():
    with world() as w:
        V.run("connect", "02:AA:00:00:00:99")
        assert w.calls()[1] == toast("Connecting to 02:AA:00:00:00:99")
        assert C.load_last() == ("02:AA:00:00:00:99", "02:AA:00:00:00:99")


def t_bluetoothctl_that_cannot_run_is_reported():
    with world() as w:
        real = C.subprocess.run
        def boom(*a, **k): raise FileNotFoundError("no bluetoothctl")
        C.subprocess.run = boom
        try:
            out = C.ctl("connect", KEYS)
        finally:
            C.subprocess.run = real
        assert out == (None, "bluetoothctl could not run: FileNotFoundError")
        def slow(*a, **k): raise C.subprocess.TimeoutExpired("bluetoothctl", 1)
        C.subprocess.run = slow
        try:
            assert C.ctl("connect", KEYS) == (None, "bluetoothctl could not run: TimeoutExpired")
        finally:
            C.subprocess.run = real
        for partial, shown in ((b"Discovery started\n", "Discovery started\n"), ("Hi \x1b[0mthere", "Hi there"), (b"\xff\nDiscovery started\n", "\ufffd\nDiscovery started\n")):
            def cut(*a, partial=partial, **k): raise C.subprocess.TimeoutExpired("bluetoothctl", 20, output=partial)
            C.subprocess.run = cut
            try:
                assert C.ctl("scan") == (None, shown)
            finally:
                C.subprocess.run = real


def t_other_device_verbs():
    cases = [("disconnect", BUDS, ["Disconnecting from Studio Buds"], ("Disconnected", "Disconnected from Studio Buds"), ("disconnect", BUDS),
              ("Disconnection Failed", "Disconnection failed.")),
             ("forget", BUDS, ["Removing Studio Buds"], ("Removed", "Studio Buds removed successfully"), ("remove", BUDS),
              ("Removal Failed", "Failed to remove: org.bluez.Error.Failed")),
             ("trust", BUDS, ["Trusting Studio Buds"], ("Trusted", "Studio Buds trusted successfully"), ("trust", BUDS),
              ("Trust Failed", "Failed to trust: org.bluez.Error.Failed"))]
    for verb, mac, progress, ok, ctl, failure in cases:
        with world() as w:
            V.run(verb, mac)
            assert w.calls() == [BUSCTL, toast(*progress), ("bluetoothctl",) + ctl, toast(*ok)], verb
            assert not last_file(w).exists(), verb
        with world(FAKE_CTL_FAIL_ON=ctl[0]) as w:
            V.run(verb, mac)
            assert w.calls()[-1] == toast(*failure), verb


def t_toast_text_is_markup_escaped():
    with world() as w:
        V.run("trust", SOUNDBAR)
        assert w.calls()[1] == toast("Trusting Fake &lt;Soundbar&gt; &amp; Co")
        assert w.calls()[-1] == toast("Trusted", "Fake &lt;Soundbar&gt; &amp; Co trusted successfully")
    with world(FAKE_CTL_OUT="Failed to set trust: <b>boom</b> & more") as w:
        V.run("trust", SOUNDBAR)
        assert w.calls()[-1] == toast("Trust Failed", "Failed to trust device.")
    with world(FAKE_CTL_OUT="weird <i>error</i> & more") as w:
        V.run("trust", SOUNDBAR)
        assert w.calls()[-1] == toast("Trust Failed", "weird &lt;i&gt;error&lt;/i&gt; &amp; more")


def t_humanize_table():
    table = [("x ConnectionAttemptFailed x", "Device unreachable. Ensure it's in pairing mode and in range."),
             ("org.bluez.Error.AuthenticationFailed", "Pairing was rejected or failed. Try again."),
             ("org.bluez.Error.NotReady", "Bluetooth adapter not ready. Try turning it off and on."),
             ("Resource Not Ready", "Bluetooth adapter not ready. Try Rescan in a moment."),
             ("org.bluez.Error.NotAvailable", "Device is not available. It may be off or out of range."),
             ("org.bluez.Error.NotPaired", "Device is not paired. Pair it first."),
             ("org.bluez.Error.AlreadyExists", "Device is already paired."),
             ("Failed to pair: org.bluez.Error.AlreadyExists", "Device is already paired."),
             ("Failed to pair: boom", "Pairing failed. Ensure the device is in pairing mode."),
             ("Failed to connect: boom", "Connection failed. Try again."),
             ("Failed to disconnect: boom", "Disconnection failed."),
             ("Failed to set trust: boom", "Failed to trust device."),
             ("Failed to set discoverable: boom", "Failed to change discoverable state.")]
    for raw, message in table: assert C.humanize(raw) == message, raw
    assert C.humanize("FAILED TO CONNECT") == "Connection failed. Try again."
    assert C.humanize("Failed to connect: org.bluez.Error.NotAvailable") == "Device is not available. It may be off or out of range."
    assert C.humanize("first line\nlast  line here\n\n") == "last line here"
    assert C.humanize("") == "No answer from bluetoothctl"
    assert C.humanize("x" * 500) == "x" * 200


def t_refresh_disconnects_waits_and_reconnects():
    with world() as w:
        slept = []
        real = V.time
        V.time = types.SimpleNamespace(sleep=slept.append)
        try:
            V.run("refresh", BUDS)
        finally:
            V.time = real
        assert slept == [2]
        assert w.calls() == [BUSCTL, ("bluetoothctl", "disconnect", BUDS), toast("Connecting to Studio Buds"), ("bluetoothctl", "connect", BUDS),
                             toast("Connected", "Connected to Studio Buds")]
    with world(FAKE_CTL_FAIL_ON="disconnect") as w:
        V.time = types.SimpleNamespace(sleep=lambda s: None)
        try:
            V.run("refresh", BUDS)
        finally:
            V.time = real
        assert w.calls() == [BUSCTL, ("bluetoothctl", "disconnect", BUDS), toast(WARN_TITLE), toast("Connecting to Studio Buds"), ("bluetoothctl", "connect", BUDS),
                             toast("Connected", "Connected to Studio Buds")]


def t_power_on_reconnects_the_last_device():
    with world() as w:
        V.run("on")
        assert w.calls() == [("rfkill", "unblock", "bluetooth"), ("bluetoothctl", "power", "on"), toast("Bluetooth On", "Bluetooth adapter powered on")]
        w.reset()
        C.save_last(KEYS, "Keychron K2")
        V.run("on")
        assert w.calls() == [("rfkill", "unblock", "bluetooth"), ("bluetoothctl", "power", "on"), toast("Bluetooth On", "Bluetooth adapter powered on"), BUSCTL,
                             toast("Connecting to Keychron K2"), ("bluetoothctl", "connect", KEYS), toast("Connected", "Connected to Keychron K2")]
        w.reset()
        C.save_last(BUDS, "Studio Buds")
        V.run("on")
        assert w.calls() == [("rfkill", "unblock", "bluetooth"), ("bluetoothctl", "power", "on"), toast("Bluetooth On", "Bluetooth adapter powered on"), BUSCTL]
        w.reset()
        last_file(w).write_text("not-a-mac\tname\n")
        V.run("on")
        assert w.calls() == [("rfkill", "unblock", "bluetooth"), ("bluetoothctl", "power", "on"), toast("Bluetooth On", "Bluetooth adapter powered on"),
                             toast("Could not read the last device", "the last-device file is corrupt")]
        w.reset()
        last_file(w).unlink()
        last_file(w).mkdir()
        V.run("on")
        assert w.calls()[3][:4] == NOTE and w.calls()[3][4] == "Could not read the last device" and "Is a directory" in w.calls()[3][5] and len(w.calls()) == 4


def t_a_failed_reconnect_after_power_on_stays_quiet():
    with world(FAKE_CTL_FAIL_ON="connect") as w:
        C.save_last(KEYS, "Keychron K2")
        V.run("on")
        assert w.calls() == [("rfkill", "unblock", "bluetooth"), ("bluetoothctl", "power", "on"), toast("Bluetooth On", "Bluetooth adapter powered on"), BUSCTL,
                             toast("Connecting to Keychron K2"), ("bluetoothctl", "connect", KEYS)]
        assert C.load_last() == (KEYS, "Keychron K2")


def t_power_failure_and_off():
    with world(FAKE_CTL_FAIL_ON="power") as w:
        C.save_last(KEYS, "Keychron K2")
        V.run("on")
        assert w.calls() == [("rfkill", "unblock", "bluetooth"), ("bluetoothctl", "power", "on"), toast("Failed to turn Bluetooth on", "Failed to power: org.bluez.Error.Failed")]
        w.reset()
        V.run("off")
        assert w.calls() == [("bluetoothctl", "power", "off"), toast("Failed to turn Bluetooth off", "Failed to power: org.bluez.Error.Failed")]
    with world(FAKE_CTL_OUT="Failed to set power on: org.bluez.Error.Blocked") as w:
        V.run("on")
        assert w.calls()[-1] == toast("Failed to turn Bluetooth on", "Failed to set power on: org.bluez.Error.Blocked")
    with world() as w:
        V.run("off")
        assert w.calls() == [("bluetoothctl", "power", "off"), toast("Bluetooth Off", "Bluetooth adapter powered off")]


def must_not_spawn(): raise AssertionError("must not spawn while adapter is off/unreadable/already scanning")


def t_scan_spawns_ticker_and_powers_on_first():
    with world() as w:
        spawned = []
        V.run("scan", scan_spawn=lambda: spawned.append(1))
        assert w.calls() == [BUSCTL] and spawned == [1]
    with world() as w:
        w.fixture(off_adapter)
        spawned = []
        V.run("scan", scan_spawn=lambda: spawned.append(1))
        assert w.calls() == [BUSCTL, ("rfkill", "unblock", "bluetooth"), ("bluetoothctl", "power", "on")] and spawned == [1]
    with world(FAKE_CTL_FAIL_ON="power") as w:
        w.fixture(off_adapter)
        V.run("scan", scan_spawn=must_not_spawn)
        assert w.calls() == [BUSCTL, ("rfkill", "unblock", "bluetooth"), ("bluetoothctl", "power", "on"),
                             toast("Failed to turn Bluetooth on", "Failed to power: org.bluez.Error.Failed")]
    with world(FAKE_BUS_FAIL="1") as w:
        V.run("scan", scan_spawn=must_not_spawn)
        assert w.calls() == [BUSCTL, toast("Bluetooth service unavailable", "Failed to call method: org.bluez is not running")]
    with world() as w:
        w.fixture(lambda objs: objs["/org/bluez/hci0"]["org.bluez.Adapter1"]["Discovering"].update(data=True))
        C.mark_scanning()
        V.run("scan", scan_spawn=must_not_spawn)
        assert w.calls() == [BUSCTL]
    with world() as w:
        w.fixture(lambda objs: objs["/org/bluez/hci0"]["org.bluez.Adapter1"]["Discovering"].update(data=True))
        spawned = []
        V.run("scan", scan_spawn=lambda: spawned.append(1))
        assert w.calls() == [BUSCTL] and spawned == [1]
    with world() as w:
        def refuse(): raise OSError("boom")
        V.run("scan", scan_spawn=refuse)
        assert w.calls()[-1] == toast("Scan Failed", "boom")


def t_scan_ticker_is_launched_detached():
    seen = []
    V.spawn_scan_ticker(lambda *a, **k: seen.append((a, k)))
    assert seen == [(([sys.executable, C.SELF_PATH, "--scan-ticker"],),
                     {"start_new_session": True, "stdin": V.subprocess.DEVNULL, "stdout": V.subprocess.DEVNULL, "stderr": V.subprocess.DEVNULL})]


def t_scan_ticker_runs_bluetoothctl_and_ticks_refresh_in_place():
    with world() as w:
        V.scan_ticker(sleep=lambda s: None)
        assert w.calls("bluetoothctl") == [("bluetoothctl", "--timeout", "10", "scan", "on")]
        assert w.calls("zunder") == [("zunder", "refresh", "bt scan")] * 13
        assert w.calls("notify-send") == []
    with world(FAKE_CTL_OUT="Failed to start discovery: org.bluez.Error.NotReady") as w:
        V.scan_ticker(sleep=lambda s: None)
        assert w.calls("notify-send") == [toast("Scan Failed", "Bluetooth adapter not ready. Try turning it off and on.")]


def t_scan_ticker_kills_a_hanging_bluetoothctl():
    class FakeProc:
        def __init__(self): self.killed = False
        def wait(self, timeout=None):
            if not self.killed: raise V.subprocess.TimeoutExpired(("bluetoothctl",), timeout)
        def kill(self): self.killed = True
    proc = FakeProc()
    with world() as w:
        V.scan_ticker(sleep=lambda s: None, popen=lambda *a, **k: proc, run=lambda *a, **k: None)
        assert proc.killed
        assert w.calls("notify-send") == [toast("Scan Failed", "No answer from bluetoothctl")]


def off_adapter(objs): objs["/org/bluez/hci0"]["org.bluez.Adapter1"]["Powered"]["data"] = False


def t_discoverable_on_off_and_helper():
    started = []
    with world() as w:
        V.run("discoverable", "on", spawn=lambda: started.append(1))
        assert w.calls() == [BUSCTL, ("bluetoothctl", "discoverable", "on"), toast("Device is now discoverable", "Other devices can now find and pair with this device")]
        assert started == [1]
        w.reset()
        V.run("discoverable", "off", spawn=lambda: started.append(2))
        assert w.calls() == [("bluetoothctl", "discoverable", "off"), toast("Undiscoverable", "Device is no longer discoverable")]
        assert started == [1]
    with world(FAKE_CTL_FAIL_ON="discoverable") as w:
        V.run("discoverable", "on", spawn=lambda: started.append(3))
        assert w.calls()[-1] == toast("Discoverable Failed", "Failed to discoverable: org.bluez.Error.Failed")
        V.run("discoverable", "off", spawn=lambda: started.append(4))
        assert w.calls()[-1] == toast("Undiscoverable Failed", "Failed to discoverable: org.bluez.Error.Failed") and started == [1]
    with world(FAKE_CTL_OUT="Failed to set discoverable: org.bluez.Error.Failed") as w:
        V.run("discoverable", "on", spawn=lambda: started.append(5))
        assert w.calls()[-1] == toast("Discoverable Failed", "Failed to change discoverable state.")
    with world() as w:
        def refuse(): raise OSError("boom")
        V.run("discoverable", "on", spawn=refuse)
        assert w.calls()[2:] == [toast("Device is now discoverable", "Other devices can now find and pair with this device"), ("bluetoothctl", "discoverable", "off"),
                                 toast("Pairing agent did not start", "boom; Discoverable turned off")]
    with world() as w:
        w.fixture(lambda objs: objs["/org/bluez/hci0"]["org.bluez.Adapter1"]["Discoverable"].update(data=True))
        V.run("discoverable", "on", spawn=lambda: started.append(6))
        assert w.calls() == [BUSCTL, ("bluetoothctl", "discoverable", "on"), toast("Device is now discoverable", "Other devices can now find and pair with this device")]
        assert started == [1]
    with world() as w:
        w.reset()
        with env(FAKE_CTL_FAIL_ON="discoverable"):
            C.undiscover("boom")
        assert w.calls() == [("bluetoothctl", "discoverable", "off"), toast("Undiscoverable Failed", "Failed to discoverable: org.bluez.Error.Failed")]
        w.reset()
        C.undiscover()
        assert w.calls() == [("bluetoothctl", "discoverable", "off")]


def t_helper_is_launched_detached():
    seen = []
    V.spawn_helper(lambda *a, **k: seen.append((a, k)))
    assert seen == [(([sys.executable, C.SELF_PATH, "--discoverable-helper"],),
                     {"start_new_session": True, "stdin": V.subprocess.DEVNULL, "stdout": V.subprocess.DEVNULL, "stderr": V.subprocess.DEVNULL})]


def t_last_device_file_is_atomic_and_validated():
    with world() as w:
        assert C.load_last() is None
        C.save_last(KEYS, "Keychron K2")
        C.save_last(BUDS, "Studio\tBuds\n")
        assert last_file(w).read_text() == f"{BUDS}\tStudioBuds\n"
        assert (last_file(w).parent.stat().st_mode & 0o777) == 0o700 and (last_file(w).stat().st_mode & 0o777) == 0o600
        assert sorted(p.name for p in last_file(w).parent.iterdir()) == ["last"]
        for bad in (b"02:aa:00:00:00:01\tlower\n", b"\xff\xfe\n", b"", b"\n"):
            last_file(w).write_bytes(bad)
            try: C.load_last()
            except ValueError as e: assert str(e) == "the last-device file is corrupt", bad
            else: raise AssertionError(bad)
        last_file(w).write_text(f"{BUDS}\n")
        assert C.load_last() == (BUDS, BUDS)


def scanning_file(w): return Path(w.root / "home" / ".local" / "state" / "zunder-bt" / "scanning")


def t_scanning_marker_expires_after_its_ttl():
    with world() as w:
        assert C.scanning_recently() is False
        C.mark_scanning()
        assert C.scanning_recently() is True
        assert (scanning_file(w).parent.stat().st_mode & 0o777) == 0o700
        scanning_file(w).write_text(str(C.time.time() - C.SCANNING_TTL - 1))
        assert C.scanning_recently() is False
        scanning_file(w).write_text("not a number")
        assert C.scanning_recently() is False


def t_the_trial_zunder_is_the_fallback_binary():
    with world():
        real = C.shutil.which
        C.shutil.which = lambda name: None
        try:
            assert C.zunder() == os.path.expanduser("~") + "/.cache/zunder-trial/zunder-0.3.6/zunder"
            assert C.reopen("scan ") == f"{os.path.expanduser('~')}/.cache/zunder-trial/zunder-0.3.6/zunder show 'bt scan '"
        finally:
            C.shutil.which = real


def t_every_process_has_a_timeout():
    seen = []
    real = C.subprocess.run
    def spy(cmd, **kw):
        seen.append((cmd[0], cmd[1] if len(cmd) > 1 else "", kw.get("timeout")))
        return real(cmd, **kw)
    with world():
        C.subprocess.run = spy
        try:
            V.run("scan", scan_spawn=lambda: None)
            V.run("on")
            V.run("connect", KEYS)
        finally:
            C.subprocess.run = real
    assert set(seen) == {("busctl", "--json=short", 10), ("notify-send", "-a", 5), ("bluetoothctl", "connect", 30),
                         ("bluetoothctl", "power", 30), ("rfkill", "unblock", 5)}


def t_success_patterns_of_every_verb_and_odd_output():
    with world(FAKE_CTL_OUT="Device disconnected") as w:
        V.run("disconnect", BUDS)
        assert w.calls()[-1] == toast("Disconnected", "Disconnected from Studio Buds")
    with world(FAKE_CTL_OUT="Failed to connect: org.bluez.Error.ConnectionAttemptFailed") as w:
        V.run("connect", KEYS)
        assert w.calls()[-1] == toast("Connection Failed", "Device unreachable. Ensure it's in pairing mode and in range.")
    with world(FAKE_CTL_OUT="\x1b[1;31mweird error\x1b[0m") as w:
        V.run("connect", KEYS)
        assert w.calls()[-1] == toast("Connection Failed", "weird error")
    with world(FAKE_CTL_BYTES=r"\377\nConnection successful\n") as w:
        V.run("connect", KEYS)
        assert w.calls()[-1] == toast("Connected", "Connected to Keychron K2")


def t_undecodable_bytes_do_not_crash_the_read():
    with world() as w:
        w.objects.write_bytes(w.objects.read_bytes().replace(b"Studio Buds", b"Studio \xffBuds"))
        assert "Studio �Buds" in [d["name"] for d in C.read()[0]["devices"]]


def t_toast_falls_back_to_syslog_when_notify_send_does_not_work():
    with world() as w, Syslog() as log:
        real = C.subprocess.run
        def boom(*a, **k): raise FileNotFoundError("notify-send")
        C.subprocess.run = boom
        try:
            C.notify("Title", "Body")
            C.notify("Only title")
        finally:
            C.subprocess.run = real
        assert log == ["bt: Title Body", "bt: Only title"]
        with env(FAKE_NOTIFY_RC="1"):
            C.notify("No daemon", "no session bus")
        assert log[2:] == ["bt: No daemon no session bus"] and w.calls() == [toast("No daemon", "no session bus")]
        C.notify("Fine")
        assert len(log) == 3
        with env(FAKE_NOTIFY_RC="1"):
            C.notify("T", "x" * 2000)
        assert len(log[3]) == 1000


def t_reports_are_capped():
    with world() as w, Syslog() as log:
        try: raise RuntimeError("x" * 5000)
        except RuntimeError as e: C.report(e)
        assert len(log[0]) == 2000 and w.calls() == [toast("bt: RuntimeError: " + "x" * 182)]


def t_hostile_device_names_cannot_fake_success():
    with world() as w:
        def rename(path, ifs):
            if path.endswith("00_02"): ifs["org.bluez.Device1"]["Alias"]["data"] = ifs["org.bluez.Device1"]["Name"]["data"] = "Connection successful"
        w.fixture(edit_devices(rename))
        hostile = "Attempting to connect to Connection successful\n[CHG] Device 02:AA:00:00:00:02 Name: Connection successful\nFailed to connect: org.bluez.Error.Failed"
        with env(FAKE_CTL_OUT=hostile):
            V.run("connect", KEYS)
        assert w.calls()[-1] == toast("Connection Failed", "Connection failed. Try again.") and not last_file(w).exists()
        w.reset()
        with env(FAKE_CTL_OUT="Attempting to connect to Connection successful"):
            V.run("connect", KEYS)
        assert w.calls()[-1] == toast("Connection Failed", "Attempting to connect to Connection successful")
        w.reset()
        with env(FAKE_CTL_OUT="Connection successful", FAKE_CTL_RC="1"):
            V.run("connect", KEYS)
        assert w.calls()[-1] == toast("Connection Failed", "Connection successful")
        w.reset()
        with env(FAKE_CTL_OUT="Device 02:AA:00:00:00:02 connected: Connection successful"):
            V.run("connect", KEYS)
        assert w.calls()[-1][4] == "Connection Failed"
        w.reset()
        with env(FAKE_CTL_OUT="  Connection successful\r"):
            V.run("connect", KEYS)
        assert w.calls()[-1] == toast("Connected", "Connected to Connection successful")
        for verb, text in (("trust", "Changing 02:AA:00:00:00:01 trust succeeded"), ("forget", "Device has been removed"), ("disconnect", "Disconnection successful")):
            for out, rc, good in ((text, "0", True), (text, "1", False), ("x " + text, "0", False), (text + " x", "0", False)):
                w.reset()
                with env(FAKE_CTL_OUT=out, FAKE_CTL_RC=rc):
                    V.run(verb, BUDS)
                assert (w.calls()[-1][4] in ("Trusted", "Removed", "Disconnected")) == good, (verb, out, rc)


def t_failing_to_remember_the_last_device_is_reported():
    with world() as w:
        real = C.save_last
        def full(mac, name): raise OSError("disk full")
        C.save_last = full
        try:
            V.run("connect", KEYS)
        finally:
            C.save_last = real
        assert w.calls()[-1] == toast("Could not remember the last device", "disk full")


def t_a_failed_atomic_write_leaves_no_temp_file():
    with world() as w:
        C.save_last(KEYS, "Keychron K2")
        seen = []
        real = C.os.replace
        def boom(src, dst): seen.append(os.path.basename(src)); raise OSError("no space")
        C.os.replace = boom
        try:
            try: C.save_last(BUDS, "Studio Buds")
            except OSError as e: assert str(e) == "no space"
            else: raise AssertionError("the write error must surface")
        finally:
            C.os.replace = real
        assert len(seen) == 1 and seen[0].startswith(".last-")
        assert sorted(p.name for p in last_file(w).parent.iterdir()) == ["last"] and last_file(w).read_text() == f"{KEYS}\tKeychron K2\n"
        C.save_last(BUDS, "Tilde~")
        assert C.load_last() == (BUDS, "Tilde~")


def t_act_requests_the_entry_accepts():
    macs = ["02:AA:00:00:00:02"]
    ok = [["on"], ["off"], ["scan"], ["discoverable", "on"], ["discoverable", "off"]] + [[v] + macs for v in ("connect", "disconnect", "forget", "trust", "refresh")]
    bad = [[], ["on", "x"], ["off", "x"], ["scan", "x"], ["discoverable"], ["discoverable", "x"], ["discoverable", "on", "x"], ["connect"], ["connect", "02:AA:00:00:00:0"],
           ["connect", "02:AA:00:00:00:02:03"], ["connect", "02:AA:00:00:00:0G"], ["pair"] + macs, ["forget", "02:AA:00:00:00:02\n"], ["connect", None], ["frob"] + macs,
           ["connect"] + macs + ["x"]]
    for a in ok: assert C.valid_act(a) is True, a
    for a in bad: assert C.valid_act(a) is False, a


def t_toast_titles_keep_apostrophes():
    with world() as w:
        C.notify("Bob's Buds", "it's \"on\"")
        assert w.calls() == [toast("Bob's Buds", "it's \"on\"")]
