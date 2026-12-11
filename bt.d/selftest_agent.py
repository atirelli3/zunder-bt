# bt selftest: the pairing agent's decisions, the pinentry helpers (fake pinentry speaking Assuan) and the callback bodies the Gio layer calls.
import agent as A
import core as C
from selftest_util import Syslog, env, world

DEV, OTHER = "/org/bluez/hci0/dev_02_AA_00_00_00_02", "/org/bluez/hci0/dev_02_AA_00_00_00_03"
WHO = "Dev [02:AA:00:00:00:02]"
NOTE = ("notify-send", "-a", "Bluetooth", "--")
NAMES = {DEV: "Dev", OTHER: "Other"}


def agent(path=DEV, **kw): return A.Agent("bluez-owner", NAMES.__getitem__, path, **kw)
def desc_sent(w): return [l for l in w.pin_stdin().splitlines() if l.startswith("SETDESC")]
def toast(*parts): return NOTE + parts


class Err(Exception):
    message = "GDBus.Error:org.bluez.Error.AuthenticationFailed: Authentication Failed"


def raising(e=None):
    def finish(): raise e or Err()
    return finish


def t_pin_text_is_one_safe_short_line():
    assert A.pin_text("a%b\x07c\n") == "a%25bc"
    assert A.pin_text("") == ""
    assert A.pin_text("<b>&x") == "b x"
    assert A.pin_text("x" * 100) == "x" * 64
    assert A.pin_text("%" * 70) == "%25" * 64


def t_confirm_and_ask_speak_assuan():
    with world(FAKE_PIN_OK="1") as w:
        assert A.confirm("Pair with Dev?") is True
        assert w.pin_stdin() == "---\nSETTITLE Bluetooth\nSETDESC Pair with Dev?\nSETPROMPT PIN:\nCONFIRM\n"
    with world() as w:
        assert A.confirm("Pair with Dev?") is False
        assert w.calls() == []
    with world(FAKE_PIN="1234") as w:
        assert A.ask("PIN for Dev") == "1234"
        assert w.pin_stdin().splitlines()[-2:] == ["SETPROMPT PIN:", "GETPIN"]
    with world(FAKE_PIN="12%2534") as w:
        assert A.ask("PIN for Dev") == "12%34"
    with world() as w:
        assert A.ask("PIN for Dev") == "" and w.calls() == []


def t_the_answer_is_the_last_status_line_not_a_position():
    with world(FAKE_PIN_OK="1", FAKE_PIN_EXTRA="1"):
        assert A.confirm("x") is True
    with world(FAKE_PIN_EXTRA="1") as w:
        assert A.confirm("x") is False and w.calls() == []


def t_pinentry_errors_are_reported_not_swallowed():
    with world(FAKE_PIN_ERR="100 boom") as w, Syslog() as log:
        assert A.confirm("x") is False and A.ask("x") == ""
        assert w.calls() == [toast("pinentry failed: ERR 100 boom")] * 2 and log == ["bt: pinentry failed: ERR 100 boom"] * 2
    for exc, reason in ((FileNotFoundError("no pinentry"), "FileNotFoundError"), (A.subprocess.TimeoutExpired("pinentry-gnome3", 55), "TimeoutExpired")):
        with world() as w, Syslog() as log:
            real = A.subprocess.run
            def boom(cmd, **k):
                if cmd[0] == "pinentry-gnome3": raise exc
                return real(cmd, **k)
            A.subprocess.run = boom
            try:
                assert A.confirm("x") is False and A.ask("x") == ""
            finally:
                A.subprocess.run = real
            assert w.calls() == [toast(f"pinentry failed: {reason}")] * 2 and len(log) == 2
    with world() as w, Syslog() as log:
        real = A.subprocess.run
        class Silent: stdout = ""
        A.subprocess.run = lambda cmd, **k: Silent() if cmd[0] == "pinentry-gnome3" else real(cmd, **k)
        try:
            assert A.confirm("x") is False
        finally:
            A.subprocess.run = real
        assert w.calls() == [toast("pinentry failed: no answer")] and log == ["bt: pinentry failed: no answer"]


def t_pinentry_gives_up_after_55_seconds():
    seen = []
    real = A.subprocess.run
    def spy(cmd, **kw):
        seen.append((cmd, kw["timeout"]))
        return real(cmd, **kw)
    with world():
        A.subprocess.run = spy
        try:
            A.ask("PIN for Dev")
        finally:
            A.subprocess.run = real
    assert seen == [(["pinentry-gnome3"], 55)]


