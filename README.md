# Power Pilot Core

Power Pilot Core is the official Home Assistant Core image plus a thin layer. This branch holds only that layer, not the source of Home Assistant. It also builds the page a new device shows while it downloads Core.

Based on Home Assistant (Apache-2.0). Not affiliated with or endorsed by the Open Home Foundation or Nabu Casa, see [NOTICE](NOTICE).

## Update to a new Home Assistant release

The workflow [Upstream](.github/workflows/upstream.yml) looks every day and opens an issue with these steps:

1. When Core needs a newer frontend, publish that first in `power-pilot-frontend`.
2. In [pins.json](pins.json), change `core` and `frontend`, and set `rebuild` to 0.
3. Change the version in [NOTICE](NOTICE).
4. Push to a branch and open a pull request. Every machine is built and tested.
5. Merge, then push a tag with the version number, or start the workflow **Build** by hand. That publishes.

If Home Assistant changed something the layer depends on, the build stops and says what:

| Message | What to do |
|---|---|
| `AnchorError: <file>: expected 1x, found 0x` | The text that an edit in `transform/apply.py` replaces has changed. Update that edit |
| `<component>: <key> names the cloud service` | A new text about the cloud service. Write our own text in `OWN_TEXTS` in `transform/names.py` |
| `<n> strings with the name, expected <m>` | Read the new strings in that file, then change the number in `PYTHON_FILES` |
| `gate: <file>:<line>: names the cloud service` | A new place in the code. Add an edit to `transform/apply.py` |
| `gate: <file>: uses <name>, add it to the shim` | Another integration uses more of the cloud integration. Add it to `overlay/cloud` |

To publish a changed layer on the same Home Assistant version, raise `rebuild`: 2026.12.3 becomes 2026.12.3.1. A published version tag never changes.

## What the layer changes

| Part | Change |
|---|---|
| `overlay/cloud` | Replaces the cloud integration by a stand-in that does nothing. Other integrations import it, so it cannot just be deleted. It is never loaded |
| `overlay/power_pilot` | Cleans up after a move from Home Assistant, and keeps existing account links alive (below) |
| `transform/apply.py` | Edits in the code. Each one names the exact text it replaces |
| `transform/names.py` | The product name in all 64 languages, the integration names and a list of Python files |
| `transform/gate.py` | Checks the result, without knowing the edits |
| Frontend | Our own build, from the release of `power-pilot-frontend` |

Some things keep the name Home Assistant on purpose:

- Names that other devices show, such as Roon, OctoPrint and a TV. Those devices keep getting "Home Assistant", so our texts about them do too.
- The phone app and the hardware (Green, Yellow, Connect ZBT-2, Voice).
- What other software depends on: entity IDs, storage files, the installation type, network discovery and the User-Agent.

## Moving from Home Assistant

The first start on an existing installation does this, and later starts skip it:

- Removes the cloud login, its entities and its system user. The files `.cloud/` and `.storage/cloud` stay, so going back is possible. They contain the login of that account.
- Moves automatic backups from the cloud to the device, with one notice under Repairs.
- Removes the cloud speech engines from voice assistants.
- Turns off the crash reports of the Supervisor.

**Account links.** Some integrations, such as Netatmo and Spotify, may be linked through Home Assistant's account linking server. Those links keep refreshing. New links are not offered, and a link that ended explains what to do. To stop all contact with that server, set `KEEP_EXISTING_ACCOUNT_LINKS` in `overlay/power_pilot/const.py` to `False`.

## Build and test on your computer

You need Docker and Python. Put the two files of the frontend release in `dist/`, then:

```bash
./build.sh raspberrypi5-64   # or generic-x86-64, see pins.json
./test.sh raspberrypi5-64    # about 2 minutes
python3 -m pytest tests/unit
```

`test.sh` lets the official image make an installation with a cloud login, linked accounts, backups and history. Then it starts our image on it, twice, once in recovery mode, and once as a new installation. Nothing in the test can reach the internet or your own network.

## Settings on GitHub

- Make `power-pilot` the default branch. The daily check and publishing by hand only work there.
- Switch on issues. Without them the daily check fails when there is a new release, and GitHub sends an email.
- After the first publish, make the seven packages `<machine>-power-pilot-core` public. Devices download them without a login.
- Switch off the workflows of Home Assistant that are still in the old branches.
- No secrets are needed.
