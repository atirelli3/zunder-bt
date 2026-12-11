# bt selftest: the views (bare commands, Devices, Scan, Discoverable) over the sanitized GetManagedObjects fixture.
import json

import core as C
import rows as W
from selftest_util import Syslog, edit_devices, glyphs, titles, world

BUDS, KEYS, MOUSE, PHONE, GADGET, NAMELESS = ("02:AA:00:00:00:0%d" % n for n in (1, 2, 3, 4, 5, 6))
SOUNDBAR, LAMP = "02:AA:00:00:00:10", "02:AA:00:00:00:11"
ANON = ["02:BB:00:00:00:21", "02:BB:00:00:00:22", "02:BB:00:00:00:23", "02:BB:00:00:00:24"]


def by_title(rows, title): return next(r for r in rows if r["title"] == title)
def edit_adapter(**props):
    def edit(objs):
        for k, v in props.items(): objs["/org/bluez/hci0"]["org.bluez.Adapter1"][k]["data"] = v
    return edit


def t_one_busctl_call_and_no_side_effects():
    with world() as w:
        for q in ("devices ", "scan ", "", "discoverable"):
            w.reset()
            W.build(q)
            assert w.calls() == [("busctl", "--json=short", "call", "org.bluez", "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")], q


def t_bare_view_shows_known_devices_then_four_commands():
    with world() as w:
        rows = W.build("")
        assert titles(rows)[:6] == [NAMELESS, "Anywhere Mouse", "Studio Buds", "Keychron K2", "Mystery Gadget", "Pixel Test"]
        commands = rows[6:]
        assert titles(commands) == ["Bluetooth On/Off", "Scan Devices", "Paired Devices", "Device Discoverable"]
        assert [r["subtitle"] for r in commands] == ["on", "", "", "off"]
        assert [r["hint"] for r in commands] == ["bt off", "bt scan", "bt devices", "bt discoverable"]
        assert glyphs(commands) == [0xF00AF, 0xF0B8C, 0xF0FB0, 0xF1720]
        me, z = C.SELF, w.zunder
        assert commands[0]["action"] == {"run": f"{me} --act off; {z} show 'bt '"}
        assert commands[1]["action"] == {"run": f"{me} --act scan; {z} show 'bt scan '"}
        assert commands[2]["action"] == {"fill": "bt devices "}
        assert commands[3]["action"] == {"run": f"{me} --act discoverable on; {z} show 'bt '"}
        assert all(r["actions"] == [] and "preview" not in r for r in commands)


def t_bare_view_status_when_nothing_connected():
    with world() as w:
        w.fixture(edit_devices(lambda path, ifs: ifs["org.bluez.Device1"]["Connected"].update(data=False)))
        rows = W.build("")
        assert rows[0]["title"] == "On" and rows[0]["subtitle"] == "No device connected"
        assert rows[0]["action"] == {"fill": "bt devices "}
        assert titles(rows)[1:7] == [NAMELESS, "Anywhere Mouse", "Keychron K2", "Mystery Gadget", "Pixel Test", "Studio Buds"]


def t_bare_view_follows_the_adapter_state():
    with world() as w:
        w.fixture(edit_adapter(Powered=False))
        rows = W.build("")
        assert rows[0]["title"] == "Bluetooth is off" and rows[0]["subtitle"] == "Enter turns it on"
        assert rows[0]["action"] == {"run": f"{C.SELF} --act on; {w.zunder} show 'bt '"}
        assert titles(rows[1:]) == ["Bluetooth On/Off", "Scan Devices", "Paired Devices", "Device Discoverable"]
    with world() as w:
        w.fixture(edit_adapter(Discoverable=True))
        rows = W.build("")
        disc = by_title(rows, "Device Discoverable")
        assert disc["subtitle"] == "on" and disc["action"] == {"run": f"{C.SELF} --act discoverable off; {w.zunder} show 'bt '"}


