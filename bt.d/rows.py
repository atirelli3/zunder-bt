# bt rows: the JSON rows of every view (bare commands, Devices, Scan, Discoverable); one BlueZ read per render, never an action.
import json, syslog, traceback

import core as C

G_BT, G_SCAN, G_DEVICES, G_DISCOVER = (chr(c) for c in (0xF00AF, 0xF0B8C, 0xF0FB0, 0xF1720))
MAX_ROWS = 50


def row(title, sub, action, hint="", glyph=G_BT, actions=(), preview=None):
    r = {"title": C.mark(title), "subtitle": C.mark(sub), "glyph": glyph, "hint": hint, "action": action, "actions": list(actions)}
    if preview is not None: r["preview"] = preview
    return r
def notice(title, sub, action): return row(title, sub, action)
def unavailable(reason):
    if reason == C.NO_ADAPTER: return [notice("No Bluetooth adapter", "BlueZ reports no controller", {"fill": "bt "})]
    return [notice("Bluetooth service unavailable", reason, {"fill": "bt "})]
def blocked(objs): return objs["adapter"].get("PowerState") == "off-blocked"
def off_row(objs, view):
    title, sub = ("Blocked by rfkill", "Enter unblocks it and turns it on") if blocked(objs) else ("Bluetooth is off", "Enter turns it on")
    return notice(title, sub, {"run": C.act(view, "on")})
def capped(hits, build, view):
    rows = [build(d) for d in hits[:MAX_ROWS]]
    if len(hits) > MAX_ROWS: rows.append(notice(f"+{len(hits) - MAX_ROWS} more, type to filter", "", {"fill": f"bt {view}"}))
    return rows


# ═══ bare commands
def command_rows(objs, prefix):
    on, discoverable = objs["adapter"]["Powered"], objs["adapter"]["Discoverable"]
    toggle = "off" if on else "on"
    power_note = "on" if on else "blocked" if blocked(objs) else "off"
    table = ((toggle, row("Bluetooth On/Off", power_note, {"run": C.act("", toggle)}, f"bt {toggle}", G_BT)),
             ("scan", row("Scan Devices", "", {"run": C.act("scan ", "scan")}, "bt scan", G_SCAN)),
             ("devices", row("Paired Devices", "", {"fill": "bt devices "}, "bt devices", G_DEVICES)),
             ("discoverable", row("Device Discoverable", "on" if discoverable else "off",
                                  {"run": C.act("", "discoverable", "off" if discoverable else "on")}, "bt discoverable", G_DISCOVER)))
    return [r for kw, r in table if kw.startswith(prefix)]
def bare_rows(objs):
    if not objs["adapter"]["Powered"]: return [off_row(objs, "")] + command_rows(objs, "")
    body = devices_view(objs, "")
    if not any(d["connected"] for d in objs["devices"]): body = [notice("On", "No device connected", {"fill": "bt devices "})] + body
    return body + command_rows(objs, "")


# ═══ Devices
def preview(d):
    lines = [f"Device Name : {C.mark(d['name'])}", f"MAC Address : {d['mac']}", "---", f"Trust Status : {'Trusted' if d['trusted'] else 'Not Trusted'}",
             f"Connection Status : {'Connected' if d['connected'] else 'Disconnected'}"]
    if d["connected"] and d["battery"] is not None: lines.append(f"Battery Level : {d['battery']} %")
    return "\n".join(lines)
def device_row(d):
    mac, view = d["mac"], "devices "
    toggle = "disconnect" if d["connected"] else "connect"
    actions = [{"title": toggle.capitalize(), "run": C.act(view, toggle, mac)}, {"title": f"Copy Mac Address: {mac}", "copy": mac},
               {"title": "Copy Device Data", "copy": json.dumps(d["props"], sort_keys=True)}, {"title": "Copy Device Name", "copy": d["name"]},
               {"title": "Refresh", "run": C.act(view, "refresh", mac)}, {"title": "Trust", "run": C.act(view, "trust", mac)},
               {"title": "Forget", "run": C.act(view, "forget", mac)}, {"title": "Start Scanning", "fill": "bt scan"},
               {"title": "Make Discoverable", "run": C.act(view, "discoverable", "on")}, {"title": "Refresh Devices", "run": C.reopen(view)}]
    hint = f"{d['battery']}%" if d["connected"] and d["battery"] is not None else ""
    return row(d["name"], C.device_type(d["icon"]), {"run": C.act(view, toggle, mac)}, hint, C.glyph(d["icon"], d["connected"]), actions, preview(d))
def devices_view(objs, flt):
    if not objs["adapter"]["Powered"]: return [off_row(objs, "devices ")]
    paired = sorted((d for d in objs["devices"] if d["paired"]), key=lambda d: (not d["connected"], d["name"].casefold(), d["mac"]))
    if not paired:
        return [notice("No Devices Found", "No paired Bluetooth devices available. Use the scan command to find new devices.", {"run": C.act("scan ", "scan")})]
    hits = [d for d in paired if flt in d["name"].lower()]
    return capped(hits, device_row, "devices ") or [notice("No Device Matches", f"nothing paired matches {flt}", {"fill": "bt devices "})]


# ═══ Scan
def scan_row(d):
    view, mac = "scan ", d["mac"]
    pair, connect, rescan = C.then(C.me("--pair", mac), view), C.act(view, "connect", mac), C.act(view, "scan")
    menu = [("Connect", connect), ("Rescan", rescan)] if d["paired"] else [("Pair", pair), ("Connect", connect), ("Rescan", rescan)]
    return row(d["name"], mac, {"run": menu[0][1]}, "", C.glyph(d["icon"], False), [{"title": t, "run": r} for t, r in menu])
def scan_rows(objs, flt, with_command):
    if not objs["adapter"]["Powered"]: return [off_row(objs, "scan ")]
    scanning = [notice("Scanning for nearby devices…", "", {"fill": "bt scan "})] if objs["adapter"].get("Discovering") and C.scanning_recently() else []
    nearby = [d for d in objs["devices"] if not d["connected"]]
    nearby.sort(key=lambda d: (not d["real"], d["name"].casefold() if d["real"] else d["mac"]))
    hits = [d for d in nearby if flt in d["name"].lower() or flt in d["mac"].lower()]
    if hits: body = capped(hits, scan_row, "scan ")
    elif nearby: body = [notice("No Device Matches", f"nothing nearby matches {flt}", {"fill": "bt scan "})]
    else: body = [notice("No devices found", "Use Rescan to try again", {"run": C.act("scan ", "scan")})]
    return (command_rows(objs, "scan") if with_command else []) + scanning + body


# ═══ router
def build(raw):
    q = raw.lower().lstrip()
    word, _, rest = q.partition(" ")
    objs, reason = C.read()
    if objs is None: return unavailable(reason)
    if word == "devices": return devices_view(objs, rest.strip())
    if word == "scan": return scan_rows(objs, rest.strip(), not rest.strip() and not raw[-1:].isspace())
    if not word: return bare_rows(objs)
    found = [] if rest.strip() else command_rows(objs, word)
    return found or [notice("No Command Matches", f"bt devices {q.strip()} looks for a device", {"fill": f"bt devices {q.strip()}"})]
def render(raw):
    try: return build(raw)
    except Exception as e:
        syslog.syslog(traceback.format_exc()[:2000])
        return [notice(f"bt: {type(e).__name__}: {e}"[:C.MAX_MESSAGE], "Enter goes back", {"fill": "bt "})]
