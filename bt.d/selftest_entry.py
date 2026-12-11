# bt selftest: the plugin file itself run as zunder runs it (query as ONE argv element, --act / --pair / --selftest entries, header lines).
import contextlib, importlib.machinery, io, json, subprocess, sys, types

import agent as A
import core as C
import rows as W
from selftest_util import Syslog, world

NOTE = ("notify-send", "-a", "Bluetooth", "--")
BAD = NOTE + ("bt: bad request",)
MAC = "02:AA:00:00:00:01"
HEADER = ["bt — Bluetooth commands: on/off, scan, devices, discoverable",
          "bt on/off — turn Bluetooth on (reconnects the last device) or off, whichever applies",
          "bt devices [filter] — paired devices: Enter connects or disconnects, Ctrl+K copies, trusts, refreshes, forgets",
          "bt scan [filter] — scan 10 s, then pair or connect a nearby device",
          "bt discoverable — let other devices find and pair with this one"]


def plugin(*args, **kw):
    return subprocess.run([sys.executable, "-B", C.SELF_PATH, *args], capture_output=True, text=True, timeout=30, **kw)


def t_query_is_one_argv_element_and_prints_json_lines():
    with world() as w:
        done = plugin("devices ")
        assert done.returncode == 0 and done.stderr == ""
        rows = [json.loads(line) for line in done.stdout.splitlines()]
        assert [r["title"] for r in rows] == ["02:AA:00:00:00:06", "Anywhere Mouse", "Studio Buds", "Keychron K2", "Mystery Gadget", "Pixel Test"]
        assert rows[2]["hint"] == "85%" and ord(rows[2]["glyph"]) == 0xF0970
        assert [r["title"] for r in map(json.loads, plugin().stdout.splitlines())] == \
            ["02:AA:00:00:00:06", "Anywhere Mouse", "Studio Buds", "Keychron K2", "Mystery Gadget", "Pixel Test",
             "Bluetooth On/Off", "Scan Devices", "Paired Devices", "Device Discoverable"]
        pointer = [json.loads(line) for line in plugin("--act connect 02:AA:00:00:00:02").stdout.splitlines()]
        assert [r["title"] for r in pointer] == ["No Command Matches"]
        assert w.calls("bluetoothctl") == []


def t_act_entry_validates_everything_before_running():
    with world() as w:
        for args in (("--act", "connect", "02:AA:00:00:00:02;id"), ("--act", "connect", "02:aa:00:00:00:02"), ("--act", "connect"), ("--act", "frob", "02:AA:00:00:00:02"),
                     ("--act", "on", "extra"), ("--act", "discoverable", "maybe"), ("--act", "discoverable"), ("--act", "scan", "02:AA:00:00:00:02"),
                     ("--act", "connect", "02:AA:00:00:00:02", "x"), ("--pair", "zz"), ("--pair", "02:AA:00:00:00:02;id")):
            w.reset()
            done = plugin(*args)
            assert w.calls() == [BAD] and done.returncode == 2, args
        w.reset()
        assert plugin("--act", "connect", "02:AA:00:00:00:02").returncode == 0
        assert ("bluetoothctl", "connect", "02:AA:00:00:00:02") in w.calls()
        w.reset()
        assert plugin("--act", "off").returncode == 0 and w.calls("bluetoothctl") == [("bluetoothctl", "power", "off")]


def load_entry():
    module = types.ModuleType("bt_entry")
    importlib.machinery.SourceFileLoader("bt_entry", C.SELF_PATH).exec_module(module)
    return module


