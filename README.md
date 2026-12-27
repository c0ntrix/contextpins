<h1 align="center"><img src="docs/banner.svg" alt="ContextPins" width="100%"></h1>

<p align="center"><strong>Give Codex a fact while it works.</strong></p>
<p align="center"><a href="#install">Install</a> · <a href="#add-a-note">Add a note</a> · <a href="docs/example.md">Try it</a> · <a href="docs/how-it-works.md">How it works</a></p>

Remembered a detail after you hit Enter? **ContextPins is a local Codex CLI plugin.** While a command runs, type `contextpins` in a second terminal and leave a note. It can reach Codex with that command’s result, without interrupting the work or starting another turn.

Say Codex is comparing two logs. The export finished at **14:02 UTC**. The backup started at **09:14 local**. While the command runs, you add one fact.

> The backup server’s clock was five hours behind UTC.

In our [live example](docs/example.md), Codex worked out that the backup started **12 minutes later** in its original reply.

If Codex finishes first, the note expires. Use **Steer** for a change Codex needs now, or **Queue** for a follow-up.

## Install

**Beta for local Codex CLI on macOS and Linux.** You need Python 3.9+, Git and permission to run [local hooks](docs/how-it-works.md#why-these-hooks).

Ask Codex in your usual chat.

```text
Install ContextPins using https://raw.githubusercontent.com/c0ntrix/contextpins/main/INSTALL.md
```

Reopen the same chat and review the ContextPins commands in `/hooks`. Start your next task normally. No special prompt is needed.

[Manual setup](INSTALL.md#manual-setup) · [Tested versions](docs/how-it-works.md#tested-versions) · [Update or remove](INSTALL.md#update-or-remove)

## Add a note

1. Open a second terminal in the folder where Codex started the task.
2. Run `contextpins`. If several chats are active, pick one.
3. Type or paste a fact. **Ctrl+D** sends it. **Ctrl+C** cancels.

If the command isn’t on your PATH, use `"$HOME/.local/bin/contextpins"`. On a Mac, try `contextpins --window` or the experimental [project toolbar action](INSTALL.md#mac-project-action).

```sh
contextpins --list
contextpins --withdraw NOTE_ID
```

You can withdraw a **waiting** note. **Offered** means the hook picked it up. It can’t confirm that Codex used it.

## When to use it

| What you need | What to use |
| --- | --- |
| Share a fact if there’s still time | **ContextPins** |
| Correct a requirement or change direction now | **Steer** |
| Start a separate follow-up after this turn | **Queue** |
| Halt work immediately | **Stop** and check any running commands |

The next [supported tool result](docs/how-it-works.md#why-these-hooks) can carry the note. Hosted web searches and a reply that’s already streaming can’t. Waiting notes expire when the turn ends or after an hour, whichever comes first.

Only add facts you’d share in the chat. [Codex receives them as developer context](docs/how-it-works.md#what-codex-sees) and can retain them in later turns.

[Checking a late requirement](docs/requirements.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE) · [Third-party code](vendor/README.md)
