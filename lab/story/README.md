# Replay the archive example

From this directory on macOS with Python 3.9 or later, run

```sh
python3 -I -B archive_story.py
```

The script installs the CLI from this checkout into a temporary home. It creates a sales importer, adds JSON Lines support and prepares a local note with `contextpins paste --fixture archive-2019.csv`. No messages are sent. It needs no Codex installation, login or network connection.

The terminal shows selected lines from real tests and `contextpins status`. A passing sample leaves the note **OPEN**. The test that reads the archive and checks for 725 cents earns **PASS**. Editing the importer makes that result **STALE**.

Some failures are deliberate. One weak test opens the archive but checks only the sample. It passes even when the real archive fails. The script also changes the pinned bytes, restores them and reruns both goals. It removes its temporary files on exit and returns zero only if every expected result matched.

For the same example with an active target and a scripted Codex turn, see [the bound run](BOUND.md).
