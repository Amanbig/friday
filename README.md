# Friday

A voice-controlled assistant for your computer, in the spirit of the one from the Iron Man films. Say "Friday", give a command, and it acts on your machine: opening apps, running commands, reading your screen, managing files. It remembers what you tell it, learns from your reactions, and can write new tools for itself when it lacks one.

It runs on Linux (X11). The voice, the HUD and the tools run locally. The thinking is done by an LLM you choose, either a cloud API or a local model.

## Contents

1. [Quick start](#quick-start)
2. [Requirements](#requirements)
3. [Choosing an LLM](#choosing-an-llm)
4. [Running it](#running-it)
5. [Using it](#using-it)
6. [Stopping it](#stopping-it)
7. [Configuration](#configuration)
8. [Safety model](#safety-model)
9. [How it learns](#how-it-learns)
10. [Troubleshooting](#troubleshooting)
11. [Extending it](#extending-it)
12. [Project layout](#project-layout)
13. [Known limits](#known-limits)

## Quick start

```bash
sudo apt install libportaudio2          # system audio library (Debian/Ubuntu)
curl -LsSf https://astral.sh/uv/install.sh | sh   # install uv, if you don't have it

git clone https://github.com/Amanbig/friday.git && cd friday
./setup.sh                              # installs packages, downloads voice + speech models

./run.sh                                # voice + HUD. Right-click the HUD > Settings to add an API key
```

On first run, if no key is set, Friday still starts and opens Settings for you. Type into the box at the bottom of the HUD to try it before using the mic, or run `./run.sh --text` for a terminal-only session.

`setup.sh` is safe to re-run. It also creates your config in `~/.config/friday/` (see [Configuration](#configuration)).

## Requirements

| Need | Notes |
|---|---|
| Linux with X11 | Check with `echo $XDG_SESSION_TYPE`. Wayland is not supported (see [Known limits](#known-limits)). |
| [uv](https://docs.astral.sh/uv/) | Manages Python and packages. It installs Python 3.11+ for you if needed. |
| PortAudio | `sudo apt install libportaudio2` |
| A microphone and speakers | Friday uses your system default devices. |
| About 7 GB RAM | The speech model runs on the CPU. A local LLM needs more. |
| Internet for setup | Downloads about 63 MB (voice) plus the speech model (about 140 MB). Cloud LLMs also need it while running. |

No GPU is needed.

## Choosing an LLM

Friday talks to any OpenAI-compatible chat API. Pick a provider and paste its key in **Settings** (right-click the HUD), or edit `~/.config/friday/config.toml` and `~/.config/friday/.env` by hand.

| Provider | Cost | Setup |
|---|---|---|
| `groq` | Free tier | Get a key at console.groq.com and paste it in Settings. |
| `openai` | Paid | Key from platform.openai.com |
| `openrouter` | Paid, many models | Key from openrouter.ai |
| `gemini` | Free tier | Key from Google AI Studio |
| `ollama` | Free, local | Install [Ollama](https://ollama.com), then `ollama pull qwen2.5:3b` and `ollama pull moondream` (screen reading). No key. |

Changes in Settings apply immediately, with no restart. To switch for one run only:

```bash
FRIDAY_PROVIDER=groq ./run.sh
FRIDAY_PROVIDER=groq FRIDAY_MODEL=llama-3.3-70b-versatile ./run.sh
```

Which should you pick? The cloud models are far better at choosing the right tool and at writing new tools. A small local model (3B) on a modest machine is slow and makes more mistakes with tool calls. Start with a cloud model, and move to a local one if privacy matters more than quality.

If you use a cloud provider, your spoken commands (as text), tool results, and any screen images you approve are sent to that provider. Audio itself never leaves your machine, because speech recognition is local.

## Running it

```bash
./run.sh                  # voice + HUD (the normal mode)
./run.sh --text           # type commands in the terminal instead of using the mic
./run.sh --no-overlay     # no HUD
./run.sh --mute           # don't speak replies (confirmation questions print instead)
./run.sh --demo           # HUD only, with fake states, to see the visuals
uv run friday             # same as ./run.sh
friday --paths            # (inside the virtualenv) show where config and data live
python -m friday          # same, from inside the virtualenv
```

Flags combine, for example `./run.sh --text --no-overlay --mute` for a terminal-only session.

**Start at login:**

```bash
./install-autostart.sh            # adds ~/.config/autostart/friday.desktop
./install-autostart.sh --remove   # undo
```

**First start:** loading the speech model takes about half a minute. The HUD shows "Loading speech model..." and then `Say "Friday" to wake me.` Friday also says "Friday online." The text box works straight away.

## Using it

Say "Friday" followed by a command, or say "Friday" alone, wait for "Yes?", and then give the command. "Hey Friday" works too. The wake word must come at the start of the sentence, so a sentence like "it is Friday today" does not trigger it.

You can also type instead of speaking. Press Enter to send. Typing "stop" stops the current task. Where the text bar appears is up to you (Settings > Interface):

| Text bar | Behaviour |
|---|---|
| Always visible (default) | The bar is always at the bottom of the HUD. |
| Show with a shortcut | The HUD stays clean. Press `Ctrl+Shift+F9` (or right-click > Type a command) to open the bar. Enter sends and closes it. Escape closes it. |
| Hidden | No text bar. Voice only. |

In any mode, the shortcut focuses the bar if it is already showing. Change the shortcut in Settings. Window managers differ in how they hand keyboard focus to an always-on-top window. If the bar opens but won't take typing, click it once.

The HUD shows what Friday is doing:

| Colour | State |
|---|---|
| Blue | Idle |
| Cyan | Listening |
| Orange | Thinking or working |
| Green | Speaking |

Things to try:

```
"Friday, what time is it?"
"Friday, how much memory is free?"
"Friday, open Firefox."
"Friday, open youtube.com."
"Friday, set the volume to 30."
"Friday, list what's in my Downloads folder."
"Friday, what's on my screen?"
"Friday, remember that I prefer dark mode."
"Friday, create a notes file on my desktop called ideas."
"Friday, delete that file."          (it asks you to confirm)
"Friday, save that as a skill."      (after it finishes a multi-step task)
```

**Confirmations.** For anything risky, Friday says what it wants to do and asks "Okay? Say yes or no." Answer without the wake word. Silence, "no", or an unclear answer counts as no.

**Errors.** If something goes wrong (no internet, a rejected API key, a missing microphone), a red banner appears in the HUD for a few seconds and Friday says what happened. Full details go to the log file. Voice input retries on its own if the mic fails, so the typing box keeps working meanwhile.

**Feedback.** Say "thanks" or "perfect" after a good result, and "no, I meant ..." or "that's wrong" after a bad one. Friday uses these to improve (see [How it learns](#how-it-learns)).

### What it can do

| Area | Tools |
|---|---|
| System | `run_shell`, `open_app`, `open_url`, `set_volume`, `system_info`, `get_time` |
| Files | `list_dir`, `read_file`, `write_file`, `trash_path` |
| Screen | `take_screenshot`, `look_at_screen` (needs a vision model) |
| Memory | `remember`, `recall`, `forget` |
| Skills | `save_skill`, `run_skill`, `list_skills`, `delete_skill` |
| Self-extension | `create_tool`, `remove_tool`, `list_tools` |

## Stopping it

| Method | Works when |
|---|---|
| Say "Friday, stop" (also "cancel", "never mind", "shut up") | Friday is thinking or running tools. The mic is muted while it speaks, so this cannot interrupt speech. |
| Type "stop" in the HUD | Same as saying it. |
| Press `Ctrl+Shift+F12` | Always. Cancels the current task, cuts off speech, and denies any pending question. |
| Right-click the HUD, then Stop | Always. Same as the hotkey. |

To quit Friday, right-click the HUD and choose **Quit Friday**.

Stopping takes effect between steps. A shell command that is already running continues until it finishes or times out (30 seconds by default).

## Configuration

Settings are in `~/.config/friday/config.toml` and your API keys in `~/.config/friday/.env` (readable only by you). Both are created on first run. Most things can be changed in the Settings window (right-click the HUD): provider, model, vision model, API key and the stop hotkey. Saving keeps the comments in the file. `friday --paths` prints the exact locations.

```toml
[llm]
provider = "groq"          # which [providers.*] section to use
max_tool_rounds = 8        # max tool-calling steps per request

[control]
stop_hotkey = "<ctrl>+<shift>+<f12>"

[providers.groq]
base_url = "https://api.groq.com/openai/v1"
model = "llama-3.3-70b-versatile"
vision_model = "meta-llama/llama-4-scout-17b-16e-instruct"   # leave empty to disable screen reading
api_key_env = "GROQ_API_KEY"                                  # name of the variable in .env
```

**Add another provider.** Any service with an OpenAI-compatible API works. Add a `[providers.myname]` section with `base_url`, `model`, `vision_model` and `api_key_env`, then set `provider = "myname"`.

**Environment overrides.**

| Variable | Effect |
|---|---|
| `FRIDAY_PROVIDER` | Use this provider instead of `config.toml`'s. |
| `FRIDAY_MODEL` | Override the chat model. |
| `FRIDAY_VISION_MODEL` | Override the vision model. |

**Where files go.** Nothing is stored in the project folder, so you can update or delete the code without losing your setup. To use other folders, set `FRIDAY_CONFIG_DIR` and `FRIDAY_DATA_DIR`.

| Path | Contents |
|---|---|
| `~/.config/friday/config.toml` | Provider, models, hotkey. |
| `~/.config/friday/.env` | Your API keys. |
| `~/.local/share/friday/memory/friday.db` | Facts, past requests with ratings, saved skills. Delete it to wipe Friday's memory. |
| `~/.local/share/friday/tools/` | Tools Friday wrote for itself. This folder is its own git repo. |
| `~/.local/share/friday/logs/audit.jsonl` | Every tool call and approval, one JSON line each. |
| `~/.local/share/friday/logs/friday.log` | Errors with full tracebacks. |
| `~/.local/share/friday/models/piper/` | The voice model files. |
| `~/Pictures/friday_screenshots/` | Screenshots from `take_screenshot`. |

The defaults for a new install live in `friday/default_config.toml`. If you delete `~/.config/friday/config.toml`, Friday recreates it from that file.

**Change the voice.** Settings > Voice. Pick one from the list or type any Piper voice id from [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) (for example `en_US-lessac-medium`). If it isn't installed, Friday downloads it in the background when you save and keeps the current voice until the download works.

**Change the speech recognition model.** Settings > Voice. `base.en` (the default) is fast and English only. `small.en` hears better but is slower on a CPU. Models without `.en` support other languages when Language is set to `auto`. A new model downloads the first time you speak after saving.

**Change the wake words.** Settings > Voice. Add whatever the recognizer actually hears, for example `fry day`. Friday listens for any of them at the start of a sentence.

**Change the system prompt.** Settings > Prompt. This is the text that tells the language model who it is. "Reset to default" restores the built-in one, and the built-in prompt keeps improving with updates only while you haven't customised it. If you rewrite it, keep the sentences about tools, `remember`, `save_skill` and `create_tool`, or Friday may stop using them.

**Other options.** Max steps per request (how many tool calls it may chain), whether replies are spoken aloud, and both global shortcuts are in Settings. Everything is also a plain setting in `~/.config/friday/config.toml` (`[llm]`, `[ui]`, `[voice]`, `[control]`).

## Safety model

Friday can run commands on your machine, so it is cautious by default.

- **Read-only commands run directly.** Examples: `ls`, `cat`, `df`, `ps`, `echo`, and pipes between them.
- **Everything else asks first**, out loud. This includes `sudo`, `python`, `rm`, redirects (`>`), command chains (`;`, `&&`), overwriting a file, and moving something to the trash.
- **Some commands are never run**, even if you agree: `rm -rf /`, `mkfs`, `dd` onto a disk, fork bombs, recursive `chmod` on `/`.
- **Deleting is recoverable.** `trash_path` moves files to the trash.
- **Audit log.** Every tool call and every approval or refusal goes to `~/.local/share/friday/logs/audit.jsonl`.
- **Your screen stays local unless you allow it.** With a cloud provider, the first screen read of each session asks permission. Local providers don't ask.
- **Stop works at any time** (see [Stopping it](#stopping-it)).

What this does not give you: the shell checks are pattern-based, not a sandbox. Once you say yes, a command runs with your full user rights. Read what Friday says it wants to do before agreeing.

## How it learns

This is learning by retrieval, not model training. Nothing changes inside the LLM. Friday gets better because it keeps notes and reads them next time.

- **Facts.** Anything you ask it to remember, or that it decides is a lasting preference, is saved and added to the prompt when relevant. "Remember that I use Firefox" means it opens Firefox next time you say "open the browser".
- **Feedback as a reward signal.** "Thanks" or "perfect" rates the last action +1. "No, I meant ..." or "that's wrong" rates it -1 and keeps your words. Before answering a similar request later, Friday reads those past ratings and your corrections.
- **Skills.** After a successful multi-step task, say "save that as a skill". Friday stores the steps with parameters, so "check the weather in Paris" can become a reusable skill for any city. Skills replay through the normal tools, so permission checks still apply. A skill that collects complaints stops being suggested.
- **Self-extension.** When no tool fits, Friday writes a new one. The pipeline: static check of the code (never executed), a test run in an isolated subprocess with CPU, memory and time limits, your spoken approval, then it is saved to `~/.local/share/friday/tools/` and committed to that folder's own private git repo (not your project's). Generated tools always run in a subprocess. To undo one, say "remove the tool", or run `git -C ~/.local/share/friday/tools revert <commit>`.

## Troubleshooting

**"I can't reach the language model."**
With the default `ollama` provider, Ollama must be running with the model pulled. For cloud providers, check your internet connection. Open Settings to switch provider.

**"The API key was rejected."**
Paste the key again in Settings. Keys are stored in `~/.config/friday/.env`.

**Friday starts but says it has no language model.**
No API key is set for the chosen provider. Friday opens Settings automatically. Add the key and press Save. No restart is needed.

**Something broke and I want details.**
The HUD banner gives a short reason. The full traceback is in `~/.local/share/friday/logs/friday.log`. Errors are also printed to the terminal if you started Friday from one.

**Friday doesn't react to "Friday".**
- Check the mic works: `arecord -d 3 test.wav && aplay test.wav`.
- Make sure the right input is the system default (`pavucontrol` or your sound settings).
- Speak after the HUD says `Say "Friday" to wake me.` The first half-minute is model loading.
- Whisper sometimes mishears the name. Run `./run.sh --text` first to confirm the rest works, then add what it hears (for example `fry day`) as an extra wake word in Settings > Voice.
- In a noisy room, the one-second noise calibration at startup can set the threshold too high. Restart Friday in a quiet moment.

**No sound from Friday.**
Check your default output device, and that `--mute` isn't set. Piper needs the voice files in `~/.local/share/friday/models/piper/`. Re-run `./setup.sh` if they're missing.

**"[hotkey] unavailable" at startup.**
The global hotkey needs X11. You can still stop Friday by voice or by right-clicking the HUD.

**The HUD doesn't appear.**
Run `./run.sh --demo` to test it alone. Errors loading it are printed to the terminal. On Wayland, the always-on-top overlay is not reliable. Use an X11 session, or `--no-overlay`.

**"Error: no vision model is configured."**
Set the vision model for your provider in Settings. For Ollama, run `ollama pull moondream` first.

**It does the wrong thing, or picks the wrong tool.**
Say "no, I meant ..." so it learns. If a small local model keeps failing, try a cloud model.

**A message about unauthenticated requests to the HF Hub.**
Harmless. It appears when downloading the speech model without a Hugging Face token.

**Reset everything.** Delete `~/.local/share/friday/memory/friday.db` to clear memory and skills. Delete `~/.local/share/friday/logs/` to clear the logs. To remove tools Friday created, delete the `.py` files in `~/.local/share/friday/tools/`. To start over completely, delete `~/.config/friday` and `~/.local/share/friday` (this also deletes the downloaded voice, so run `./setup.sh` again).

## Extending it

### Add a built-in tool

A tool is a Python function with type hints and a docstring. The docstring tells the model when to use it. It should return a string.

```python
# friday/tools/builtin.py (or any module imported from friday/tools/__init__.py)
from friday.core.tools import tool

@tool
def battery_level() -> str:
    """Get the battery percentage."""
    import psutil
    b = psutil.sensors_battery()
    return f"{b.percent:.0f}%" if b else "No battery."
```

Supported parameter types are `str`, `int`, `float`, `bool`, `list` and `dict`. For anything risky, gate it with `authorize("what I'm about to do")` from `friday.core.permissions`, as `write_file` and `trash_path` do.

### Let Friday add tools itself

Just ask for something it can't do yet. It will write the tool, test it, ask for your approval, and save it to `~/.local/share/friday/tools/`. List everything it has with "Friday, list your tools".

### Replace the HUD

The HUD only talks to the core through the event bus in `friday/core/events.py` (topics: `state`, `level`, `transcript`, `tool`, `tool_result`, `stop`). Any other front end can subscribe to the same events.

### Dependencies

Dependencies are in `pyproject.toml` and pinned in `uv.lock`.

```bash
uv add some-package        # add a dependency
uv sync                    # install exactly what the lockfile says
uv lock --upgrade          # update pins
```

### Development notes

- There is no automated test suite yet.
- History is one commit per feature. Tools Friday creates are committed to their own repo in `~/.local/share/friday/tools/`, not this one.

## Project layout

```
pyproject.toml, uv.lock     dependencies
setup.sh                    one-time setup
run.sh                      start Friday
install-autostart.sh        start at login

friday/cli.py               entry point (python -m friday)
friday/assets.py            downloads models, creates user config
friday/default_config.toml  template for ~/.config/friday/config.toml
friday/default.env          template for ~/.config/friday/.env
friday/core/
  paths.py                  where config and data live
  config.py                 reads the user's config and .env
  settings.py               what the Settings window reads and saves
  assistant.py              wires brain, speech and hotkey; survives a bad config
  errors.py                 error reporting, log file, retrying loops
  events.py                 event bus between the core and the HUD
  brain.py                  agent loop: LLM -> tools -> answer
  tools.py                  tool registry
  commands.py               "stop" and similar control phrases
  prompt.py                 the built-in system prompt
  voice_input.py            mic, wake word, speech-to-text
  voice_output.py           text-to-speech
  permissions.py            risk rules, spoken confirmations, audit log
  memory.py                 facts, past requests, ratings (SQLite)
  feedback.py               detects praise and complaints
  skills.py                 saved tool sequences
  vision.py                 screen capture and image questions
  hotkey.py                 global stop hotkey
friday/tools/
  builtin.py                system, file and app tools
  memory_tools.py           remember / recall / forget
  skill_tools.py            save / run skills
  screen_tools.py           screenshots and screen reading
  selfext.py                create / remove tools
  sandbox_runner.py         runs generated tools in isolation
friday/overlay/             PySide6 + QML HUD (Hud.qml, SettingsWindow.qml)
```

## Known limits

- **Linux and X11 only.** The hotkey and always-on-top overlay depend on X11. Windows, macOS and Wayland are not supported.
- **Cannot interrupt speech by voice.** The mic is muted while Friday speaks, to avoid hearing itself. Use the hotkey or right-click the HUD.
- **English only.** The speech model and the voice are English.
- **Wake word matching.** Friday listens to every utterance and checks the text for "Friday", which uses CPU while idle. A dedicated wake-word model would be lighter.
- **Search is keyword-based.** Memory lookup matches words, not meaning. "Browser" will not find a fact that only says "Firefox".
- **Shell safety is rule-based.** See [Safety model](#safety-model).
- **Quality depends on the LLM.** Small local models are weak at tool calling and at writing new tools.
