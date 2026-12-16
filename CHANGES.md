# Changes

## 0.1.0

Based on OpenDrop 0.13.0 with [OpenDrop PR #136](https://github.com/seemoo-lab/opendrop/pull/136).

### Receiving

- Appears in the AirDrop sheet on current Macs and iPhones. The default model id is `MacBookPro18,3` and the default capability flags are `0x3f9`.
- Handles each connection on its own thread, with its own TLS handshake, so one slow device can't hold up the others.
- Accepts uploads in DVZip and cpio (plain or gzip), sent chunked or with a Content-Length.
- Answers as soon as the archive is complete, because some senders hold back the end of the upload until they get a reply.
- Receives several uploads at once.
- Extracts into a private staging folder with libarchive's secure flags. A damaged upload gets an error, and nothing is left behind.
- Saves files under Finder-style names ("photo 2.jpg") when a file with that name exists.
- Removes macOS `._` metadata files.
- Runs an optional hook before each transfer (`AIRDROP_ASK_HOOK`) and after it (`AIRDROP_DONE_HOOK`).

### Sending

- Sends files and folders. Folders go with everything inside them, and symbolic links stay behind.
- Sends several items as one transfer. Repeat `-f` on the command line.
- Gives items with the same name Finder-style names ("photo 2.jpg").
- Waits up to 3 minutes for the other person to accept.
- Allows long uploads time to finish, based on their size.

### Project

- Renamed to Droppertino. The command is `droppertino` and the settings folder is `~/.droppertino`.
- `DROPPERTINO_FLAGS` overrides the advertised capability flags.
- [contrib/linux](contrib/linux) has an always-on Linux setup with notifications and a share sheet.
- [contrib/owl](contrib/owl) has a patch that lets OWL run on cards without active monitor mode.
- 26 new tests cover uploads, transfer hooks, folders, and multi-item transfers.
