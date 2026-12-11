# bt selftest helpers: fake busctl, bluetoothctl, notify-send, rfkill, zunder and pinentry first in PATH, a throwaway HOME, the sanitized fixture.
import contextlib, json, os, stat, syslog, tempfile
from pathlib import Path

FIXTURE = Path(__file__).with_name("fixture.json")
LOG = '''printf "%s" "${0##*/}" >>"$FAKE_LOG"; for a in "$@"; do printf "\\t%s" "$a" >>"$FAKE_LOG"; done; echo >>"$FAKE_LOG"'''
SCRIPTS = {
    "busctl": LOG + '''
if [ -n "$FAKE_BUS_FAIL" ]; then echo "${FAKE_BUS_ERR-Failed to call method: org.bluez is not running}" >&2; exit 1; fi
cat "$FAKE_OBJECTS"''',
    "bluetoothctl": LOG + '''
if [ -n "${FAKE_CTL_BYTES+x}" ]; then printf "$FAKE_CTL_BYTES"; exit 0; fi
if [ -n "${FAKE_CTL_OUT+x}" ]; then printf "%s\\n" "$FAKE_CTL_OUT"; exit "${FAKE_CTL_RC:-0}"; fi
if [ "$1" = "$FAKE_CTL_FAIL_ON" ]; then echo "Failed to $1: org.bluez.Error.Failed"; exit 1; fi
case "$1" in
  connect) echo "Attempting to connect to $2"; echo "Connection successful";;
  disconnect) echo "Attempting to disconnect from $2"; echo "Disconnection successful";;
  remove) echo "Device has been removed";;
  trust) echo "Changing $2 trust succeeded";;
  power) echo "Changing power $2 succeeded";;
  discoverable) echo "Changing discoverable $2 succeeded";;
  --timeout) echo "Discovery started";;
esac''',
    "notify-send": LOG + '\nexit "${FAKE_NOTIFY_RC:-0}"',
    "rfkill": LOG,
    "zunder": LOG,
    "pinentry-gnome3": '''echo "---" >>"$FAKE_PIN_LOG"
echo "OK Pleased to meet you"
if [ -n "$FAKE_PIN_EXTRA" ]; then echo "OK extra"; echo "OK extra"; fi
while read line; do
  echo "$line" >>"$FAKE_PIN_LOG"
  case "$line" in
    CONFIRM) if [ -n "$FAKE_PIN_ERR" ]; then echo "ERR $FAKE_PIN_ERR"; elif [ "$FAKE_PIN_OK" = 1 ]; then echo OK; else echo "ERR 83886179 cancelled"; fi;;
    GETPIN) if [ -n "$FAKE_PIN_ERR" ]; then echo "ERR $FAKE_PIN_ERR"; elif [ -n "$FAKE_PIN" ]; then echo "D $FAKE_PIN"; echo OK; else echo "ERR 83886179 cancelled"; fi;;
    *) echo OK;;
  esac
done''',
}
ENV_KEYS = ("PATH", "HOME", "FAKE_LOG", "FAKE_OBJECTS", "FAKE_BUS_FAIL", "FAKE_BUS_ERR", "FAKE_CTL_OUT", "FAKE_CTL_RC", "FAKE_CTL_FAIL_ON", "FAKE_CTL_BYTES", "FAKE_NOTIFY_RC", "FAKE_PIN", "FAKE_PIN_OK", "FAKE_PIN_ERR", "FAKE_PIN_EXTRA", "FAKE_PIN_LOG")


def shared_bin():
    if not hasattr(shared_bin, "path"):
        shared_bin.dir = tempfile.TemporaryDirectory(prefix="bt-st-bin-")
        shared_bin.path = Path(shared_bin.dir.name).resolve()
        for name, body in SCRIPTS.items():
            path = shared_bin.path / name
            path.write_text("#!/bin/sh\n" + body + "\n")
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return shared_bin.path


class World:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.bin = shared_bin()
        (self.root / "home").mkdir()
        self.log = self.root / "calls.log"
        self.log.write_text("")
        self.pinlog = self.root / "pin.log"
        self.pinlog.write_text("")
        self.objects = self.root / "objects.json"
        self.fixture()

    def fixture(self, edit=None):
        data = json.loads(FIXTURE.read_text())
        if edit: edit(data["data"][0])
        self.objects.write_text(json.dumps(data))

    def calls(self, name=None):
        rows = [tuple(line.split("\t")) for line in self.log.read_text().splitlines()]
        return [r for r in rows if name is None or r[0] == name]

    def reset(self):
        self.log.write_text("")

    def pin_stdin(self):
        return self.pinlog.read_text()

    @property
    def zunder(self):
        return f"{self.bin}/zunder"


@contextlib.contextmanager
def world(**env):
    with tempfile.TemporaryDirectory(prefix="bt-st-") as d:
        w = World(d)
        old = {k: os.environ.get(k) for k in ENV_KEYS}
        os.environ.update(PATH=f"{w.bin}:{os.environ['PATH']}", HOME=str(w.root / "home"), FAKE_LOG=str(w.log), FAKE_OBJECTS=str(w.objects),
                          FAKE_PIN_LOG=str(w.pinlog))
        for k in ("FAKE_BUS_FAIL", "FAKE_BUS_ERR", "FAKE_CTL_OUT", "FAKE_CTL_RC", "FAKE_CTL_FAIL_ON", "FAKE_CTL_BYTES", "FAKE_NOTIFY_RC", "FAKE_PIN", "FAKE_PIN_OK", "FAKE_PIN_ERR", "FAKE_PIN_EXTRA"): os.environ.pop(k, None)
        os.environ.update(env)
        try:
            yield w
        finally:
            for k, v in old.items():
                if v is None: os.environ.pop(k, None)
                else: os.environ[k] = v


@contextlib.contextmanager
def env(**kw):
    old = {k: os.environ.get(k) for k in kw}
    os.environ.update(kw)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v


class Syslog:
    def __enter__(self):
        self.lines, self.real = [], syslog.syslog
        syslog.syslog = self.lines.append
        return self.lines
    def __exit__(self, *exc): syslog.syslog = self.real


def titles(rows): return [r["title"] for r in rows]
def glyphs(rows): return [ord(r["glyph"]) for r in rows]


def edit_devices(fn):
    def edit(objs):
        for path, ifs in objs.items():
            if "org.bluez.Device1" in ifs: fn(path, ifs)
    return edit
