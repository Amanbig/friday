# Friday

A voice-controlled assistant for your computer. It listens for "Friday", thinks with an LLM (cloud or local), acts through tools, and can write new tools for itself.

## Setup

```
./setup.sh          # uv sync, then downloads the voice and speech models
```

Needs Linux with X11, [uv](https://docs.astral.sh/uv/), and PortAudio (`sudo apt install libportaudio2`). uv installs Python 3.11+ if you don't have it.

Dependencies live in `pyproject.toml` and are pinned in `uv.lock`. Add one with `uv add <package>`.

Pick an LLM in `config.toml`, then put the key in `.env`:

| Provider | Setup |
|---|---|
| groq (free tier) | `GROQ_API_KEY` in `.env`, `provider = "groq"` |
| openai, openrouter, gemini | the matching `*_API_KEY` in `.env` |
| ollama (local) | install Ollama, `ollama pull qwen2.5:3b` |

`FRIDAY_PROVIDER=groq ./run.sh` overrides the config for one run.

## Run

```
./run.sh                  # voice + HUD
./run.sh --text           # type commands in the terminal instead of the mic
./run.sh --no-overlay     # no HUD
./run.sh --mute           # don't speak replies
./run.sh --demo           # HUD with fake data
uv run friday             # same as ./run.sh, without loading .env
./install-autostart.sh    # start at login (--remove to undo)
```

Say "Friday, <command>", or just "Friday" and wait for "Yes?".

## Stopping Friday

- Say "Friday, stop" (works while it is thinking or working; the mic is muted while it speaks).
- Press `Ctrl+Shift+F12` (configurable in `config.toml`). This also cuts off speech.
- Right-click the HUD. Double-click the HUD to quit.

## What it can do

| Area | Tools |
|---|---|
| System | `run_shell`, `open_app`, `open_url`, `set_volume`, `system_info`, `get_time` |
| Files | `list_dir`, `read_file`, `write_file`, `trash_path` |
| Screen | `take_screenshot`, `look_at_screen` (needs a vision model) |
| Memory | `remember`, `recall`, `forget` |
| Skills | `save_skill`, `run_skill`, `list_skills`, `delete_skill` |
| Self-extension | `create_tool`, `remove_tool`, `list_tools` |

## Safety model

- Read-only shell commands run directly. Anything else asks you out loud ("Okay? Say yes or no.").
- Never run, even if you agree: `rm -rf /`, `mkfs`, `dd` onto a disk, fork bombs.
- Deleting moves to the trash, not permanent removal.
- Every tool call and approval is logged to `logs/audit.jsonl`.
- Sending your screen to a cloud provider asks once per session. Local providers don't ask.
- The shell checks are pattern-based, not a sandbox. After you say yes, a command runs with your full user rights.

## Learning

- **Facts** about you are saved with `remember` and added to the prompt when relevant.
- **Feedback**: "thanks" or "perfect" rates the last action +1. "No, I meant ..." or "that's wrong" rates it -1 and keeps your words. Similar future requests see these lessons.
- **Skills**: a successful sequence of tool calls can be saved with parameters and replayed. Skills that get complaints are no longer suggested.
- **Self-extension**: when no tool fits, Friday writes one, tests it in a subprocess with CPU, memory and time limits, asks you, saves it to `friday/tools/generated/` and commits it to git. `git revert` undoes it.

This is learning by retrieval, not model training. Nothing changes in the LLM itself.

## Layout

```
pyproject.toml, uv.lock    dependencies
friday/cli.py              entry point (python -m friday)
config.toml                provider, models, hotkey
friday/core/               events, brain, memory, skills, permissions, voice in/out, vision
friday/tools/              built-in tools, self-extension, generated/ (Friday's own tools)
friday/overlay/            PySide6 + QML HUD
memory/, logs/, models/    local data, ignored by git
```

The HUD only talks to the core through `friday/core/events.py`, so it can be replaced.