def t_service_down_and_adapter_off_notices():
    with world(FAKE_BUS_FAIL="1") as w:
        rows = W.build("devices ")
        assert titles(rows) == ["Bluetooth service unavailable"] and rows[0]["subtitle"] == "Failed to call method: org.bluez is not running"
        assert rows[0]["action"] == {"fill": "bt "} and ord(rows[0]["glyph"]) == 0xF00AF
        assert titles(W.build("")) == ["Bluetooth service unavailable"]
    with world() as w:
        w.fixture(edit_adapter(Powered=False))
        for view in ("devices ", "scan "):
            rows = W.build(view)
            assert titles(rows) == ["Bluetooth is off"] and rows[0]["subtitle"] == "Enter turns it on"
            assert rows[0]["action"] == {"run": f"{C.SELF} --act on; {w.zunder} show 'bt {view}'"}, view
    with world() as w:
        w.fixture(lambda objs: objs.pop("/org/bluez/hci0"))
        rows = W.build("devices ")
        assert titles(rows) == ["No Bluetooth adapter"] and rows[0]["subtitle"] == "BlueZ reports no controller" and rows[0]["action"] == {"fill": "bt "}


def t_command_words():
    with world() as w:
        assert titles(W.build("off")) == ["Bluetooth On/Off"]
        assert titles(W.build("d")) == ["Paired Devices", "Device Discoverable"]
        assert titles(W.build("sc")) == ["Scan Devices"]
        assert titles(W.build("discoverable")) == ["Device Discoverable"]
        assert titles(W.build("  OFF")) == ["Bluetooth On/Off"]
        rows = W.build("zzz")
        assert titles(rows) == ["No Command Matches"] and rows[0]["subtitle"] == "bt devices zzz looks for a device"
        assert rows[0]["action"] == {"fill": "bt devices zzz"}
        assert titles(W.build("on")) == ["No Command Matches"]
        w.fixture(edit_adapter(Powered=False))
        assert titles(W.build("on")) == ["Bluetooth On/Off"] and titles(W.build("off")) == ["No Command Matches"]
        assert titles(W.build("on now")) == ["No Command Matches"]


def t_devices_sorted_and_labelled():
    with world() as w:
        rows = W.build("devices ")
        assert titles(rows) == [NAMELESS, "Anywhere Mouse", "Studio Buds", "Keychron K2", "Mystery Gadget", "Pixel Test"]
        assert [r["subtitle"] for r in rows] == ["Bluetooth", "Mouse", "Headphones", "Keyboard", "Bluetooth", "Phone"]
        assert [r["hint"] for r in rows] == ["", "40%", "85%", "", "", ""]
        assert glyphs(rows) == [0xF00B1, 0xF098B, 0xF0970, 0xF097B, 0xF00AF, 0xF011C]
        z = w.zunder
        assert [r["action"] for r in rows] == [
            {"run": f"{C.SELF} --act disconnect {NAMELESS}; {z} show 'bt devices '"},
            {"run": f"{C.SELF} --act disconnect {MOUSE}; {z} show 'bt devices '"},
            {"run": f"{C.SELF} --act disconnect {BUDS}; {z} show 'bt devices '"},
            {"run": f"{C.SELF} --act connect {KEYS}; {z} show 'bt devices '"},
            {"run": f"{C.SELF} --act connect {GADGET}; {z} show 'bt devices '"},
            {"run": f"{C.SELF} --act connect {PHONE}; {z} show 'bt devices '"}]
        assert titles(W.build("devices")) == titles(rows)
        assert not any(t in titles(rows) for t in ("Alpha Lamp", "Fake Soundbar Co"))


