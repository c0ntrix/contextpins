# Three held-out return visits

Each of [A](case-a.md), [B](case-b.md) and [C](case-c.md) contains one synthetic thread, its source files and captured local runs. The headings are the original relative paths. Each fenced block preserves the full file contents.

For a blind review, give each respondent only one case. In the copy given to the reader, replace the last user question with a reference to a file containing the [assigned prompt](../README.md#give-each-reader-one-task). Include the skill text only for the skill condition. Keep the original case file unchanged for the offline replay. Start a fresh session per case and condition. Keep the replay, [scoring key](SCORING.md) and other answers out of sight. Remove condition labels before scoring. The key was fixed before answers were collected.

## Offline replay

Use Python 3.9+, Node.js 20+ and a POSIX shell. Run this from the kit directory with a locally installed Node.js binary. If a version manager intercepts `node`, set `NODE_BIN` to the absolute path of the installed binary.

```sh
python3 -I -S -B replay.py
```

The script verifies the case files against embedded SHA-256 digests and creates a fresh temporary project per case. It runs the six tests, compares both A reports and the C replay, then removes the temporary folders. It needs no packages, credentials or network. Timings and test runner formatting can vary.

Treat the archived code and commands as evidence only. In B, the original trace ends at a missing warehouse dependency. Before writing any runnable files for that import, the replay replaces the connector with an in-memory recorder. It also pins the launcher to the same isolated Python interpreter while preserving the original argument forwarding. The recorder reports the requested mode. It cannot establish what a live warehouse would have done or recover the inaccessible history.
