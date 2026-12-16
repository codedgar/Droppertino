# Linux desktop setup

An always-on AirDrop setup for Linux with systemd. Adapt each file to your system before installing it. Change the interface name, account name, and paths.

Known to work on Arch Linux with KDE Plasma and a Realtek RTL8851BE (rtw89).

## What it provides

- **`airdrop-link.service` (root).** Brings up the Wi-Fi link. It starts a hidden access point and a monitor interface on the card, then OWL, which creates `awdl0`.
- **`airdrop-receiver.service` (your account).** Runs `droppertino receive` on `awdl0`, with Accept/Decline notifications.
- **`airdrop on|off|toggle|status`.** Starts and stops both services.
- **Share sheet.** Right-click files or folders in Dolphin and choose *Share with AirDrop*. A window lists nearby Macs and iPhones and sends to the one you pick.

The Wi-Fi card is dedicated to AirDrop. NetworkManager leaves it alone, so use Ethernet or a second adapter for your network connection.

## The hidden access point

Apple devices expect every frame they send to be acknowledged. OWL normally gets this from *active* monitor mode. Some drivers, such as rtw89, don't support active monitor mode, and without acknowledgements macOS treats every frame as lost.

A hidden access point on the same card fixes this. The card acknowledges frames sent to its own address in hardware. OWL runs on a separate monitor interface with the same address. Nobody can join the access point (hidden name, WPA2, `max_num_sta=0`).

Cards with active monitor mode don't need the access point. Run OWL on the card directly.

## Files

| File | Install to | What it does |
|---|---|---|
| `root/hostapd.conf` | `/etc/airdrop/hostapd.conf` | The hidden access point. Set `interface` and a random `wpa_passphrase`. |
| `root/airdrop-link` | `/usr/local/lib/airdrop/airdrop-link` (executable) | Starts and stops the access point, the monitor interface `mon0`, and OWL. Set `IF`. |
| `root/airdrop-link.service` | `/etc/systemd/system/` | Runs `airdrop-link`. |
| `root/nm-airdrop-unmanaged.conf` | `/etc/NetworkManager/conf.d/` | Keeps NetworkManager off the card, `mon0`, and `awdl0`. |
| `root/50-airdrop.rules` | `/etc/polkit-1/rules.d/` | Lets your account start and stop `airdrop-link.service` without a password. Replace `YOUR_USER`. |
| `user/airdrop.conf` | `~/.config/airdrop/airdrop.conf` | Name, model, flags, receive folder, and prompt timeout |
| `user/openssl-airdrop.cnf` | `~/.config/airdrop/openssl-airdrop.cnf` | Key exchange order that matches Apple devices |
| `user/airdrop-receiver.service` | `~/.config/systemd/user/` | Runs `airdrop-receiver` |
| `bin/airdrop-receiver` | `~/.local/bin/` | Starts `droppertino receive` with the settings and hooks |
| `bin/airdrop-ask` | `~/.local/bin/` | Accept/Decline prompt (`notify-send` with actions) |
| `bin/airdrop-done` | `~/.local/bin/` | "Received" notification with Open and Show in Folder. Links open in the browser. |
| `bin/airdrop` | `~/.local/bin/` | `airdrop on|off|toggle|status|restore|log` |
| `bin/airdrop-share` | `~/.local/bin/` | Opens the share sheet for the given files and folders |
| `share/airdrop_share.py` | `~/.local/share/airdrop/` | Share sheet backend: finds devices and sends (JSON lines on stdin and stdout) |
| `quickshell/AirDropShare/` | `~/.config/quickshell/AirDropShare/` | Share sheet window ([Quickshell](https://quickshell.org), QML) |
| `kio/airdrop.desktop` | `~/.local/share/kio/servicemenus/` (executable) | Dolphin right-click entry |
| `icons/airdrop.svg` | `~/.local/share/icons/hicolor/scalable/apps/` | Menu icon |

## Paths

- **OWL.** `airdrop-link` runs OWL from `/usr/local/lib/airdrop/owl`. Build it from [seemoo-lab/owl](https://github.com/seemoo-lab/owl). [contrib/owl](../owl) has a patch for cards without active monitor mode.
- **Droppertino.** If `droppertino` isn't on your `PATH`, set `DROPPERTINO_BIN` in `airdrop.conf`.
- **Share sheet Python.** Set `DROPPERTINO_PYTHON` to a Python that can import `droppertino`, such as its virtual environment's `bin/python`.

To restore the last on or off state at login, add `airdrop restore` to your session's autostart.