def t_devices_preview_text():
    with world():
        rows = W.build("devices ")
        assert by_title(rows, "Studio Buds")["preview"] == ("Device Name : Studio Buds\nMAC Address : 02:AA:00:00:00:01\n---\n"
                                                           "Trust Status : Trusted\nConnection Status : Connected\nBattery Level : 85 %")
        assert by_title(rows, "Anywhere Mouse")["preview"] == ("Device Name : Anywhere Mouse\nMAC Address : 02:AA:00:00:00:03\n---\n"
                                                              "Trust Status : Not Trusted\nConnection Status : Connected\nBattery Level : 40 %")
        assert by_title(rows, "Keychron K2")["preview"] == ("Device Name : Keychron K2\nMAC Address : 02:AA:00:00:00:02\n---\n"
                                                           "Trust Status : Trusted\nConnection Status : Disconnected")
        assert by_title(rows, NAMELESS)["preview"] == ("Device Name : 02:AA:00:00:00:06\nMAC Address : 02:AA:00:00:00:06\n---\n"
                                                      "Trust Status : Trusted\nConnection Status : Connected")


def t_battery_only_when_connected():
    with world() as w:
        def edit(path, ifs):
            if path.endswith("00_01"): ifs["org.bluez.Device1"]["Connected"]["data"] = False
        w.fixture(edit_devices(edit))
        buds = by_title(W.build("devices "), "Studio Buds")
        assert buds["hint"] == "" and "Battery" not in buds["preview"]


def t_devices_ctrl_k_menu():
    with world() as w:
        z = w.zunder
        buds = by_title(W.build("devices "), "Studio Buds")
        assert [a["title"] for a in buds["actions"]] == ["Disconnect", "Copy Mac Address: 02:AA:00:00:00:01", "Copy Device Data", "Copy Device Name", "Refresh",
                                                         "Trust", "Forget", "Start Scanning", "Make Discoverable", "Refresh Devices"]
        acts = {a["title"]: {k: v for k, v in a.items() if k != "title"} for a in buds["actions"]}
        assert acts["Disconnect"] == {"run": f"{C.SELF} --act disconnect {BUDS}; {z} show 'bt devices '"}
        assert acts["Copy Mac Address: 02:AA:00:00:00:01"] == {"copy": BUDS}
        assert acts["Copy Device Name"] == {"copy": "Studio Buds"}
        assert acts["Refresh"] == {"run": f"{C.SELF} --act refresh {BUDS}; {z} show 'bt devices '"}
        assert acts["Trust"] == {"run": f"{C.SELF} --act trust {BUDS}; {z} show 'bt devices '"}
        assert acts["Forget"] == {"run": f"{C.SELF} --act forget {BUDS}; {z} show 'bt devices '"}
        assert acts["Start Scanning"] == {"fill": "bt scan"}
        assert acts["Make Discoverable"] == {"run": f"{C.SELF} --act discoverable on; {z} show 'bt devices '"}
        assert acts["Refresh Devices"] == {"run": f"{z} show 'bt devices '"}
        keys = by_title(W.build("devices "), "Keychron K2")
        assert keys["actions"][0] == {"title": "Connect", "run": f"{C.SELF} --act connect {KEYS}; {z} show 'bt devices '"}


def t_copy_device_data_is_the_device1_properties():
    with world():
        buds = by_title(W.build("devices "), "Studio Buds")
        data = json.loads(next(a["copy"] for a in buds["actions"] if a["title"] == "Copy Device Data"))
        assert data["Address"] == BUDS and data["Name"] == "Studio Buds" and data["Icon"] == "audio-headset"
        assert data["Paired"] is True and data["Connected"] is True and data["Trusted"] is True
        assert data["UUIDs"] == ["0000110b-0000-1000-8000-00805f9b34fb"] and data["Class"] == 2360344
        assert data["ManufacturerData"] == {"76": [0, 0, 0, 0]} and data["RSSI"] == -55
        assert "org.bluez.Battery1" not in data and "Percentage" not in data