def t_sender_must_be_bluez():
    with world(FAKE_PIN_OK="1") as w:
        assert agent().reply("someone-else", "RequestConfirmation", (DEV, 1234)) is None
        assert w.pin_stdin() == ""


def t_prompts_show_the_name_and_the_address():
    with world(FAKE_PIN_OK="1") as w:
        assert agent().reply("bluez-owner", "RequestConfirmation", (DEV, 1234)) == ("ok",)
        assert desc_sent(w) == [f"SETDESC Pair with {WHO}?%0ACheck that 001234 is shown on the device."]
        w.pinlog.write_text("")
        assert agent().reply("bluez-owner", "RequestAuthorization", (DEV,)) == ("ok",)
        assert desc_sent(w) == [f"SETDESC Pair with {WHO}?"]
    with world() as w:
        assert agent().reply("bluez-owner", "RequestConfirmation", (DEV, 1234)) is None
        assert agent().reply("bluez-owner", "RequestAuthorization", (DEV,)) is None


def t_prompt_names_are_sanitized_and_capped():
    with world(FAKE_PIN_OK="1") as w:
        hostile = A.Agent("bluez-owner", lambda p: "<b>x</b>%" + "y" * 100, DEV)
        assert hostile.reply("bluez-owner", "RequestAuthorization", (DEV,)) == ("ok",)
        assert desc_sent(w) == ["SETDESC Pair with b x /b %25" + "y" * 56 + " [02:AA:00:00:00:02]?"]


def t_a_path_that_is_not_a_device_is_refused_unasked():
    with world(FAKE_PIN_OK="1") as w:
        assert A.mac_of(DEV) == "02:AA:00:00:00:02" and A.mac_of("/org/bluez/hci0") is None and A.mac_of("/x/dev_zz") is None
        free = A.Agent("bluez-owner", lambda p: "Dev", None)
        assert free.reply("bluez-owner", "RequestAuthorization", ("/org/bluez/hci0/notadevice",)) is None
        assert w.pin_stdin() == ""


def t_pin_and_passkey_entry():
    with world(FAKE_PIN="1234") as w:
        assert agent().reply("bluez-owner", "RequestPinCode", (DEV,)) == ("s", "1234")
        assert desc_sent(w) == [f"SETDESC PIN for {WHO}"]
        assert agent().reply("bluez-owner", "RequestPasskey", (DEV,)) == ("u", 1234)
    with world(FAKE_PIN="abc1"):
        assert agent().reply("bluez-owner", "RequestPinCode", (DEV,)) == ("s", "abc1")
        assert agent().reply("bluez-owner", "RequestPasskey", (DEV,)) is None
    with world(FAKE_PIN="999999"):
        assert agent().reply("bluez-owner", "RequestPasskey", (DEV,)) == ("u", 999999)
    with world(FAKE_PIN="1000000"):
        assert agent().reply("bluez-owner", "RequestPasskey", (DEV,)) is None
    with world(FAKE_PIN="²"):
        assert agent().reply("bluez-owner", "RequestPasskey", (DEV,)) is None
    with world():
        assert agent().reply("bluez-owner", "RequestPinCode", (DEV,)) is None
        assert agent().reply("bluez-owner", "RequestPasskey", (DEV,)) is None


def t_displays_notify_and_accept():
    with world() as w:
        assert agent().reply("bluez-owner", "DisplayPinCode", (DEV, "0042")) == ("ok",)
        assert agent().reply("bluez-owner", "DisplayPasskey", (DEV, 42, 0)) == ("ok",)
        assert agent().reply("bluez-owner", "DisplayPasskey", (DEV, 43, 3)) == ("ok",)
        assert w.calls() == [toast("Type 0042 on Dev, then Enter"), toast("Type 000042 on Dev, then Enter")]
        assert agent().reply("bluez-owner", "Release", ()) == ("ok",)
        assert agent().reply("bluez-owner", "Cancel", ()) == ("ok",)