def t_pair_and_helper_routes():
    import verbs
    entry, seen = load_entry(), []
    real_pair, real_helper, real_ticker = A.pair, A.helper, verbs.scan_ticker
    A.pair, A.helper, verbs.scan_ticker = lambda mac: seen.append(("pair", mac)), lambda: seen.append(("helper",)), lambda: seen.append(("ticker",))
    try:
        with world() as w:
            entry.main(["--pair", "02:AA:00:00:00:02"])
            entry.main(["--discoverable-helper"])
            entry.main(["--scan-ticker"])
            assert seen == [("pair", "02:AA:00:00:00:02"), ("helper",), ("ticker",)]
            with contextlib.redirect_stdout(io.StringIO()) as out:
                entry.main(["--discoverable-helper extra"])
            assert seen == [("pair", "02:AA:00:00:00:02"), ("helper",), ("ticker",)] and json.loads(out.getvalue())["title"] == "No Command Matches"
            w.reset()
            for bad in (["--pair"], ["--pair", "02:AA:00:00:00:02", "x"], ["--pair", "nope"]):
                try: entry.main(bad)
                except SystemExit as e: assert e.code == 2, bad
                else: raise AssertionError(bad)
            assert seen == [("pair", "02:AA:00:00:00:02"), ("helper",), ("ticker",)] and w.calls() == [BAD] * 3
    finally:
        A.pair, A.helper, verbs.scan_ticker = real_pair, real_helper, real_ticker


def t_a_crash_in_any_request_is_reported_and_exits_1():
    import verbs
    entry = load_entry()
    def boom(*a): raise RuntimeError("boom")
    real = A.pair, A.helper, verbs.run
    A.pair, A.helper, verbs.run = boom, boom, boom
    try:
        for args in (["--act", "off"], ["--pair", MAC], ["--discoverable-helper"]):
            with world() as w, Syslog() as log:
                try: entry.main(args)
                except SystemExit as e: assert e.code == 1, args
                else: raise AssertionError(args)
                assert w.calls() == [NOTE + ("bt: RuntimeError: boom",)] and len(log) == 1 and "RuntimeError: boom" in log[0], args
    finally:
        A.pair, A.helper, verbs.run = real


def t_every_device_verb_reaches_bluetoothctl_through_the_entry():
    expected = {"disconnect": [("bluetoothctl", "disconnect", MAC)], "forget": [("bluetoothctl", "remove", MAC)], "trust": [("bluetoothctl", "trust", MAC)],
                "refresh": [("bluetoothctl", "disconnect", MAC), ("bluetoothctl", "connect", MAC)]}
    with world() as w:
        for verb, calls in expected.items():
            w.reset()
            done = plugin("--act", verb, MAC)
            assert done.returncode == 0 and w.calls("bluetoothctl") == calls, verb


def t_glyphs_are_printed_as_characters():
    with world():
        assert chr(0xF0970) in plugin("devices ").stdout


def t_selftest_needs_a_terminal():
    done = plugin("--selftest")
    assert done.returncode != 0 and "bt: --selftest needs a terminal" in done.stderr and "passed" not in done.stdout


def t_malformed_answers_mean_service_unavailable():
    with world() as w:
        for text in ("this is not json", '{"type": "a{oa{sa{sv}}}", "data": [{"/org/bluez/hci0": {"org.bluez.Adapter1": {"Powered": 5}}}]}', "[]", "{}"):
            w.objects.write_text(text)
            rows = [json.loads(line) for line in plugin("devices ").stdout.splitlines()]
            assert [r["title"] for r in rows] == ["Bluetooth service unavailable"], text


def t_a_bug_becomes_an_error_row_not_a_traceback():
    real, real_log, logged = W.build, W.syslog.syslog, []
    def boom(q): raise RuntimeError("boom " + "x" * 3000)
    W.build, W.syslog.syslog = boom, logged.append
    try:
        rows = W.render("devices ")
    finally:
        W.build, W.syslog.syslog = real, real_log
    assert [(r["subtitle"], r["action"], ord(r["glyph"])) for r in rows] == [("Enter goes back", {"fill": "bt "}, 0xF00AF)]
    assert rows[0]["title"] == "bt: RuntimeError: boom " + "x" * 177 and len(rows[0]["title"]) == 200
    assert len(logged) == 1 and len(logged[0]) == 2000 and logged[0].startswith("Traceback")


def t_every_keyword_has_a_help_line():
    head = [line for line in open(C.SELF_PATH, encoding="utf-8").read().splitlines() if line.startswith("# @zunder.")]
    assert head == ["# @zunder.name   Bluetooth", "# @zunder.prefix bt"] + ["# @zunder.help " + h for h in HEADER]