def t_devices_filter_and_empty_states():
    with world() as w:
        assert titles(W.build("devices bud")) == ["Studio Buds"]
        assert titles(W.build("devices  KEY")) == ["Keychron K2"]
        rows = W.build("devices zz")
        assert titles(rows) == ["No Device Matches"] and rows[0]["action"] == {"fill": "bt devices "} and rows[0]["subtitle"] == "nothing paired matches zz"
        w.fixture(edit_devices(lambda path, ifs: ifs["org.bluez.Device1"]["Paired"].update(data=False)))
        rows = W.build("devices ")
        assert titles(rows) == ["No Devices Found"]
        assert rows[0]["subtitle"] == "No paired Bluetooth devices available. Use the scan command to find new devices."
        assert rows[0]["action"] == {"run": f"{C.SELF} --act scan; {w.zunder} show 'bt scan '"}


def t_markup_characters_never_reach_row_text_but_are_copied_as_is():
    with world() as w:
        w.fixture(edit_devices(lambda path, ifs: ifs["org.bluez.Device1"]["Paired"].update(data=True) if path.endswith("00_10") else None))
        row = by_title(W.build("devices "), "Fake Soundbar Co")
        assert row["preview"].splitlines()[0] == "Device Name : Fake Soundbar Co"
        assert next(a["copy"] for a in row["actions"] if a["title"] == "Copy Device Name") == "Fake <Soundbar> & Co"
        assert titles(W.build("devices <b>")) == ["No Device Matches"]
        assert W.build("devices <b>&")[0]["subtitle"] == "nothing paired matches b"
        assert W.build("a<b>&c")[0]["subtitle"] == "bt devices a b c looks for a device" and W.build("a<b>&c")[0]["action"] == {"fill": "bt devices a<b>&c"}


def t_row_titles_drop_control_characters():
    with world() as w:
        def edit(path, ifs):
            if path.endswith("00_02"): ifs["org.bluez.Device1"]["Alias"]["data"] = ifs["org.bluez.Device1"]["Name"]["data"] = "Key\x07chron\n K2"
        w.fixture(edit_devices(edit))
        assert "Keychron K2" in titles(W.build("devices "))


def t_scan_view_real_names_first():
    with world() as w:
        rows = W.build("scan ")
        assert titles(rows) == ["Alpha Lamp", "Fake Soundbar Co", "Keychron K2", "Mystery Gadget", "Pixel Test"] + ANON
        assert [r["subtitle"] for r in rows] == [LAMP, SOUNDBAR, KEYS, GADGET, PHONE] + ANON
        assert all(r["hint"] == "" and "preview" not in r for r in rows)
        assert glyphs(rows) == [0xF00AF, 0xF02CB, 0xF097B, 0xF00AF, 0xF011C] + [0xF00AF] * 4
        z, me = w.zunder, C.SELF
        assert rows[0]["action"] == {"run": f"{me} --pair {LAMP}; {z} show 'bt scan '"}
        assert rows[2]["action"] == {"run": f"{me} --act connect {KEYS}; {z} show 'bt scan '"}
        assert [a["title"] for a in rows[0]["actions"]] == ["Pair", "Connect", "Rescan"]
        assert rows[0]["actions"] == [{"title": "Pair", "run": f"{me} --pair {LAMP}; {z} show 'bt scan '"},
                                      {"title": "Connect", "run": f"{me} --act connect {LAMP}; {z} show 'bt scan '"},
                                      {"title": "Rescan", "run": f"{me} --act scan; {z} show 'bt scan '"}]
        assert not any(t in titles(rows) for t in ("Studio Buds", "Anywhere Mouse", NAMELESS))


def t_scan_view_shows_a_notice_while_discovering():
    with world() as w:
        rows = W.build("scan ")
        assert rows[0]["title"] != "Scanning for nearby devices…"
        w.fixture(edit_adapter(Discovering=True))
        rows = W.build("scan ")
        assert rows[0]["title"] != "Scanning for nearby devices…", "Discovering alone, with no recent marker, must not show it"
        C.mark_scanning()
        rows = W.build("scan ")
        assert rows[0]["title"] == "Scanning for nearby devices…" and rows[0]["subtitle"] == ""
        assert rows[0]["action"] == {"fill": "bt scan "} and rows[0]["actions"] == [] and "preview" not in rows[0]
        assert titles(rows)[1:] == ["Alpha Lamp", "Fake Soundbar Co", "Keychron K2", "Mystery Gadget", "Pixel Test"] + ANON