def t_service_authorization_only_for_the_device_being_paired():
    with world(FAKE_PIN_OK="1"):
        fixed = agent()
        assert fixed.reply("bluez-owner", "AuthorizeService", (DEV, "uuid")) == ("ok",)
        assert fixed.reply("bluez-owner", "AuthorizeService", (OTHER, "uuid")) is None
        assert fixed.reply("bluez-owner", "RequestConfirmation", (OTHER, 1)) is None
        incoming = agent(None)
        assert incoming.reply("bluez-owner", "AuthorizeService", (DEV, "uuid")) is None
        assert incoming.reply("bluez-owner", "RequestConfirmation", (DEV, 1)) == ("ok",)
        assert incoming.reply("bluez-owner", "AuthorizeService", (DEV, "uuid")) == ("ok",)
        assert incoming.reply("bluez-owner", "AuthorizeService", (OTHER, "uuid")) is None
        assert incoming.reply("bluez-owner", "RequestAuthorization", (OTHER,)) is None
    with world():
        declined = agent(None)
        assert declined.reply("bluez-owner", "RequestConfirmation", (DEV, 1)) is None
        assert declined.reply("bluez-owner", "AuthorizeService", (DEV, "uuid")) is None


def t_the_incoming_agent_stops_asking_after_three_prompts():
    with world() as w:
        spammed = agent(None, max_prompts=3)
        for _ in range(5): assert spammed.reply("bluez-owner", "RequestAuthorization", (DEV,)) is None
        assert w.pin_stdin().count("CONFIRM") == 3
        unlimited = agent(None)
        for _ in range(5): unlimited.reply("bluez-owner", "RequestAuthorization", (DEV,))
        assert w.pin_stdin().count("CONFIRM") == 8


def t_pairing_steps_report_every_outcome():
    calls = []
    with world() as w:
        assert A.paired_step(lambda: None, "Dev", lambda: calls.append("trust"), lambda: calls.append("connect")) is True
        assert calls == ["trust", "connect"] and w.calls() == [toast("Device Paired Successfully", "Successfully paired with Dev")]
        w.reset(); calls.clear()
        assert A.paired_step(raising(), "Dev", lambda: calls.append("trust"), lambda: calls.append("connect")) is False
        assert calls == [] and w.calls() == [toast("Pairing Failed", "Pairing was rejected or failed. Try again.")]
        w.reset()
        assert A.paired_step(lambda: None, "Dev", raising(RuntimeError("no")), lambda: calls.append("connect")) is True
        assert calls == ["connect"] and w.calls()[-1] == toast("Trust Failed", "RuntimeError: no")
        w.reset()
        A.connected_step(lambda: None, "02:AA:00:00:00:02", "Dev")
        assert w.calls() == [toast("Connected", "Connected to Dev")] and C.load_last() == ("02:AA:00:00:00:02", "Dev")
        w.reset()
        A.connected_step(raising(Err()), "02:AA:00:00:00:03", "Other")
        assert w.calls() == [toast("Connection Failed", "Pairing was rejected or failed. Try again.")] and C.load_last()[0] == "02:AA:00:00:00:02"


def t_helper_ends_on_any_pairing_or_when_discoverable_ends():
    with world() as w:
        assert A.helper_event("org.bluez.Adapter1", {"Discoverable": False}, lambda: "x") is True
        assert A.helper_event("org.bluez.Adapter1", {"Discoverable": True}, lambda: "x") is False
        assert A.helper_event("org.bluez.Adapter1", {"Powered": False}, lambda: "x") is False
        assert A.helper_event("org.bluez.Device1", {"Connected": True}, lambda: "x") is False
        assert A.helper_event("org.bluez.Device1", {"Paired": False}, lambda: "x") is False
        assert w.calls() == []
        assert A.helper_event("org.bluez.Device1", {"Paired": True}, lambda: "Dev") is True
        assert A.helper_event("org.bluez.Adapter1", {"Paired": True}, lambda: "Dev") is False
        assert w.calls() == [toast("Paired with Dev")]


def t_a_failing_callback_is_reported_and_stops_the_loop():
    class Loop:
        quits = 0
        def quit(self): self.quits += 1
    loop = Loop()
    with world() as w, Syslog() as log:
        A.guarded(loop, lambda a, b: None)(1, 2)
        assert loop.quits == 0 and w.calls() == []
        def bug(a, b): raise RuntimeError(f"bug {a} {b}")
        A.guarded(loop, bug)(1, 2)
        assert loop.quits == 1 and w.calls() == [toast("bt: RuntimeError: bug 1 2")] and len(log) == 1 and "RuntimeError: bug 1 2" in log[0]
