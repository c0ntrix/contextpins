# Install ContextPins

Install the plugin and its small note command in the user's usual local Codex CLI profile. Keep the current chat, account, permissions and project. The integration uses seven synchronous hooks in that profile. Their input can include prompts and tool output. [What stays on disk](https://github.com/c0ntrix/contextpins/blob/main/docs/how-it-works.md#what-stays-on-disk)

**For agents** · Follow the checks below. Never approve hooks on the user's behalf. Leave disabled plugins disabled. Don't start a second conversation, change shell profiles, run as root or install the separate test recorder. Finish with the command the user can actually run and any review step still pending.

## Manual setup

You need Git, Python 3.9+ with SQLite, and a [current local Codex CLI](https://github.com/c0ntrix/contextpins/blob/main/docs/how-it-works.md#tested-versions) on macOS or Linux. Use an actual `python3` executable on the PATH that Codex hooks see. A shell alias alone won’t work. Work in a project folder below your home directory or in another checkout. The default inbox lives under your home directory, so don't use `$HOME` itself as the project.

### 1. Check your environment

```sh
git --version
codex --version
python3 -ISB -c 'import sqlite3, sys; sys.exit(0 if sys.version_info >= (3, 9) and sys.platform in ("darwin","linux") else "Use Python 3.9+ on macOS or Linux")'
codex plugin marketplace list --json
codex plugin list --json
```

If a check fails, resolve it before installing. Codex CLI 0.170 and older lack [fields the plugin needs](https://github.com/c0ntrix/contextpins/blob/main/docs/how-it-works.md#tested-versions). If `contextpins` already points to another source, stop and show the conflict. If it’s disabled, adding it again would enable it. If the matching plugin and command already work, skip to verification.

### 2. Add the plugin and command

For a fresh install, run the following in a POSIX shell. Skip the first line if the marketplace already points to `https://github.com/c0ntrix/contextpins.git`. If a command fails, stop there.

```sh
codex plugin marketplace add c0ntrix/contextpins --json &&
installedPath=$(codex plugin add contextpins@contextpins --json |
  python3 -ISB -c 'import json, sys; print(json.load(sys.stdin)["installedPath"])') &&
python3 -ISB "$installedPath/install.py"
```

The installer builds one executable at `~/.local/bin/contextpins` using the plugin files already on disk. It downloads no Python packages. An identical executable is reused. Other files are left untouched.

Use a bin directory you own. If it’s a symlink, allows group or public writes, or already holds the full test recorder, [choose a separate location](#update-or-remove).

### 3. Verify and review

If you chose a separate location, use the full path the installer printed **everywhere** below, including in the Mac action. Leave the other `contextpins` command alone.

```sh
codex plugin list --marketplace contextpins --json
"$HOME/.local/bin/contextpins" --version
"$HOME/.local/bin/contextpins" --list
```

Check that the plugin is installed and enabled. The command should match the installed plugin version. **No active turns** is normal before your first task. Use `contextpins` if `$HOME/.local/bin` is already on PATH and points to this installation. Otherwise use the full path above.

Reopen the same chat and use `/hooks`, or **Settings → Hooks** where available. Review only the [seven expected commands](https://github.com/c0ntrix/contextpins/blob/main/contextpins/hooks/hooks.json). Each runs `python3 -ISB "$PLUGIN_ROOT/inbox.py" hook` followed by the event name. A plugin listing alone does not confirm delivery. Hooks run only after approval. If you trust the commands, approve them yourself. Installing agents should report approval as pending until then.

Start a task as usual. While Codex is running a command, open a second terminal in the exact task folder and run `contextpins`. [Try the two-log example](https://github.com/c0ntrix/contextpins/blob/main/docs/example.md#which-log-came-first).

## If the command doesn’t work

- **No active turns** · Check the seven hooks, the folder and the profile. A task in `$HOME` itself cannot register with the default inbox. Start it in a project folder. A task appears when Codex starts a model request. The turn may already be over. [Tested versions](https://github.com/c0ntrix/contextpins/blob/main/docs/how-it-works.md#tested-versions)
- **Private directory required** · Keep the inbox outside every checkout in a directory you own with mode 700. Don’t change permissions on a shared folder.
- **`env` rejects `-S`** · Use `python3 -ISB "$HOME/.local/bin/contextpins" --list`. Drop `--list` to add a note.
- **Windows** · Native Windows isn’t supported. [WSL 2](https://learn.chatgpt.com/docs/windows/wsl) is untested. If you try it, use the Linux CLI, Python and both terminals as the same user in one distribution. Keep the inbox on the [Linux filesystem](https://learn.microsoft.com/en-us/windows/wsl/file-permissions), outside `/mnt/c`.

## Mac project action

The Mac window is optional. If your desktop app runs the local hooks, try the [project toolbar](https://learn.chatgpt.com/docs/environments/local-environment#actions). Create an action named **Add context** with the following fixed command. Only change a project’s settings when the owner asks for the shortcut.

```sh
"$HOME/.local/bin/contextpins" --window
```

Check the project and chat, type a fact and choose **Add note**. The project action doesn’t identify the frontmost chat. For an extra check, paste [its link or Session ID](https://github.com/c0ntrix/contextpins/blob/main/docs/how-it-works.md#choose-a-turn) on the line above your note. A mismatch sends nothing. The window keeps the draft out of the integrated terminal’s output. The toolbar workflow is experimental. [What we tested](https://github.com/c0ntrix/contextpins/blob/main/docs/how-it-works.md#tested-versions)

## Update or remove

Wait for active work to finish. Check that the enabled plugin comes from the expected GitHub marketplace. If you used a separate location, add that **directory** after `--update` in the last line, for example `--update "$HOME/.contextpins.ABC123"`. Use your actual directory name.

To update both the plugin and the note command, run

```sh
codex plugin marketplace upgrade contextpins &&
installedPath=$(codex plugin add contextpins@contextpins --json |
  python3 -ISB -c 'import json, sys; print(json.load(sys.stdin)["installedPath"])') &&
python3 -ISB "$installedPath/install.py" --update
```

Repeat [step 3](#3-verify-and-review). A marketplace registered from a local folder follows that folder instead. Refresh the folder first and start at `installedPath=`.

**What changes?** The plugin and the terminal command are separate installs. Only `--update` can move an older command. It checks the complete file against known releases without running it. It keeps the old command under `.contextpins-previous-…` in the same directory and prints the path. If an update stops halfway through, check the backup before retrying. An interrupted install can also leave a second hard link to the command. If the installer refuses to reuse it, keep both files and use the separate location below.

**Already exists?** A modified command, an unrecognized build or the [full recorder](https://github.com/c0ntrix/contextpins/blob/main/docs/usage.md) needs a separate location. If other users can write to your bin directory, leave its permissions alone. To install alongside the existing command, use the same shell and the path from the previous step.

```sh
stage=$(mktemp -d "$HOME/.contextpins.XXXXXX") &&
python3 -ISB "$installedPath/install.py" "$stage" &&
"$stage/contextpins" --version &&
"$stage/contextpins" --list
```

Keep the full path printed by the installer. You’ll need its directory for future updates.

To uninstall, remove the plugin before the marketplace.

```sh
codex plugin remove contextpins@contextpins
codex plugin marketplace remove contextpins
```

Close all running clients and note commands. Remove the executable you installed if you no longer need it. Private state is separate. To clear it, remove only `inbox.sqlite3` and its SQLite sidecars (`inbox.sqlite3-journal`, `inbox.sqlite3-wal`, `inbox.sqlite3-shm` if present) in `$CONTEXTPINS_HOME` or the default `~/.local/state/contextpins/`. Keep `notes.sqlite3` and its sidecars if you use the test recorder. Deleting local state cannot recall an offered note.