def t_scan_command_row_only_without_trailing_space():
    with world() as w:
        rows = W.build("scan")
        assert titles(rows)[:2] == ["Scan Devices", "Alpha Lamp"] and len(rows) == 10
        assert rows[0]["hint"] == "bt scan" and rows[0]["action"] == {"run": f"{C.SELF} --act scan; {w.zunder} show 'bt scan '"}
        assert titles(W.build("scan "))[0] == "Alpha Lamp"
        assert titles(W.build("scan al")) == ["Alpha Lamp"]
        assert titles(W.build("scan 02:BB:00:00:00:22")) == ["02:BB:00:00:00:22"]
        assert titles(W.build("scan KEYCH")) == ["Keychron K2"]
        rows = W.build("scan zz")
        assert titles(rows) == ["No Device Matches"] and rows[0]["action"] == {"fill": "bt scan "}


def t_scan_row_of_a_paired_device_offers_no_pairing():
    with world() as w:
        keys = by_title(W.build("scan "), "Keychron K2")
        z, me = w.zunder, C.SELF
        assert keys["actions"] == [{"title": "Connect", "run": f"{me} --act connect {KEYS}; {z} show 'bt scan '"},
                                   {"title": "Rescan", "run": f"{me} --act scan; {z} show 'bt scan '"}]
        assert keys["action"] == {"run": f"{me} --act connect {KEYS}; {z} show 'bt scan '"}


def t_scan_empty():
    with world() as w:
        w.fixture(edit_devices(lambda path, ifs: ifs["org.bluez.Device1"]["Connected"].update(data=True)))
        rows = W.build("scan ")
        assert titles(rows) == ["No devices found"] and rows[0]["subtitle"] == "Use Rescan to try again"
        assert rows[0]["action"] == {"run": f"{C.SELF} --act scan; {w.zunder} show 'bt scan '"}


