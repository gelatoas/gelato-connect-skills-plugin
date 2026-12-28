Copyright (c) 2026 Gelato ASA. All rights reserved. The software and materials in this repository are licensed only to GelatoConnect customers, for use with GelatoConnect, under the GelatoConnect Master Services Agreement, including the GelatoConnect API and Skills Terms of Use. No other licence is granted. You may not copy, modify, distribute or use them for any other purpose.

# Gelato Connect setup plugin

A small public setup plugin for Claude Code and Codex. It only sets up the
Gelato Connect skills. The skills themselves stay behind Gelato sign-in and are
not in this repository.

## Install

Claude Code:

```bash
claude plugin marketplace add gelatoas/gelato-connect-skills-plugin
claude plugin install gelato-connect-setup@gelato-connect-skills
```

Codex:

```bash
codex plugin marketplace add gelatoas/gelato-connect-skills-plugin
codex plugin add gelato-connect-setup@gelato-connect-skills
```

In Codex, trust the session-start hook once via `/hooks`.

On native Windows (PowerShell, no WSL) the same commands work. Python 3.9 or
newer (`py -3`) is needed; setup uses `install_win.py`, a Python installer, instead
of bash. The session-start update check needs Git Bash for Claude Code (its
default shell on Windows) and runs through `py -3`.

The setup runs in Claude Code (the terminal app, or the Code tab of the Claude
desktop app) and in Codex. Claude desktop's Chat and Cowork modes do not load
plugins installed with the `claude` command.

Then ask your assistant: "Set up the Gelato Connect skills."

## Install without Git or Python

`installer/build.py` builds two one-file installers from this repository:
`gelato-install.sh` (macOS, Linux) and `gelato-install.ps1` (Windows). Each carries the setup
plugin (ZIP, checksum checked), downloads Gelato's own pinned Python (python-build-standalone
3.12, checksum checked) into `~/.gelato-connect-skills/runtime`, then `bootstrap.py`:

- registers the plugin from a local marketplace folder (no Git) with the app it is given:
  `claude` (Claude Code), `codex` (Codex) or `files` (any other agent: the skills stay on disk,
  registered nowhere, and the output names each skills folder and the command to run its tools);
- points the plugins' session-start hooks at that Python with no shell (no Git Bash on Windows);
- finds Claude Code also where the desktop app keeps it (the running session, the Claude app
  folders), and lists what it checked if it cannot;
- runs the sign-in and the skills download as before.

```bash
python installer/build.py --out dist    # prints each file's SHA-256 for the install prompt
```

Env for tests: `GELATO_SETUP_SKIP_SIGNIN=1` (no sign-in), `GELATO_SETUP_ZIP=<zip>` (use this plugin
ZIP instead of the embedded one), `GELATO_CONNECT_HOME` (install folder).

## What is public here

- The OAuth client id and realm URL
- The Gelato Connect API host (`api.gelatoconnect.gelato.com`)
- The installer
- The two package names

## Trust boundary

After sign-in the setup asks the Gelato Connect API for the account's two skills
packages (`GET /skills`), downloads each through its 5-minute link and checks it
against the checksum the API returned, then installs them through a short-lived
server on 127.0.0.1. The checksum comes from the same server, so it catches
corruption, not a compromised server.

## Update check

Once a day, in the background, the plugin asks the Gelato Connect API which skills
versions are published (versions only, no sign-in, no personal data) so it can
tell you when an update is available. Set `GELATO_CONNECT_NO_UPDATE_CHECK=1` to
turn this off.

## Automatic updates

When a newer skills version is published, the daily background check installs it
without a browser. For that, setup keeps a renewable sign-in in an owner-only
file, `session.json`, in the install folder (`~/.gelato-connect-skills`). It is
renewed in the background while the assistant is used; if it expires, the next
update simply waits until you run setup again. The access token is never stored.
At the next session start the assistant tells you what was updated.

- `GELATO_CONNECT_NO_AUTO_UPDATE=1`: keep only the "update available" notice;
  setup stores no sign-in and removes an existing `session.json`.
- `GELATO_CONNECT_NO_UPDATE_CHECK=1`: turns the check and the automatic update off.
- Deleting `session.json` signs the updater out.

## Origin

`plugins/gelato-connect-setup/skills/setup/scripts/install.sh` is a
byte-identical copy of the installer in the Gelato Connect skills ZIP download
and must only change together with it.
`install_win.py` next to it is the same installer for Windows, written in Python;
it takes the same arguments and has to change together with `install.sh`.

## Tests

```bash
python3 -m unittest discover -s tests -v
```
