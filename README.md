# Power Pilot Core

Power Pilot Core is the official Home Assistant Core image plus a thin layer. This branch holds only that layer, not the source of Home Assistant. It also builds the page a new device shows while it downloads Core.

Based on Home Assistant (Apache-2.0). Not affiliated with or endorsed by the Open Home Foundation or Nabu Casa, see [NOTICE](NOTICE).

## Update to a new Home Assistant release

The workflow [Upstream](.github/workflows/upstream.yml) looks every day and opens an issue with these steps:

1. When Core needs a newer frontend, publish that first: `brand/upstream.sh update <version>` in `power-pilot-frontend`. [Its first page](https://github.com/PowerLabs-be/power-pilot-frontend) has all steps.
2. With [fixes of our own](#our-own-fixes): `./fixes.sh update <version>`, then `./fixes.sh save`.
3. In [pins.json](pins.json), change `core` and `frontend`, and set `rebuild` to 0.
4. Change the version in [NOTICE](NOTICE).
5. Push to a branch and open a pull request. Every machine is built and tested.
6. Merge, then open **Actions > Build > Run workflow**. That publishes.
7. **Devices do not get it yet.** In [power-pilot-version](https://github.com/PowerLabs-be/power-pilot-version), open **Actions > Release or update**, part `core`, and type the version. First channel `beta`, a day later `stable`.

It also opens an issue when `power-pilot-frontend` has a newer build (`+pp2`) than the one in `pins.json`.

If Home Assistant changed something the layer depends on, the build stops and says what:

| Message | What to do |
|---|---|
| `AnchorError: <file>: expected 1x, found 0x` | The text that an edit in `transform/apply.py` replaces has changed. The last line says if one of our own fixes did that. Update that edit |
| `<file>: <key> names the cloud service` | A new text about the cloud service. Write our own text in `OWN_TEXTS` in `transform/names.py` |
| `<file>: <key> has a wrong word before the name` | A translation such as "l'Home Assistant" in French. Write our own text in `OWN_TEXTS` in `transform/names.py` |
| `<n> strings with the name, expected <m>` | Read the new strings in that file, then change the number in `PYTHON_FILES` |
| `gate: <file>:<line>: names the cloud service` | A new place in the code. Add an edit to `transform/apply.py` |
| `gate: <file>: uses <name>, add it to the shim` | Another integration uses more of the cloud integration. Add it to `overlay/cloud` |

To publish a changed layer on the same Home Assistant version, raise `rebuild`: 2026.12.4 becomes 2026.12.4.1. A published version never changes. When you forget it, the pull request fails.

Our releases on GitHub have the tag `pp-<version>`, and Build makes it. Never push a tag that is only a number: those are of Home Assistant, and a clone that knows its repository has them all.

## Our own fixes

| You want to change | Do this |
|---|---|
| The interface | A normal commit in `power-pilot-frontend` |
| How Home Assistant or one of its integrations works | A fix in `fixes/`, below |
| A whole new integration of our own | A folder in `overlay/`, [see below](#an-integration-of-our-own) |

A fix is one change to the code of Home Assistant, kept as one file in `fixes/`. The build applies the fixes before everything else. No files there is the normal state.

**Make a fix**

```bash
./fixes.sh open     # puts the code of Home Assistant in work/
# change the code in work/ and commit it there. The commit message says why
./fixes.sh save     # writes fixes/0001-....patch
```

**Take over a fix that Home Assistant made but did not release yet**

On the page of the pull request, click the id in "merged commit ... into dev" and copy the address. Not one from the tab Commits, that can be a part of the fix.

```bash
./fixes.sh backport https://github.com/home-assistant/core/commit/...
./fixes.sh save
```

**Release it:** raise `rebuild` in `pins.json` and open a pull request. Then steps 6 and 7 above.

**At an update of Home Assistant:** the daily issue says how each fix fits on the new version, like `./fixes.sh check <version>` does:

| | What to do |
|---|---|
| `fits` | Nothing: the files it changes are exactly what they were when you saved it |
| `moved` | Normal, Home Assistant changed those files too: `./fixes.sh update <version>`, then `./fixes.sh save` |
| `in upstream` | Home Assistant has it now. The same two commands drop ours |
| `conflict` | The same two, but git first asks you to solve something in `work/` |

The build only takes fixes that `fits`. Otherwise a fix could land in the wrong place, because Home Assistant repeats a lot of code.

**Remove it:** delete the file in `fixes/`. Is the fix useful for everybody? Then [offer it to Home Assistant](https://contributors.home-assistant.io/core/). Once they release it, you no longer have to maintain it.

Good to know:

- The build runs the tests in a fix, and all tests of the integration that it changes, or the closest ones for other code. When there are none, add one to the fix. Do not skip a failing one: a commit can fit and still need newer code, and only the tests notice that.
- A changed library version is installed in the image, but only as a ready-made package from the sources that Home Assistant uses. A version that they never used, or only since today, can be missing there. Then the build says so.
- A changed text shows in English in all languages, because the old translation may be wrong. Home Assistant does the same. To add Dutch, use `OWN_TEXTS` in `transform/names.py`, and remove it again together with the fix.
- When the build says that a generated file is not up to date, let the tools of Home Assistant write it. Then commit it in `work/` with your change, and save:

  ```bash
  docker run --rm --volume "$PWD/work:/usr/src/homeassistant" \
    --entrypoint python3 power-pilot-core:<machine>-fixes-test -m script.hassfest
  ```

- A fix cannot change the parts of the image outside the Python code, such as `rootfs/`, or the cloud integration. The build says so.

### An integration of our own

Put it in `overlay/<name>`, in the same form as an integration in Home Assistant, with two differences: write the texts in `translations/en.json` (and `nl.json`, `fr.json`, `de.json`) instead of `strings.json`, and no `[%key:...%]` in them. The folder has the same name as `domain` in its manifest. With `config_flow` in its manifest it appears in "Add integration". Its libraries are installed in the image. To show our icon for it, add the name to `BRANDED_DOMAINS` in `overlay/power_pilot/const.py`. Put its tests in `tests/image`.

## What the layer changes

| Part | Change |
|---|---|
| `fixes/` | Our own fixes to the code, if any. `transform/fixes.py` applies them |
| `overlay/cloud` | Replaces the cloud integration by a stand-in that does nothing. Other integrations import it, so it cannot just be deleted. It is never loaded |
| `overlay/power_pilot` | Cleans up after a move from Home Assistant, and keeps existing account links alive (below) |
| `transform/apply.py` | Edits in the code. Each one names the exact text it replaces |
| `transform/names.py` | The product name in all 64 languages, the integration names and a list of Python files |
| `transform/gate.py` | Checks the result, without knowing the edits |
| Frontend | Our own build, from the release of `power-pilot-frontend` |

Some things keep the name Home Assistant on purpose:

- Names that other devices show, such as Roon, OctoPrint and a TV. Those devices keep getting "Home Assistant", so our texts about them do too.
- The phone app and the hardware (Green, Yellow, Connect ZBT-2, Voice).
- A voice assistant that is called "Home Assistant" in an existing installation. That is a setting of the user, and automations can choose it by its name. New installations get "Power Pilot".
- What other software depends on: entity IDs, storage files, the installation type, network discovery and the User-Agent.

## Moving from Home Assistant

The first start on an existing installation does this, and later starts skip it:

- Removes the cloud login, its entities and its system user. The files `.cloud/` and `.storage/cloud` stay, so going back is possible. They contain the login of that account.
- Moves automatic backups from the cloud to the device, with one notice under Repairs.
- Removes the cloud speech engines from voice assistants, with one notice under Repairs. Those assistants get our name, such as "Power Pilot 1", and every satellite keeps its own. An automation that chooses one by its old name needs the new one.
- Turns off the crash reports of the Supervisor.

**Backups.** A backup of Home Assistant can be restored, in the first start wizard or later. The Supervisor then wants the Core version of the backup. An older version that we never published is no problem: it keeps the newer one, and only the log says that the restore failed. A newer version than ours is refused with an explanation, because an older Core can't read that data.

**Account links.** Some integrations, such as Netatmo, may be linked through Home Assistant's account linking server (run by Nabu Casa). Refreshing needs no account or subscription, so those links keep working after the move. New links are not offered, because they would use the app registration of another company. A link that ended explains what to do. Some end sooner than others: Spotify ends every link six months after the sign-in, and Samsung stopped the SmartThings links in December 2026. Those clients need their own credentials. To stop all contact with that server, set `KEEP_EXISTING_ACCOUNT_LINKS` in `overlay/power_pilot/const.py` to `False`.

## Build and test on your computer

You need Docker, Python 3.14 with pytest and the [GitHub CLI](https://cli.github.com).

```bash
# The frontend, only the version in pins.json
rm -rf dist
gh release download "$(python3 pins.py frontend)" --repo PowerLabs-be/power-pilot-frontend --dir dist

./build.sh raspberrypi5-64   # or generic-x86-64, see pins.json
./test.sh raspberrypi5-64    # about 2 minutes
python3.14 -m pytest tests/unit
tests/fixes/tool_test.sh                   # tests fixes.sh
tests/fixes/throwaway.sh raspberrypi5-64   # tries a fix that is thrown away
```

`test.sh` lets the official image make an installation with a cloud login, linked accounts, backups and history. Then it starts our image on it, twice, once in recovery mode, and once as a new installation. Nothing in the test can reach the internet or your own network.

## Settings on GitHub

- Make `power-pilot` the default branch. The daily check and publishing by hand only work there.
- Switch on issues. Without them the daily check fails when there is a new release, and GitHub sends an email.
- The seven packages `<machine>-power-pilot-core` are public. Keep it that way: devices download them without a login.
- Switch off the workflows of Home Assistant that are still in the old branches.
- No secrets are needed.
