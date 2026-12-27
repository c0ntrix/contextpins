<h1 align="center"><img src="docs/banner.svg" alt="ContextPins" width="100%"></h1>

<p align="center"><strong>Give Codex a fact while it works.</strong></p>
<p align="center"><a href="#install">Install</a> · <a href="#add-a-note">Add a note</a> · <a href="docs/example.md">Examples</a> · <a href="docs/how-it-works.md">Guide</a></p>

**ContextPins adds a note to the current Codex CLI task.** While a command runs, type `contextpins` in a second terminal. The next tool result can carry your note to Codex without interrupting the turn.

For example, while Codex runs your tests, you find yesterday’s results.

> The previous run of the same suite on runner x1 took 403 seconds.

In our [example with synthetic logs](docs/example.md#one-fact-three-timings), Codex compared both runs in its original reply.

**A late note never starts a follow-up.** If the task ends while you type, nothing is sent. A submitted note expires if no tool returns in time.

## Install

**Beta for local Codex CLI on macOS and Linux.** You need Python 3.9+ with SQLite and Git. The [seven local hooks](docs/how-it-works.md#why-these-hooks) add time even when you don’t send notes. Offered notes can stay in chat history.

Ask Codex in your usual chat.

```text
Install ContextPins using https://raw.githubusercontent.com/c0ntrix/contextpins/main/INSTALL.md
```

Reopen the chat. In `/hooks`, review the seven ContextPins commands and approve them if you trust them. Then start a task as usual in a project folder such as `~/my-project`. The default inbox can’t serve a chat started in `$HOME` itself.

[Manual setup](INSTALL.md#manual-setup) · [Tested versions](docs/how-it-works.md#tested-versions) · [Update or remove](INSTALL.md#update-or-remove)

## Add a note

1. Open a second terminal in the exact project folder where Codex started the task.
2. Run `contextpins`. Check the folder and chat. If you see a list, enter a number or paste the chat ID.
3. Type or paste a fact. **Ctrl+D** sends it. **Ctrl+C** cancels.

**Multiple chats?** Open `/status` in Codex and use the arrow keys to reach **Session**. In `contextpins` or `contextpins --window`, paste the full ID on a line above your note. If it doesn’t match the selected chat, nothing is sent.

Work and personal profiles [share an inbox](docs/how-it-works.md#what-stays-on-disk) by default. If you [choose the recipient](docs/how-it-works.md#choose-a-turn) with `--chat SESSION_ID` or `--to TASK_ID`, every line you type becomes part of the note.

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
