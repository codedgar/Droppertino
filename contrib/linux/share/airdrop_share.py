#!/usr/bin/env python3
"""Droppertino share-sheet backend: discovers Apple devices over AWDL and sends files.
Install to ~/.local/share/airdrop/airdrop_share.py; run with a Python that can import droppertino.

stdout: one JSON object per line
  {"event":"device","id","name","discoverable"}   a receiver appeared
  {"event":"gone","id"}                           it went away
  {"event":"status","id","state", "detail"?}      waiting|sending|done|declined|failed
  {"event":"items","dirs"}                        which of the shared paths are folders (sent first)
stdin: one command per line
  send <id>    ask that receiver, then upload all files
  quit
"""
import json
import os
import sys
import threading
import time

import ifaddr

from droppertino.client import AirDropBrowser, AirDropClient
from droppertino.config import AirDropConfig, AirDropReceiverFlags

out_lock = threading.Lock()


def emit(**obj):
    with out_lock:
        sys.stdout.write(json.dumps(obj) + "\n")
        sys.stdout.flush()


class Share:
    def __init__(self, files, name, model, interface):
        self.files = [os.path.abspath(f) for f in files]
        self.config = AirDropConfig(computer_name=name, computer_model=model, interface=interface)
        self.receivers = {}
        self.lock = threading.Lock()
        # the local receiver advertises on the same interface, so it stays off the list
        self.own = {
            ip.ip[0] if isinstance(ip.ip, tuple) else ip.ip
            for a in ifaddr.get_adapters() if a.name == interface for ip in a.ips
        }

    # discovery ------------------------------------------------------------
    def start(self):
        self.browser = AirDropBrowser(self.config)
        self.browser.start(callback_add=self._added, callback_remove=self._removed)
        threading.Thread(target=self._rescan, daemon=True).start()

    def _rescan(self, every=4):
        # mDNS queries back off quickly, and AWDL drops packets. A Mac that becomes
        # discoverable after the sheet opened (AirDrop set to Everyone, Finder's AirDrop
        # window opened) could then go unnoticed, so browse afresh while nobody is listed.
        while True:
            time.sleep(every)
            with self.lock:
                if self.receivers:
                    continue
            old, self.browser = self.browser, AirDropBrowser(self.config)
            try:
                old.stop()
            except Exception:
                pass
            self.browser.start(callback_add=self._added, callback_remove=self._removed)

    def _added(self, info):
        threading.Thread(target=self._discover, args=(info,), daemon=True).start()

    def _removed(self, info):
        ident = info.name.split(".")[0]
        with self.lock:
            if self.receivers.pop(ident, None) is not None:
                emit(event="gone", id=ident)

    def _discover(self, info):
        try:
            address = info.parsed_addresses()[0]
        except (IndexError, AttributeError):
            return
        ident = info.name.split(".")[0]
        if address.split("%")[0] in self.own:
            return  # ourselves
        try:
            flags = int(info.properties[b"flags"])
        except (KeyError, TypeError, ValueError):
            flags = AirDropReceiverFlags.SUPPORTS_DISCOVER_MAYBE
        client = AirDropClient(self.config, (address, int(info.port)), receiver_flags=flags)
        try:
            name = client.send_discover()
        except Exception:
            name = None
        if not name:
            return  # contacts-only / not discoverable: macOS doesn't show those either
        with self.lock:
            self.receivers[ident] = {"address": address, "port": int(info.port), "flags": flags, "name": name}
        emit(event="device", id=ident, name=name)

    # sending --------------------------------------------------------------
    def send(self, ident):
        with self.lock:
            r = self.receivers.get(ident)
        if not r:
            emit(event="status", id=ident, state="failed", detail="device is gone")
            return
        client = AirDropClient(self.config, (r["address"], r["port"]), receiver_flags=r["flags"])
        try:
            emit(event="status", id=ident, state="waiting")
            if not client.send_ask(self.files):
                emit(event="status", id=ident, state="declined")
                return
            emit(event="status", id=ident, state="sending")
            ok = client.send_upload(self.files)
            emit(event="status", id=ident, state="done" if ok else "failed")
        except Exception as e:
            emit(event="status", id=ident, state="failed", detail=str(e))


def main():
    files = sys.argv[1:]
    if not files or not all(os.path.isfile(f) or os.path.isdir(f) for f in files):
        print("usage: airdrop_share.py FILE|FOLDER...", file=sys.stderr)
        sys.exit(2)
    share = Share(
        files,
        os.environ.get("AIRDROP_NAME", "Linux PC"),
        os.environ.get("AIRDROP_MODEL", "MacBookPro18,3"),
        os.environ.get("AIRDROP_INTERFACE", "awdl0"),
    )
    emit(event="items", dirs=[f for f in share.files if os.path.isdir(f)])
    share.start()
    for line in sys.stdin:
        cmd = line.split()
        if not cmd:
            continue
        if cmd[0] == "send" and len(cmd) == 2:
            threading.Thread(target=share.send, args=(cmd[1],), daemon=True).start()
        elif cmd[0] == "quit":
            break
    os._exit(0)


if __name__ == "__main__":
    main()
