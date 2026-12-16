# Droppertino

![Status](https://img.shields.io/badge/status-personal%20project-blue)
![Python](https://img.shields.io/badge/python-3.11%2B-brightgreen)
![License](https://img.shields.io/badge/license-GPLv3-blue)

Send and receive files, folders, photos, and links between Linux and nearby Macs and iPhones over AirDrop.

Droppertino is a fork of [OpenDrop](https://github.com/seemoo-lab/opendrop). It runs as a command-line tool, with optional desktop integration for Linux.

> **Personal project.** Droppertino covers one personal setup. Forks and pull requests are welcome. Maintenance and support aren't promised.

## Features

- **Receive.** The Linux PC appears in the AirDrop sheet on Macs and iPhones. Files, folders, photos, videos, and links arrive in a folder you choose.
- **Send.** Find nearby Apple devices and send them files, folders, or a link. Several items go as one transfer.
- **Accept or decline.** An optional hook asks before each transfer and shows a notification when files arrive.
- **Share sheet.** Right-click files in Dolphin and choose *Share with AirDrop* (see [contrib/linux](contrib/linux)).

## Screenshots

<p>
  <img src="docs/images/share-photo.png" alt="The share sheet with a photo ready to send and a MacBook Pro listed" width="49%">
  <img src="docs/images/share-sent.png" alt="The share sheet showing Sent under the MacBook Pro after sending a folder" width="49%">
</p>
<p>
  <img src="docs/images/notification-ask.png" alt="A notification asking to accept or decline a photo from an iPhone" width="49%">
  <img src="docs/images/notification-received.png" alt="A notification for a received photo with Open and Show in Folder buttons" width="49%">
</p>

## Requirements

| Requirement | Details |
|---|---|
| Linux | With [OWL](https://github.com/seemoo-lab/owl), an open implementation of Apple Wireless Direct Link (AWDL) |
| Wi-Fi card | Supports monitor mode and frame injection. Cards without active monitor mode (such as rtw89) need the hidden access point in [contrib/linux](contrib/linux). |
| Python | Python 3.11 or later with [libarchive](https://www.libarchive.org) |
| Apple devices | AirDrop set to **Everyone**. Contacts Only isn't supported. |

Known to work: Arch Linux with a Realtek RTL8851BE (rtw89), sending to and receiving from macOS 27 and iPhone.

## Install

```sh
git clone https://github.com/codedgar/droppertino.git
cd droppertino
python3 -m venv .venv
.venv/bin/pip install .
```

## Commands

Start OWL first, so the `awdl0` interface is up.

| Command | What it does |
|---|---|
| `droppertino receive -i awdl0 -n "Linux PC"` | Appear in AirDrop and receive files |
| `droppertino find -i awdl0` | List nearby Apple devices |
| `droppertino send -i awdl0 -r 0 -f photo.jpg` | Send a file to device 0 from the list |
| `droppertino send -i awdl0 -r 0 -f Photos -f notes.txt` | Send a folder and a file as one transfer |
| `droppertino send -i awdl0 -r 0 -f https://example.com --url` | Send a link |

Options:

| Flag | Description |
|---|---|
| `-i`, `--interface` | AWDL interface (default `awdl0`) |
| `-n`, `--name` | Name shown in the AirDrop sheet |
| `-m`, `--model` | Model id to advertise (default `MacBookPro18,3`) |
| `-r`, `--receiver` | Device to send to: index, id, or name from `find` |
| `-f`, `--file` | File, folder, or link to send. Repeat for several items. |
| `-u`, `--url` | Send `-f` as a link |
| `-d`, `--debug` | Write debug output to `~/.droppertino/debug` |

## Receiving settings

Set these environment variables before `droppertino receive`.

| Variable | What it does |
|---|---|
| `AIRDROP_DIR` | Folder for received files (default: the current folder) |
| `AIRDROP_ASK_HOOK` | Program to run before each transfer. It reads the request as JSON on stdin. Exit code 0 accepts. Without a hook, every transfer is accepted. |
| `AIRDROP_DONE_HOOK` | Program to run after files are saved or a link arrives. It reads the details as JSON on stdin. |
| `DROPPERTINO_FLAGS` | Capability flags to advertise (default `0x3f9`) |
| `OPENSSL_CONF` | Path to [openssl-airdrop.cnf](contrib/linux/user/openssl-airdrop.cnf). It matches the key exchange Apple devices offer first, which shortens the connection setup. |

## Linux desktop setup

[contrib/linux](contrib/linux) has an always-on setup for systemd. It covers the Wi-Fi link, the receiver service, and Accept/Decline notifications. It also adds the Dolphin share sheet and an `airdrop on|off` command. [contrib/owl](contrib/owl) has a patch that lets OWL run on cards without active monitor mode.

## Credits and license

Droppertino is a fork of [OpenDrop](https://github.com/seemoo-lab/opendrop) by Milan Stute, Alexander Heinrich, and the [Secure Mobile Networking Lab](https://www.seemoo.tu-darmstadt.de) at TU Darmstadt. It includes the sender changes from [OpenDrop PR #136](https://github.com/seemoo-lab/opendrop/pull/136). OpenDrop comes from the paper [*A Billion Open Interfaces for Eve and Mallory*](https://usenix.org/conference/usenixsecurity19/presentation/stute) (USENIX Security 2019). For research use, cite it with [CITATION.cff](CITATION.cff).

Changes from OpenDrop are listed in [CHANGES.md](CHANGES.md). The original OpenDrop README is in [docs/OPENDROP_README.md](docs/OPENDROP_README.md).

Licensed under the [GNU General Public License v3.0](LICENSE).

Droppertino isn't affiliated with or endorsed by Apple Inc. AirDrop is a trademark of Apple Inc.