def clone_devices(count, paired):
    def edit(objs):
        lamp = objs["/org/bluez/hci0/dev_02_AA_00_00_00_11"]
        for n in range(count):
            mac = "02:CC:00:00:%02X:%02X" % (n // 256, n % 256)
            copy = json.loads(json.dumps(lamp))
            d = copy["org.bluez.Device1"]
            d["Address"]["data"], d["Alias"]["data"], d["Name"] = mac, f"Clone {n:03d}", {"type": "s", "data": f"Clone {n:03d}"}
            d["Paired"]["data"] = paired
            objs["/org/bluez/hci0/dev_" + mac.replace(":", "_")] = copy
    return edit


def t_long_lists_are_capped_with_a_notice():
    for view, paired, base in (("scan ", False, 9), ("devices ", True, 6)):
        with world() as w:
            w.fixture(clone_devices(50 - base, paired))
            rows = W.build(view)
            assert len(rows) == 50 and not rows[-1]["title"].startswith("+"), view
            w.fixture(clone_devices(51 - base, paired))
            rows = W.build(view)
            assert len(rows) == 51 and rows[-1]["title"] == "+1 more, type to filter" and rows[-1]["action"] == {"fill": "bt " + view}, view
            assert rows[-1]["subtitle"] == "" and rows[-1]["actions"] == [] and "preview" not in rows[-1]
            w.fixture(clone_devices(60 - base, paired))
            assert W.build(view)[-1]["title"] == "+10 more, type to filter"
            assert titles(W.build(view + "clone 005")) == ["Clone 005"]


def t_device_data_json_is_built_only_for_emitted_rows():
    with world() as w:
        w.fixture(clone_devices(60, True))
        real, calls = W.json.dumps, []
        W.json.dumps = lambda *a, **k: calls.append(1) or real(*a, **k)
        try:
            rows = W.build("devices ")
        finally:
            W.json.dumps = real
        assert len(rows) == 51 and len(calls) == 50


def t_unreadable_answers_say_why_and_are_logged():
    def drop(iface, path, key):
        def edit(objs): objs[path][iface][key]["data"] = None
        return edit
    dev, adapter = "/org/bluez/hci0/dev_02_AA_00_00_00_01", "/org/bluez/hci0"
    cases = [(drop("org.bluez.Device1", dev, k), f"02:AA:00:00:00:01: {k} is not a boolean") for k in ("Paired", "Connected", "Trusted")]
    cases += [(drop("org.bluez.Adapter1", adapter, k), f"Adapter1: {k} is not a boolean") for k in ("Powered", "Discoverable")]
    for edit, reason in cases:
        with world() as w, Syslog() as log:
            w.fixture(edit)
            assert C.read() == (None, reason) and log == ["bt: " + reason]
            rows = W.build("devices ")
            assert titles(rows) == ["Bluetooth service unavailable"] and rows[0]["subtitle"] == reason
    with world() as w, Syslog():
        w.fixture(lambda objs: objs["/org/bluez/hci0/dev_02_AA_00_00_00_01"]["org.bluez.Device1"].pop("Paired"))
        assert C.read() == (None, "02:AA:00:00:00:01: Paired is not a boolean")
    with world(FAKE_BUS_FAIL="1", FAKE_BUS_ERR=""):
        assert C.read() == (None, "busctl exited 1")
    with world(FAKE_BUS_FAIL="1", FAKE_BUS_ERR="\n\n  first line \x07here\nsecond"):
        assert C.read() == (None, "first line here")
    with world(FAKE_BUS_FAIL="1", FAKE_BUS_ERR="x" * 300):
        assert C.read() == (None, "x" * 200)
    with world() as w, Syslog():
        for exc, reason in ((FileNotFoundError("x"), "busctl could not run: FileNotFoundError"), (C.subprocess.TimeoutExpired("busctl", 10), "busctl could not run: TimeoutExpired")):
            real = C.subprocess.run
            def boom(*a, exc=exc, **k): raise exc
            C.subprocess.run = boom
            try:
                assert C.read() == (None, reason)
            finally:
                C.subprocess.run = real
        w.objects.write_text("not json")
        assert C.read() == (None, "busctl answered unreadably")
        w.objects.write_text('{"type": "x", "data": [{"/a": {"b": 1}}]}')
        assert C.read()[1] == C.NO_ADAPTER


def t_a_parser_bug_is_an_error_row_not_service_unavailable():
    with world() as w, Syslog():
        w.objects.write_text('{"type": "x", "data": [{"/org/bluez/hci0": {"org.bluez.Adapter1": "oops"}}]}')
        rows = W.render("devices ")
        assert titles(rows) == ["bt: AttributeError: 'str' object has no attribute 'get'"]


def t_rfkill_block_is_its_own_state():
    with world() as w:
        def blocked(objs):
            props = objs["/org/bluez/hci0"]["org.bluez.Adapter1"]
            props["Powered"]["data"], props["PowerState"]["data"] = False, "off-blocked"
        w.fixture(blocked)
        rows = W.build("")
        assert rows[0]["title"] == "Blocked by rfkill"
        assert by_title(rows, "Bluetooth On/Off")["subtitle"] == "blocked"
        for view in ("devices ", "scan "):
            rows = W.build(view)
            assert titles(rows) == ["Blocked by rfkill"] and rows[0]["subtitle"] == "Enter unblocks it and turns it on"
            assert rows[0]["action"] == {"run": f"{C.SELF} --act on; {w.zunder} show 'bt {view}'"}


def t_discoverable_view():
    with world() as w:
        rows = W.build("discoverable")
        assert titles(rows) == ["Device Discoverable"] and rows[0]["subtitle"] == "off" and rows[0]["hint"] == "bt discoverable"
        w.fixture(edit_adapter(Discoverable=True))
        rows = W.build("discoverable ")
        assert titles(rows) == ["Device Discoverable"] and rows[0]["subtitle"] == "on"
        assert rows[0]["action"] == {"run": f"{C.SELF} --act discoverable off; {w.zunder} show 'bt '"}


def t_near_miss_keywords_are_not_commands():
    with world():
        for word in ("on", "scan", "devices", "discoverable"):
            assert titles(W.build(word + "~")) == ["No Command Matches"], word


def t_battery_hint_bounds():
    for percent, hint in ((0, "0%"), (100, "100%"), (101, ""), (-1, ""), (255, "")):
        with world() as w:
            def edit(path, ifs):
                if path.endswith("00_01"): ifs["org.bluez.Battery1"]["Percentage"]["data"] = percent
            w.fixture(edit_devices(edit))
            buds = by_title(W.build("devices "), "Studio Buds")
            assert buds["hint"] == hint and ("Battery Level" in buds["preview"]) == bool(hint), percent


def t_name_comes_from_alias_then_name_then_address():
    def rename(alias, name):
        def edit(path, ifs):
            if not path.endswith("00_02"): return
            for key, value in (("Alias", alias), ("Name", name)):
                if value is None: ifs["org.bluez.Device1"].pop(key, None)
                else: ifs["org.bluez.Device1"][key]["data"] = value
        return edit_devices(edit)
    cases = [("My Keys", "Keychron K2", "My Keys"), (None, "Keychron K2", "Keychron K2"), ("Tilde~ K2", "x", "Tilde~ K2"), ("02-AA-00-00-00-02", None, KEYS),
             (None, None, KEYS), ("", "", KEYS)]
    for alias, name, shown in cases:
        with world() as w:
            w.fixture(rename(alias, name))
            assert shown in titles(W.build("devices ")), (alias, name)


def t_copy_device_data_keys_are_sorted():
    with world():
        buds = by_title(W.build("devices "), "Studio Buds")
        data = json.loads(next(a["copy"] for a in buds["actions"] if a["title"] == "Copy Device Data"))
        assert list(data) == sorted(data) and len(data) > 10


def t_scan_filter_without_a_hit_says_so():
    with world():
        rows = W.build("scan zz")
        assert rows[0]["subtitle"] == "nothing nearby matches zz"


def t_glyph_and_type_tables():
    idle_connected = {"headphones": (0xF02CB, 0xF0970), "keyboard": (0xF097B, 0xF030C), "mouse": (0xF037D, 0xF098B), "phone": (0xF011C, 0xF0121),
                      "gamepad": (0xF1919, 0xF0296), "camera": (0xF0D5D, 0xF0100), "printer": (0xF1786, 0xF042A), "network": (0xF0C9D, 0xF06F3),
                      "computer": (0xF01C5, 0xF0AAB), "bluetooth": (0xF00AF, 0xF00B1)}
    icons = {"headphones": "audio-headphones", "keyboard": "input-keyboard", "mouse": "input-mouse", "phone": "phone", "gamepad": "input-gaming",
             "camera": "camera-video", "printer": "printer", "network": "network-wireless", "computer": "computer", "bluetooth": "modem"}
    for kind, (idle, conn) in idle_connected.items():
        assert (ord(C.glyph(icons[kind], False)), ord(C.glyph(icons[kind], True))) == (idle, conn), kind
    labels = {"audio-headset": "Headphones", "audio-headphones": "Headphones", "audio-card": "Headphones", "input-keyboard": "Keyboard", "input-mouse": "Mouse",
              "phone": "Phone", "input-gaming": "Gamepad", "camera-photo": "Camera", "camera-video": "Camera", "printer": "Printer",
              "network-wireless": "Network", "network-wired": "Network", "computer": "Computer", "modem": "Bluetooth", "": "Bluetooth", "Joystick-X": "Gamepad", "smartphone": "Phone",
              "mobile": "Phone", "laptop": "Computer", "gamepad": "Gamepad", "wireless-lan": "Network", "video": "Camera"}
    for icon, label in labels.items(): assert C.device_type(icon) == label, icon
