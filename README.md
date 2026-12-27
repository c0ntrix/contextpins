<h1 align="center"><img src="docs/banner.svg" alt="ContextPins" width="100%"></h1>

<p align="center"><strong>Give Codex a fact while it works.</strong></p>
<p align="center"><a href="#install">Install</a> · <a href="#add-a-note">Add a note</a> · <a href="docs/example.md">Try it</a> · <a href="docs/how-it-works.md">How it works</a></p>

**ContextPins is a local plugin for Codex CLI.** While a command runs, type `contextpins` in a second terminal and leave a note. Codex can get it with the next tool result, without interrupting the turn.

**Too late?** If Codex finishes while you type, nothing is sent. If you already submitted the note and no tool returns in time, it expires. Neither starts a follow-up.

In our [two-log example](docs/example.md), Codex saw an export finish at **14:02 UTC** and a backup start at **09:14 local**. We added one fact while it worked.

> The backup server’s clock was five hours behind UTC.

Codex worked out that the backup started **12 minutes later** in its original reply.

## Install

**Beta for local Codex CLI on macOS and Linux.** You need Python 3.9+ with SQLite and Git. The [seven local hooks](docs/how-it-works.md#why-these-hooks) add time even when you don’t send notes. Offered notes can stay in chat history.

Ask Codex in your usual chat.

```text
Install ContextPins using https://raw.githubusercontent.com/c0ntrix/contextpins/main/INSTALL.md
```

Reopen the chat and review the ContextPins commands in `/hooks`. Start your next task normally in a project folder such as `~/my-project`. A chat started in `$HOME` itself can’t use the default inbox.

[Manual setup](INSTALL.md#manual-setup) · [Tested versions](docs/how-it-works.md#tested-versions) · [Update or remove](INSTALL.md#update-or-remove)

## Add a note

1. Open a second terminal in the exact project folder where Codex started the task.
2. Run `contextpins`. Check the folder and chat. If you see a list, enter a number or paste the chat ID.
3. Type or paste a fact. **Ctrl+D** sends it. **Ctrl+C** cancels.

**Multiple chats?** In Codex, open `/status` and use the arrow keys to reach **Session**. Copy the full ID or just the `Session:` row. Paste it on the first line above your note to verify the selected chat. A mismatch sends nothing.

Work and personal profiles [share an inbox](docs/how-it-works.md#what-stays-on-disk) by default. You can also [open a specific chat](docs/how-it-works.md#choose-a-turn) with `contextpins --chat SESSION_ID`.

If the command isn’t on your PATH, use `"$HOME/.local/bin/contextpins"`. On a Mac, try `contextpins --window` or the experimental [project toolbar action](INSTALL.md#mac-project-action).

```sh
contextpins --list
contextpins --withdraw NOTE_ID
```

Check one note with `contextpins --list NOTE_ID`. **Waiting** shows when it expires. Only waiting notes can be withdrawn. **Offered** means the hook picked it up. It can’t confirm that Codex used it. For another fact in the same task, copy the `--to` command on your receipt.

## When to use it

[Steer](https://learn.chatgpt.com/docs/prompting#steering-and-queuing) can add a fact while Codex works. Use ContextPins when the fact is only useful **for this turn** and you want to avoid sending a late prompt.

| What you need | What to use |
| --- | --- |
| Share a fact if there’s still time | **ContextPins** |
| Correct a requirement or change direction now | **Steer** |
| Start a separate follow-up after this turn | **Queue** |
| Halt work immediately | **Stop** and check any running commands |

The next [supported tool result](docs/how-it-works.md#why-these-hooks) can carry the note. Hosted web searches and a reply that’s already streaming can’t. Notes wait up to one hour and expire when the [turn closes](docs/how-it-works.md#choose-a-turn). Withdraw obsolete facts before steering. Steer can keep the same turn open.

Only add facts you’d share in the chat. [Codex receives them as developer context](docs/how-it-works.md#what-codex-sees) and can retain them in later turns.

[Checking a late requirement](docs/requirements.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE) · [Third-party code](vendor/README.md)
