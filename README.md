# Bluetooth

Bluetooth commands: on/off, scan, devices, discoverable

Part of the [zunder](https://github.com/atirelli3/zunder) launcher plugin set used by [archx](https://github.com/atirelli3/archx) — see it listed in [zunder-plugins](https://github.com/atirelli3/zunder-plugins). Vendored into archx by commit + sha256 pin in `tools/vendor/zunder-plugins.txt`.

## Commands

- `bt` — Bluetooth commands: on/off, scan, devices, discoverable
- `bt on/off` — turn Bluetooth on (reconnects the last device) or off, whichever applies
- `bt devices [filter]` — paired devices: Enter connects or disconnects, Ctrl+K copies, trusts, refreshes, forgets
- `bt scan [filter]` — scan 10 s, then pair or connect a nearby device
- `bt discoverable` — let other devices find and pair with this one

## Demo

![Bluetooth demo](demo.gif)

## Requirements

Needs the [zunder](https://github.com/atirelli3/zunder) launcher itself. See the plugin's own source for any further runtime dependency.
