# Check a late requirement

Use this guide if you need Codex to change the task and show its work. For a fact that can wait, [add a note with the plugin](../README.md#add-a-note). The skill and test recorder below are optional. Both work independently of the plugin.

> “Oh, and the old CSV still has to work.”

Codex is already testing JSON Lines. You send that note and step away. When you get back, **which test checked the old file? Has the importer changed since?**

The [ContextPins project skill](../skills/contextpins/SKILL.md) gives Codex a short review checklist. It asks Codex to say what each test actually checked and flag results that may be out of date. A useful answer when the archive is missing might read

> **JSON Lines** passed `test_rows`.
>
> **Old CSV** is still open. `test_sample` passed on one row. I couldn't find `archive-2019.csv`.

## Already working? Steer without installing anything

While the task is active, choose **Steer**. Give a concrete example and the result you expect. This can be enough on its own.

```text
Finish the current safe step. Keep JSON Lines working and import 7,25 from
archive-2019.csv as 725 cents. After the last edit, test both and name
each test and result, or tell me what's still open.
```

Check the send mode before submitting. If the task ends while you type, sending can start another turn. For a change of course, say which requirement to replace. For a separate job, use **Queue**. Shortcuts vary in Persistent mode.

**Never rely on a note to stop a command.** Use Stop immediately for an urgent interruption. Check the process and any side effects separately.

If the answer is unclear when you return, ask `What happened to my archive request?` in the same thread. In three synthetic cases, model readers given a short question and readers given the full skill each recovered [11 of 12 facts](../lab/review/RESULTS.md). Both groups had the same reading brief.

## Install the project skill

Use the skill if you often have to reconstruct which checks still apply. It asks for a read-only review on return and separate checks during implementation.

[Download the ZIP](https://github.com/c0ntrix/contextpins/archive/refs/heads/main.zip) and unzip it. On macOS with Python 3.9+, open Terminal. Type `cd` followed by a space, drag in the folder containing `run` and press Enter. Replace the path below with an existing project you trust.

```sh
./run install-skill "/path/to/your/project"
```

This copies [two text files](../skills/contextpins) into `.agents/skills/contextpins/` in that project. No helper, server or hook is required. You can also copy the `skills/contextpins` folder there manually if you have no existing installation. Include the [license](../LICENSE) when redistributing the skill.

### Back at your desk?

Keep the same conversation open. You can install the skill now, even if you sent the note earlier. Paste the entire question, including the space after the name.

```text
$contextpins What happened to my archive request?
```

This starts a new turn and uses normal quota. The skill requests a read-only review of the visible history, files and checks. It cannot recover missing messages. In [12 local terminal trials](../lab/independent/RETURN_PTY.md) after installation at task end, typing or pasting the full question loaded the instructions without a restart. The picker shortcut could miss the space. The trials used scripted responses and measured loading only.

### Starting a new task?

1. Include the skill in the first prompt. Try `$contextpins Add JSON Lines support to the importer.`
2. During the task, steer with `Keep archive-2019.csv working too. 7,25 should import as 725 cents.`
3. Look for a separate result or an open question for each requirement.

First mentioning the skill during Steer sent its name without automatically loading the instructions in [12 of 12 CLI trials](../lab/independent/SKILL_PTY.md). If a task is already running, send the actual requirement.

## Try the beta

<details>
<summary>Run an interactive demo without model quota</summary>

From the unzipped folder with a [tested Codex CLI](compatibility.md) on PATH, run

```sh
./run demo
```

Press **Enter** within 20 seconds to send the note during a test. Type **r** and press Enter to break the added behavior. Review the test and type **y** to run it. The original recording becomes **STALE**. The local recheck shows **FAIL**.

The demo shows the optional helper. It uses a real local Codex runtime with a **scripted model**, temporary files and a loopback server. No login or model quota. For a passing sample that misses a bug, try `./run demo --auto --mode weak`.

With Python alone, [replay the 725-cent example](../lab/story/README.md) using real tests on synthetic data.

```sh
python3 -IB lab/story/archive_story.py
```

</details>

<details>
<summary>Save and recheck a Python test on macOS</summary>

The optional command runs trusted Python `unittest` code with your permissions. Your model may see your note, file names and a command. [Local notes are unencrypted](usage.md#storage-and-cleanup).

**Existing session.** Start in the unzipped folder. Use your actual project path and input file.

```sh
CP="$PWD/run"
cd "/path/to/your/project" && "$CP" paste --fixture archive-2019.csv
```

Type the requirement and keep the note ID shown above the message. Review the four lines and paste them once into the intended active Steer. When you return, run `"$CP" status ID` in the same project, replacing ID with that short ID. [Manual paste](../lab/independent/PASTE_PTY.md) cannot confirm delivery or prevent duplicate submissions.

**One exact turn.** Install a single executable from the unzipped folder and follow the [two-terminal guide](usage.md#one-project-two-terminals).

```sh
./run install "$HOME/.local/bin"
```

If that folder is outside PATH, use `"$HOME/.local/bin/contextpins"` wherever the guide says `contextpins`. For a new session, `contextpins codex --label imports` opens the Codex terminal UI. In a second terminal in the same directory, use `contextpins note --fixture archive-2019.csv`. Check the job before typing. Enter sends immediately. Live sessions use your normal account and permissions.

| In `contextpins status` | What it means |
| --- | --- |
| Accepted | The server confirmed the selected turn. The model may never see the message. |
| OPEN | No result, or a passing test missed a pinned input. |
| PASS | One test passed and the listed files still match. Inspect the assertion. A test can open a file and ignore it. |
| STALE | The old result no longer applies. If only the implementation changed, review and rerun with `contextpins recheck ID`. |

A recheck saves a **separate local result**. It sends nothing to Codex. See [the full guide](usage.md#reading-a-result).

</details>

## Remove the skill or recorder

- Delete the installed `SKILL.md` and `agents/openai.yaml` in `.agents/skills/contextpins/`, then their empty folders.
- For the helper, run `contextpins forget ID --yes` for each note you want removed, or `"$CP" forget ID --yes` if you used the checkout. For a bound note this also clears duplicate protection. Removing a local note cannot recall a message.
- Close dedicated sessions. Keep the executable if you still use it to add notes. [Storage and cleanup](usage.md#storage-and-cleanup) covers remaining directories and custom paths.

[Comparison and raw results](experiments.md) · [Compatibility](compatibility.md) · [Test suite](../tests) · [MIT](../LICENSE) © 2026 c0ntrix · [Third-party code](../vendor/README.md)
