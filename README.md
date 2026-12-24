# Friday

A voice-controlled assistant for your computer, in the spirit of the one from the Iron Man films. Say "Friday", give a command, and it acts on your machine: opening apps, running commands, reading your screen, managing files. It remembers what you tell it, learns from your reactions, and can write new tools for itself when it lacks one.

It runs on Linux, Windows and macOS. The voice, the HUD and the tools run locally. The thinking is done by an LLM you choose, either a cloud API or a local model.

## Contents

1. [Install](#install)
2. [Run from source](#run-from-source)
3. [Requirements](#requirements)
4. [Choosing an LLM](#choosing-an-llm)
5. [Running it](#running-it)
6. [Using it](#using-it)
7. [Stopping it](#stopping-it)
8. [Configuration](#configuration)
9. [Safety model](#safety-model)
10. [How it learns](#how-it-learns)
11. [Troubleshooting](#troubleshooting)
12. [Extending it](#extending-it)
13. [Releasing](#releasing) (and [release notes](release_notes.md))
14. [Project layout](#project-layout)
15. [Known limits](#known-limits)
16. [License](#license)

## Install

Download the file for your system from the [Releases page](https://github.com/Amanbig/friday/releases). Installers do not contain the voice or speech models. Friday downloads them the first time it runs (about 200 MB, the HUD says so), so the install itself stays small and works offline.

| System | File | Install |
|---|---|---|
| Debian, Ubuntu, Mint | `friday_<version>_amd64.deb` | `sudo apt install ./friday_<version>_amd64.deb` |
| Fedora, RHEL, openSUSE | `friday-<version>.x86_64.rpm` | `sudo dnf install ./friday-<version>.x86_64.rpm` |
| Other Linux | `friday-<version>-linux-x86_64.tar.xz` | Unpack it (`tar -xf`) and run `Friday/Friday`. Install PortAudio first. |
| Windows 10/11 | `Friday-Setup-<version>.exe` | Run it. It installs for your user only (no admin prompt). Offers a "start at login" option. |
| Windows, no installer | `friday-<version>-windows-x64.zip` | Unzip and run `Friday.exe`. |
| macOS (Apple silicon) | `Friday-<version>-macos-arm64.dmg` | Open it and drag Friday to Applications. |

Intel Macs: there are no installers from v0.3.0 on; v0.2.0 is the last one. [Running from source](#run-from-source) still works there.

Each release also has `SHA256SUMS.txt`. The installers are not code-signed, so expect a warning on first launch: on Windows choose **More info > Run anyway** in SmartScreen. On macOS right-click Friday, choose **Open**, and confirm.

**First run on each system**

- **Linux:** start it from your app menu or run `friday`. It needs X11 for the overlay and hotkeys (see [Known limits](#known-limits)).
- **Windows:** allow microphone access if Windows asks (Settings > Privacy > Microphone).
- **macOS:** allow the **Microphone** when asked. For the global shortcuts, also add Friday under System Settings > Privacy & Security > **Accessibility** and **Input Monitoring**, then restart it.

Then right-click the HUD > **Settings** and paste an API key (or pick a local model).

To check an install, run `friday --selftest` (on Windows: `Friday.exe --selftest`, the report is printed if you run it from a terminal). To see which version you have: `friday --version`.

## Run from source

You need git and [uv](https://docs.astral.sh/uv/), which installs Python 3.11+ and all packages for you. Each
system has its own scripts in [`scripts/`](scripts/):

| | Linux | macOS | Windows |
|---|---|---|---|
| Install uv | `curl -LsSf https://astral.sh/uv/install.sh \| sh` | same, or `brew install uv` | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |
| Extra system library | PortAudio: `sudo apt install libportaudio2` (dnf/pacman/zypper: `portaudio`) | none | none |
| Set up | `scripts/linux/setup.sh` | `scripts/macos/setup.sh` | double-click `scripts\windows\setup.bat`, or `scripts\windows\setup.ps1` |
| Start | `scripts/linux/run.sh` | `scripts/macos/run.sh` | double-click `scripts\windows\run.bat` (no console), or `scripts\windows\run.ps1` |
| Start at login | `scripts/linux/autostart.sh` | `scripts/macos/autostart.sh` | `scripts\windows\autostart.ps1` |
| Undo start at login | `... autostart.sh --remove` | `... autostart.sh --remove` | `... autostart.ps1 -Remove` |

```bash
git clone https://github.com/Amanbig/friday.git && cd friday
scripts/linux/setup.sh          # or the macOS / Windows one: packages, then the voice and speech models
scripts/linux/run.sh            # voice + HUD. Right-click the HUD > Settings to add an API key
```

The setup scripts are safe to re-run. They check what's missing (uv, and PortAudio on Linux) and say how to
install it. They also create your config (see [Configuration](#configuration)). Add `--no-models` (`-NoModels` on
Windows) to skip the model download, and Friday fetches the models the first time it needs them.

Without the scripts, the same steps work on any system:

```bash
uv sync                          # packages
uv run python -m friday.assets   # voice and speech models (optional: the first run downloads them too)
uv run friday                    # start
```

On first run, if no key is set, Friday still starts and opens Settings for you. Type into the box at the bottom of
the HUD to try it before using the mic, or run `uv run friday --text` for a terminal-only session.

**macOS:** allow microphone access when asked. For the global shortcuts, add your terminal (or Friday) under System
Settings > Privacy & Security > Accessibility and Input Monitoring. **Windows:** allow microphone access if asked
(Settings > Privacy > Microphone).

## Requirements

| Need | Notes |
|---|---|
| Linux (X11), Windows 10/11 or macOS 12+ | The Linux packages need Ubuntu 24.04+, Linux Mint 22+, Debian 13+, Fedora 40+ or another system with glibc 2.39+ (check with `ldd --version`); on older ones, [run from source](#run-from-source). On Linux, check `echo $XDG_SESSION_TYPE` too: Wayland is not supported (see [Known limits](#known-limits)). |
| [uv](https://docs.astral.sh/uv/) | Manages Python and packages. It installs Python 3.11+ for you if needed. |
| PortAudio (Linux only) | `sudo apt install libportaudio2`. The .deb and .rpm pull it in for you. Windows and macOS include it. |
| A microphone and speakers | Friday uses your system default devices. |
| About 7 GB RAM | The speech model runs on the CPU. A local LLM needs more. |
| Internet for setup | Downloads about 63 MB (voice) plus the speech model (about 140 MB). Cloud LLMs also need it while running. |

No GPU is needed.

## Choosing an LLM

Friday talks to any OpenAI-compatible chat API. Pick a provider and paste its key in **Settings** (right-click the HUD), or edit `~/.config/friday/config.toml` and `~/.config/friday/.env` by hand.

| Provider | Cost | Setup |
|---|---|---|
| `groq` | Free tier (limited) | Get a key at console.groq.com and paste it in Settings. |
| `openai` | Paid | Key from platform.openai.com |
| `openrouter` | Paid, many models | Key from openrouter.ai |
| `gemini` | Free tier | Key from Google AI Studio |
| `mistral` | Free tier, paid | Key from console.mistral.ai |
| `deepseek` | Paid, cheap | Key from platform.deepseek.com. No screen reading. |
| `lmstudio` | Free, local | Install [LM Studio](https://lmstudio.ai), download a model, start its local server. No key. |
| `ollama` | Free, local | Install [Ollama](https://ollama.com), then `ollama pull qwen2.5:3b` and `ollama pull moondream` (screen reading). No key. |

**Picking a model.** In Settings > Models, Friday asks the provider which models your key can use and lists them in the Primary, Fast and Vision model dropdowns. When the provider says what each model can do (Mistral and OpenRouter do), the chat lists only show models that can use tools and the Vision list only models that read images, so speech models like Voxtral don't appear. Pick a capable model: small ones (8B and under) often answer instead of acting, or misuse tools. With **tool routing** enabled (on by default), Friday sends a lean core plus the most relevant tools instead of all 46+ built-in and MCP tool schemas — cutting tool-schema overhead by **~68% on average** (and **85%+** with MCP servers attached). You can also set an optional **Fast model** so simple single-intent turns run cheaply and automatically escalate to your primary model on complex requests, errors, or multi-step work.

**Rate limits.** Free tiers allow only a few requests per second or minute, and one spoken request can take several (one per tool step). When the provider says "too many requests", Friday waits as long as it asks (up to 20 seconds, three tries) with a countdown in the HUD, instead of failing straight away. Stop cancels the wait. This happens when you open Settings or switch provider (if a key is saved), or when you press **Load models** after pasting a new key. Embedding, speech and image-only models are left out. You can still type any model name. Model names change often, so this list is the most reliable source. If a default in `config.toml` stops working, pick a current one here.

New providers added in later versions appear in your existing config automatically. When a provider retires one of Friday's default models, the default is replaced too, but only if you never changed it. If your saved model is no longer in a provider's list, Settings says so in orange.

**Provider notes** (checked December 2026; providers change their line-ups often, so the Model dropdown is the source of truth):

| Provider | Default model | Notes |
|---|---|---|
| groq | `openai/gpt-oss-120b`, vision `qwen/qwen3.8-27b` (preview) | Groq retired its Llama 3.3 and Llama 4 models for free and developer accounts in mid 2026. |
| gemini | `gemini-2.5-flash` | Gemini reports a wrong key as error 400. Friday sends back Gemini's "thought signatures" on tool calls, which its thinking models require. |
| mistral | `mistral-small-latest` | The free plan reportedly allows few or no requests for Medium/Small; Friday then says the model isn't allowed on your plan. |
| deepseek | `deepseek-flash` | Thinking mode is on by default; Friday sends DeepSeek's `reasoning_content` back, which it requires when tools are used. No screen reading. |
| openrouter | `anthropic/claude-haiku-4.5` | Model list is public; OpenRouter's `reasoning_details` are passed back for Gemini models. |
| openai | `gpt-4o-mini` | |
| ollama, lmstudio | your local model | Local models must support tool calling (Friday says so if they don't). |

Changes in Settings apply immediately, with no restart. To switch for one run only:

```bash
FRIDAY_PROVIDER=groq uv run friday
FRIDAY_PROVIDER=groq FRIDAY_MODEL=openai/gpt-oss-20b uv run friday
```

Which should you pick? The cloud models are far better at choosing the right tool and at writing new tools. A small local model (3B) on a modest machine is slow and makes more mistakes with tool calls. Start with a cloud model, and move to a local one if privacy matters more than quality.

If you use a cloud provider, your spoken commands (as text), tool results, and any screen images you approve are sent to that provider. Audio itself never leaves your machine, because speech recognition is local.

## Running it

The examples use `uv run friday`, which works on every system from the project folder. The run scripts in
`scripts/` accept the same options, and an installed copy is just `friday` (`Friday.exe` on Windows).

```bash
uv run friday                  # voice + HUD (the normal mode)
uv run friday --text           # type commands in the terminal instead of using the mic
uv run friday --no-overlay     # no HUD
uv run friday --mute           # don't speak replies (confirmation questions print instead)
uv run friday --demo           # HUD only, with fake states, to see the visuals
uv run friday --paths          # show where config, keys, data and Friday's own tools are stored
uv run friday --selftest       # check that every part of this install works
uv run friday --version
```

Flags combine, for example `uv run friday --text --no-overlay --mute` for a terminal-only session.

**Start at login:** Settings > Interface > "Start Friday when I log in", the autostart script for your system (see
[Run from source](#run-from-source)), or `uv run friday --install-autostart` (`--remove-autostart` to undo). On
Linux this adds `~/.config/autostart/friday.desktop`, on macOS a LaunchAgent, and on Windows an entry under
`HKCU\...\Run` that starts without a console window.

**First start:** loading the speech model takes about half a minute. The HUD shows "Loading speech model..." and then `Say "Friday" to wake me.` Friday greets you ("Good afternoon, sir. All systems online."). Change how she addresses you in Settings > Personality. The text box works straight away.

## Using it

Say "Friday" followed by a command, or say "Friday" alone, wait for "Yes?", and then give the command. "Hey Friday" works too. The wake word must come at the start of the sentence, so a sentence like "it is Friday today" does not trigger it.

You can also type instead of speaking. Press Enter to send. Typing "stop" stops the current task. Where the text bar appears is up to you (Settings > Interface):

| Text bar | Behaviour |
|---|---|
| Always visible (default) | The bar is always at the bottom of the HUD. |
| Show with a shortcut | The HUD stays clean. Press `Ctrl+Shift+F9` (or right-click > Type a command) to open the bar. Enter sends and closes it. Escape closes it. |
| Hidden | No text bar. Voice only. |

In any mode, the shortcut focuses the bar if it is already showing. Change the shortcut in Settings. Window managers differ in how they hand keyboard focus to an always-on-top window. If the bar opens but won't take typing, click it once.

The HUD shows what Friday is doing (plus a subtle live efficiency pill showing tokens, cache hits, routed tools, accessibility hits, and routing tier):

| Colour | State |
|---|---|
| Blue | Idle |
| Cyan | Listening |
| Orange | Thinking or working |
| Green | Speaking |

**HUD styles.** Pick a style with live animated previews in **Settings > Interface > HUD Style & Preview** (applies immediately on Save):

| Style | Size | Look & feel |
|---|---|---|
| Arc Reactor (`reactor`, default) | `420×560` | Full animated arc reactor, pulsing state pill, frosted transcript card, usage pill, and command bar |
| Glowing Orb (`orb`) | `300×390` | Clean breathing halo and sphere with minimal rings |
| Compact Bar (`compact`) | `420×128` | Sleek Dynamic-Island-inspired corner card with glowing mini orb, inline state/usage row, single-line transcript, and command box |
| Minimal Pill (`minimal`) | `410×68` | True single-line Dynamic Island pill with 3-bar mini equalizer, inline input, and near-zero overhead |

The Arc Reactor animation pauses automatically when another style is active. Hover the HUD for quick-action pills (**Settings**, **Stop** when active, **Quit**), or right-click anywhere on it. In **Settings > Interface > HUD Label & Status Pill** you can also change the **assistant name** (e.g. `NOVA` or `JARVIS` — applied to the HUD, placeholder, system prompt, and personality identity while the app itself stays **Friday**; wake words remain configurable in **Settings > Listening**) and independently show or hide the name, status word, spoken reply text (errors always still show), and live efficiency pill.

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

**Confirmations.** For anything risky, Friday says what it wants to do and asks "Okay? Say yes or no." Answer without the wake word, by voice or typing; you don't have to wait for her to finish asking, she stops as soon as you answer. Silence, "no", or an unclear answer counts as no.

**Errors.** If something goes wrong (no internet, a rejected API key, a missing microphone), a red banner appears in the HUD for a few seconds and Friday says what happened. Full details go to the log file. Voice input retries on its own if the mic fails, so the typing box keeps working meanwhile.

**Feedback.** Say "thanks" or "perfect" after a good result, and "no, I meant ..." or "that's wrong" after a bad one. Friday uses these to improve (see [How it learns](#how-it-learns)).

### What it can do

| Area | Tools |
|---|---|
| System | `run_shell`, `open_app`, `open_url`, `set_volume`, `system_info`, `get_time`, `list_processes`, `close_app`, `lock_screen` |
| Files | `list_dir`, `read_file`, `write_file`, `find_files`, `make_folder`, `move_path`, `copy_path`, `open_path`, `trash_path` |
| Web | `web_search` (no key needed), `read_webpage`, `get_weather` |
| Everyday | `calculate` (exact maths), `set_timer`, `list_timers`, `cancel_timers`, `media_control` (play/pause, next, previous, mute), `clipboard_read`, `clipboard_write` |
| Screen | `take_screenshot`, `look_at_screen` (frame-diff skips unchanged screens, optional `region="changed"` crop; needs a vision model) |
| Mouse and keyboard | `click` (accessibility tree / DOM first with 0 vision tokens, falls back to vision), `desktop_actions` (batch up to 10 actions with before/after diff), `type_text`, `press_keys`, `scroll` |
| Memory | `remember`, `recall`, `forget` |
| Skills | `save_skill`, `run_skill`, `list_skills`, `delete_skill` |
| Self-extension | `create_tool`, `remove_tool`, `list_tools`, `load_tools` (activates routed/MCP tools on demand) |
| MCP servers | Every tool of the [MCP servers](#mcp-servers) you add, named `mcp_<server>_<tool>` |

## Stopping it

| Method | Works when |
|---|---|
| Say "Friday" while she's talking | She stops talking and listens ("Yes?"); "Friday, open Firefox" stops her and does it. |
| Say "stop" or "Friday, stop" (also "cancel", "never mind", "shut up") | Any time, including while she talks: cancels the task and the speech. |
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
tool_routing = true        # send lean core + relevant tools (load_tools fetches others)
tool_top_k = 8             # max extra routed tools beyond the core set
model_routing = true       # use fast_model for simple turns when set
max_turn_tokens = 0        # optional per-turn token cap (0 = unlimited)

[ui]
hud_style = "reactor"          # reactor | orb | compact | minimal
assistant_name = "F.R.I.D.A.Y" # display label on the HUD (app stays Friday)
show_name = true               # show the name in the HUD pill
show_state = true              # show IDLE / LISTENING / THINKING / SPEAKING
show_usage = true              # show live token/cache/routing pill
show_transcript = true         # show spoken reply text on HUD (errors always still show)

[computer]
enabled = true
confirm = "risky"
prefer_accessibility = true  # try OS accessibility tree / DOM before vision when clicking

[control]
stop_hotkey = "<ctrl>+<shift>+<f12>"

[providers.groq]
base_url = "https://api.groq.com/openai/v1"
model = "openai/gpt-oss-120b"
# fast_model = ""                   # optional cheaper/faster model for simple turns
vision_model = "qwen/qwen3.8-27b"   # leave empty to disable screen reading
api_key_env = "GROQ_API_KEY"                                  # name of the variable in .env
```

**Add another provider.** Any service with an OpenAI-compatible API works. Add a `[providers.myname]` section with `base_url`, `model`, `vision_model` and `api_key_env`, then set `provider = "myname"`.

**Environment overrides.**

| Variable | Effect |
|---|---|
| `FRIDAY_PROVIDER` | Use this provider instead of `config.toml`'s. |
| `FRIDAY_MODEL` | Override the chat model. |
| `FRIDAY_FAST_MODEL` | Override the fast-tier model used for simple turns. |
| `FRIDAY_VISION_MODEL` | Override the vision model. |

**Where files go.** Nothing is stored in the project folder or the install folder, so you can update or uninstall without losing your setup. Run `friday --paths` to see the exact locations. The tools Friday writes for itself are kept in the **data** folder (`tools/`), not the config folder, and that folder is its own git repo so each tool can be rolled back.

| | Config (settings and keys) | Data (memory, logs, tools, voices) |
|---|---|---|
| Linux | `~/.config/friday` | `~/.local/share/friday` |
| macOS | `~/Library/Application Support/friday` | the same folder |
| Windows | `%LOCALAPPDATA%\friday` | the same folder |

To use other folders, set `FRIDAY_CONFIG_DIR` and `FRIDAY_DATA_DIR`. The table below uses the Linux paths.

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

**Choose the voice engine.** Settings > Voice > Voice engine.

| Engine | Sound | Cost |
|---|---|---|
| Piper (default) | Clear, a little robotic | 63 MB per voice, very fast on any CPU |
| [Kokoro](https://huggingface.co/onnx-community/Kokoro-82M-ONNX) | More natural rhythm and intonation | One 354 MB download, roughly 10x more CPU than Piper (still faster than real time on a modest 8-core CPU) |

Kokoro does not laugh, sigh or act out emotions. Models that do (Orpheus, Dia, Chatterbox) need a strong GPU. Kokoro's default voice is `bf_emma` (British female). The `bf_`/`af_` voices are British/American female and `bm_`/`am_` are male. The download is checked against a fixed checksum, and if Kokoro can't load (offline on first use, for example) Friday falls back to Piper and tells you.

**Change the voice.** Friday's default Piper voice is female (`en_GB-jenny_dioco-medium`). Settings > Voice. Pick one from the list or type any Piper voice id from [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) (for example `en_US-lessac-medium`). If it isn't installed, Friday downloads it in the background when you save and keeps the current voice until the download works.

**Change the speech recognition model.** Settings > Voice. `base.en` (the default) is fast and English only. `small.en` hears better but is slower on a CPU. Models without `.en` support other languages when Language is set to `auto`. A new model downloads the first time you speak after saving.

**Change the wake words.** Settings > Voice. Add whatever the recognizer actually hears, for example `fry day`. Friday listens for any of them at the start of a sentence.

**Choose a personality.** Settings > Personality sets how Friday talks, separately from how she works.

| Preset | Style | Humour | Greeting |
|---|---|---|---|
| FRIDAY (default) | Calm, quick, dry understatement, loyal | Now and then | "Good evening, sir. All systems online." |
| JARVIS | Polite, unflappable British butler; deadpan teasing | Often | "...All systems online, and, I trust, so are you." |
| Professional | Neutral and precise, no small talk | None | "Good evening, sir. Ready." |
| Cheerful | Warm, upbeat, encouraging | Now and then | "Good evening, sir! Lovely to see you..." |
| Sarcastic | Cheeky; roasts you a little, never cruelly | Often | "Oh, good evening, sir. Back again?..." |
| Custom | Whatever you write | Your choice | As FRIDAY |

Picking a preset fills in its description, which you can edit. Editing it makes the personality Custom. Humour (no jokes, now and then, often) and reply length (brief, normal, chatty) can be set on their own, and "Address me as" (sir, boss, your name) lives here too. Whatever you choose, Friday won't joke about errors, risks or lost data, or when you seem stressed or in a hurry. Her yes/no questions stay plain, and personality never changes what she does, only how she says it.

**Change the system prompt.** Settings > Prompt. This is how Friday operates: using tools, working on the computer, and safety. Tone and humour are not here; they come from the personality, which is added after it. "Reset to default" restores the built-in one, and the built-in prompt keeps improving with updates only while you haven't customised it. If you rewrite it, keep the sentences about tools, `remember`, `save_skill` and `create_tool`, or Friday may stop using them. Either way, Friday adds facts about your computer to every request (OS, shell, installed package managers, home folder and the time), so the model picks commands that fit your system.

**Update notifications.** Once a day, a packaged install asks GitHub Releases whether a newer Friday is out. When there is one, Friday says so once and the Settings window shows a download link. Nothing is downloaded or installed for you, and nothing about you is sent beyond a normal web request to `api.github.com`. Turn it off in Settings > Interface or with `check = false` under `[updates]`. Running from source never checks, since `git pull` updates you there. If GitHub can't be reached, Friday stays quiet and tries again on the next start.

**Faster replies.** Friday starts speaking the first sentence while the rest of the reply is still arriving. If a provider rejects streaming, she falls back to waiting for the whole reply for the rest of the session. Turn it off with `stream = false` under `[llm]`.

### MCP servers

[MCP](https://modelcontextprotocol.io) servers give Friday more tools, for example for GitHub, a database, Notion or your files. Add one in Settings > MCP: give it a name and either the command that starts it or its URL, then save. Its tools are available within a few seconds, and the tab shows whether it connected and how many tools it has.

| Field | Example |
|---|---|
| Local server (Friday starts it) | `npx -y @modelcontextprotocol/server-filesystem ~/Documents` |
| Remote server (Streamable HTTP) | `https://example.com/mcp` |

Turn "Friday may use it" off to keep a server configured but unused. "Ask first" decides which of its tools need your yes:

- **Before tools that could change or delete things** (default). Tools the server marks as read-only, or as never destroying anything, run straight away. Everything else asks, for example "I want to use delete note on the notes server (title: old). Okay?". A tool without those marks asks, because MCP treats an unmarked tool as possibly destructive.
- **Before every tool.**

Environment variables and HTTP headers go in `config.toml`. `${VAR}` is filled in from your environment or `.env`, so tokens stay out of the config file:

```toml
[mcp.servers.github]
command = "npx"
args = ["-y", "@modelcontextprotocol/server-github"]
env = { GITHUB_PERSONAL_ACCESS_TOKEN = "${GITHUB_TOKEN}" }   # GITHUB_TOKEN=... in .env
enabled = true
confirm = "destructive"     # or "always"

[mcp.servers.remote]
url = "https://example.com/mcp"
headers = { Authorization = "Bearer ${REMOTE_TOKEN}" }
```

A local server gets only basic environment variables (on Linux and macOS: `HOME`, `LOGNAME`, `PATH`, `SHELL`, `TERM`, `USER`) plus the ones you list. What it prints goes to `logs/mcp-<name>.log` in the data folder. A server that fails to start shows the reason in Settings and never stops Friday. Up to 60 tools per server are offered to the model. Only add servers you trust: a local one runs with your user rights, and the read-only marks come from the server itself.

**Mouse and keyboard.** When there's no command for something, Friday uses apps the way you would: `click` tries the OS accessibility tree / browser DOM first (AT-SPI2 on Linux, UI Automation on Windows, Accessibility on macOS) for instant, **0-vision-token** clicks that work even with text-only models. If the target isn't found with high confidence (or is ambiguous/visual), it falls back to the vision model (single-pass coordinates/box when supported, or a coarse-to-fine numbered grid). `desktop_actions` batches up to 10 clicks, typing, shortcuts, scrolls, or waits into a single step and reports whether the screen changed. `type_text` types into the focused window, `press_keys` presses shortcuts (`ctrl+t`, `alt+tab`) and `scroll` scrolls. She prefers commands and shortcuts when they exist, since they're faster and more reliable.

Typing never presses Enter by itself. She asks first before Enter, Delete and closing keys (Alt+F4, Ctrl+W, Cmd+Q...), and before clicking anything that looks like sending, buying, deleting, installing, signing out and similar (for both accessibility and vision clicks). **Settings > Control** can make her ask before every action, toggle accessibility-first clicking, or turn mouse and keyboard control off (`[computer]` in `config.toml`). Sending the screen to a cloud provider asks once per session, the same permission as `look_at_screen`. If you typed the command into the HUD, she switches back to your window before typing. Not available under Wayland.

**"This" means the window you're in.** Friday notes which window has the focus, skipping her own HUD, so typing a command into the HUD still refers to the window before it. Its app name and title go with each request, so "close this", "what's this page about" or "save this" have a meaning. Titles can be private (an e-mail subject, a document name) and go to your LLM provider, so you can turn this off in Settings > Interface or with `active_window = false` under `[context]`. Password managers only ever send their name. Linux needs X11 for this (Wayland gives apps no way to ask); on macOS only the app's name is known, not the window title.

**Long tasks.** Each request gets a step budget (**Settings > Models** > "Max steps per request", 8 by default) and an optional **Turn token cap** (`0` = unlimited). A step is one reply from the model with tool calls, so several tools called together count once. Friday is told on every step how many she has left (kept out of the static system prompt so provider prompt caching keeps hitting), so she batches independent work and wraps up in time. If a task still doesn't fit, she says what she has done and what is left, and asks "Shall I continue?". Answer "yes" (by voice you don't need to say "Friday" first) and she carries on from where she stopped with a fresh budget; her earlier steps stay in the conversation, and older large tool outputs are compacted automatically so context stays lean. Any question she asks works the same way: for 8 seconds after she finishes asking, an answer needs no wake word.

**Token efficiency.** By default Friday keeps the system prompt static for provider KV/prompt caching, routes only relevant tools per request (`tool_routing = true`, with `load_tools` to activate any other tool on demand), compacts older large tool outputs while keeping errors verbatim, guards against repeated identical calls, caches repeated `get_weather`/`read_webpage` lookups for 5 minutes, skips unchanged `look_at_screen` frames, compacts MCP tool schemas, reuses persistent vision HTTP clients, and optionally routes simple turns to a cheaper `fast_model` (**Settings > Models**). Live per-turn stats appear right below the HUD transcript and in the logs.

**Other options.** Max steps per request, whether replies are spoken aloud, and both global shortcuts are in Settings. Everything is also a plain setting in `~/.config/friday/config.toml` (`[llm]`, `[ui]`, `[voice]`, `[control]`, `[updates]`, `[mcp]`).

## Safety model

Friday runs commands on your machine. By default it does ordinary work without asking and stops to ask before anything risky.

- **Shell commands run automatically unless they look risky.** Checking versions, creating folders and projects, `git clone`, `git commit`, user-level installs (`pip`, `uv`, `npm`, `cargo`) and reading files just run.
- **Risky commands ask first**, out loud, with the reason, for example "I want to run the command rm -rf build. It deletes files. Okay?". Risky means deleting or overwriting files (`rm`, `>`, `sed -i`, `mv`), admin rights (`sudo`, `pkexec`), uninstalling, stopping programs or services, shutting down, `git push` and destructive git commands, piping a downloaded script into a shell, sending data to another machine (`curl -d`, `scp`), changing permissions, users, disks, firewall or system settings, writing to system folders, and anything touching private keys or passwords. The check covers every part of a chain (`a && b`), pipes and `$(...)`.
- **Choose how cautious it is** in **Settings > Control** > "Ask before running shell commands": only risky ones (default), anything that changes the system (only read-only commands run freely), or every command.
- **Other actions that ask:** replacing an existing file, moving or copying outside your home folder, closing a program, opening a file that runs as a program, moving something to the trash, adding a tool Friday wrote.
- **Never run**, even if you agree: `rm -rf /`, `mkfs`, `dd` onto a disk, fork bombs, recursive `chmod` on `/`, formatting a drive. Closing system processes (the desktop, the display server, `explorer.exe`...) is refused too.
- **The web stays outside.** `read_webpage` only reads public internet addresses, never this computer or your local network (router pages, other devices), even through a redirect. Page content is treated as information, not instructions.
- **Deleting is recoverable.** `trash_path` moves files to the trash.
- **MCP tools ask unless marked harmless.** A tool from an MCP server runs without asking only if the server marks it read-only or non-destructive; you can make a server ask before every tool. See [MCP servers](#mcp-servers).
- **Audit log.** Every tool call and every approval or refusal goes to `~/.local/share/friday/logs/audit.jsonl`.
- **Your screen stays local unless you allow it.** With a cloud provider, the first screen read of each session asks permission. Local providers don't ask.
- **Stop works at any time** (see [Stopping it](#stopping-it)).

What this does not give you: the shell checks are pattern-based, not a sandbox. A command Friday doesn't recognise as risky runs with your full user rights, and so does any command you say yes to. If that worries you, pick "Anything that changes the system" or "Every command" in Settings. Every command, asked or not, is in the audit log.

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
Paste the key again in Settings, under the right provider (a Mistral key won't work for Gemini). Keys are stored in `~/.config/friday/.env`. Gemini reports a wrong key as error 400 rather than 401; Friday recognises that and shows this message too.

**"The language model returned an error (400): ..."**
The text after the colon is the provider's own reason. The full reply is in `friday.log`.

**Gemini: "Function call is missing a thought_signature".**
Fixed. Gemini's thinking models attach a signature to each tool call that has to be sent back with the next request; Friday now does that (and keeps OpenRouter's `reasoning_details` for the same reason).

**Web search finds nothing.**
Search needs no key, but single engines sometimes refuse automated searches. Leave **Settings > Control** > Web search engine on Auto, which tries several. If you pick one engine, Friday still falls back to Auto when it returns nothing.

**Friday starts but says it has no language model.**
No API key is set for the chosen provider. Friday opens Settings automatically. Add the key and press Save. No restart is needed.

**Friday seems stuck.**
Press `Ctrl+Shift+F12` or type "stop". That cancels a slow model request at once, cuts off speech and denies any pending question. Friday also recovers by itself from the usual causes:

- A speaker that stops accepting audio: after 4 seconds Friday stops talking, says so in the HUD, and keeps listening.
- A microphone that stops sending audio: after 5 seconds it says so and reopens the microphone, retrying with a growing delay.
- A shell command that leaves a program running (`firefox &`): Friday no longer waits for that program to close.
- A yes/no question: you can type the answer as well as say it. With no answer, it counts as "no" after 20 seconds.

If it is still stuck, run `kill -USR1 $(pgrep -f "friday")` on Linux or macOS. That writes what every part of Friday is doing to `friday.log` without stopping it, so you can attach it to a bug report. Ctrl+C and closing from the HUD menu now quit at once.

**Something broke and I want details.**
The HUD banner gives a short reason. The full traceback is in `~/.local/share/friday/logs/friday.log`. Errors are also printed to the terminal if you started Friday from one.

**Friday doesn't react to "Friday".**
- Check the mic works: `arecord -d 3 test.wav && aplay test.wav`.
- Make sure the right input is the system default (`pavucontrol` or your sound settings).
- Speak after the HUD says `Say "Friday" to wake me.` The first half-minute is model loading.
- Whisper sometimes mishears the name. Run `uv run friday --text` first to confirm the rest works, then add what it hears (for example `fry day`) as an extra wake word in Settings > Voice.
- In a noisy room, the one-second noise calibration at startup can set the threshold too high. Restart Friday in a quiet moment.

**No sound from Friday.**
Check your default output device, and that `--mute` isn't set. The voice downloads on first use into the data folder (`models/piper/`). If you are offline the first time, connect once and ask again.

**"[hotkey] unavailable" at startup.**
The global hotkey needs X11. You can still stop Friday by voice or by right-clicking the HUD.

**The HUD doesn't appear.**
Run `uv run friday --demo` to test it alone. Errors loading it are printed to the terminal. On Wayland, the always-on-top overlay is not reliable. Use an X11 session, or `--no-overlay`.

**"Error: no vision model is configured."**
Set the vision model for your provider in Settings. For Ollama, run `ollama pull moondream` first.

**It does the wrong thing, or picks the wrong tool.**
Say "no, I meant ..." so it learns. If a small local model keeps failing, try a cloud model.

**A message about unauthenticated requests to the HF Hub.**
Harmless. It appears when downloading the speech model without a Hugging Face token.

**Reset everything.** Delete `~/.local/share/friday/memory/friday.db` to clear memory and skills. Delete `~/.local/share/friday/logs/` to clear the logs. To remove tools Friday created, delete the `.py` files in `~/.local/share/friday/tools/`. To start over completely, delete `~/.config/friday` and `~/.local/share/friday` (this also deletes the downloaded voice, so run your setup script again, or just start Friday and it downloads them).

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

- Run the tests with `uv run pytest`.
- History is one commit per feature. Tools Friday creates are committed to their own repo in `~/.local/share/friday/tools/`, not this one.

## Releasing

The git tag is the version. First write that version's notes in `release_notes/vX.Y.Z.md` and list it in [`release_notes.md`](release_notes.md); the release page shows them, and a tag without notes is refused before anything is built. Then push a tag like `v1.2.3` and GitHub Actions builds every installer and publishes a GitHub Release with them:

```bash
git tag v1.2.3
git push origin v1.2.3
```

- `v1.2.3` becomes version `1.2.3` everywhere: `friday --version`, the `.deb` and `.rpm`, the Windows installer and the `.dmg`.
- A tag with a suffix, such as `v1.2.3-rc.1`, is published as a **pre-release** (and becomes `1.2.3~rc.1` in the `.deb`/`.rpm`).
- Tags that aren't `vMAJOR.MINOR.PATCH[-suffix]` are rejected before anything is built.
- Each build runs the packaged app's `--selftest` before it is packaged, so a broken bundle fails the release instead of shipping.
- To build everything without publishing, use Actions > Release > **Run workflow** and enter a version. The files appear as downloadable artifacts.
- `.github/workflows/ci.yml` runs the tests on Linux, Windows and macOS for every pull request (also from forks, with read-only access). Pushes to `main` do not run it. You can start it by hand from the Actions tab.

To build on your own machine:

```bash
uv sync --group build
uv run pyinstaller packaging/friday.spec --noconfirm        # -> dist/Friday (or dist/Friday.app)
dist/Friday/Friday --selftest
```

The Linux packages come from `packaging/linux/nfpm.yaml` ([nfpm](https://nfpm.goreleaser.com)), the Windows installer from `packaging/windows/friday.iss` ([Inno Setup](https://jrsoftware.org/isinfo.php)). The release has no license file yet. Add a `LICENSE` and a `license:` line in `nfpm.yaml` before distributing widely.

## Project layout

```
pyproject.toml, uv.lock     dependencies
scripts/linux|macos|windows/  setup, run and autostart scripts for each system

friday/cli.py               entry point (python -m friday)
friday/autostart.py         start-at-login for Linux, macOS and Windows
friday/selftest.py          `friday --selftest`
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
  brain.py                  agent loop: cache-safe prefix, compaction, guards, routing, token cap
  tool_router.py            dynamic core + top-K tool selection (load_tools fallback)
  model_router.py           fast/strong model tier routing and mid-turn escalation
  usage.py                  token, prompt-cache, latency, vision and a11y telemetry
  a11y.py                   cross-platform accessibility tree / DOM element lookup
  streaming.py              streamed replies, split into sentences to speak
  tools.py                  tool registry
  commands.py               "stop" and similar control phrases
  prompt.py                 static built-in system prompt + dynamic time note
  personality.py            personality presets, humour, reply length, greetings
  voice_input.py            mic, wake word, speech-to-text
  voice_output.py           text-to-speech
  permissions.py            risk rules, spoken confirmations, audit log
  memory.py                 facts, past requests, ratings (SQLite)
  feedback.py               detects praise and complaints
  skills.py                 saved tool sequences
  vision.py                 screen capture, thumbnail diffing, screen cache and client reuse
  hotkey.py                 global stop hotkey
  mcp_client.py             MCP servers: connects them and registers their tools
  updates.py                checks GitHub Releases for a newer version
friday/tools/
  builtin.py                system, file and app tools
  memory_tools.py           remember / recall / forget
  skill_tools.py            save / run skills
  screen_tools.py           screenshots and screen reading
  selfext.py                create / remove tools
  sandbox_runner.py         runs generated tools in isolation
friday/overlay/             PySide6 + QML HUD (Hud.qml, Reactor.qml, SettingsWindow.qml)
tests/                      pytest suite (runs in CI on all three systems)
packaging/                  PyInstaller spec, icon, Linux (nfpm), Windows (Inno Setup) files
.github/workflows/          ci.yml (tests), release.yml (builds and publishes on a tag)
release_notes.md            index of all versions
release_notes/              one notes file per version, shown on its GitHub Release
```

## Known limits

- **Linux packages need a recent system** (glibc 2.39+: Ubuntu 24.04, Mint 22, Debian 13, Fedora 40 or newer). On older ones such as Ubuntu 22.04 or Debian 12, run from source.
- **Linux needs X11.** The global shortcuts and the always-on-top overlay depend on it. Wayland is not supported.
- **Windows and macOS builds are new.** The code runs there and the test suite runs on both in CI, but the author has only run Friday on Linux. Expect rough edges, especially the volume control on Windows and the microphone/accessibility permissions on macOS. Please report them.
- **Packaged builds have a smaller tool toolbox.** Tools Friday writes for itself can use Python's standard library and the libraries bundled with the app (numpy, Pillow, psutil, mss...), but not packages you install separately. Running from source has no such limit.
- **Tool isolation is weaker on Windows.** Generated tools still run in a separate process with a timeout, but Windows has no CPU or memory limits for them (Linux and macOS do).
- **Interrupting by voice needs a little care.** While Friday talks, the mic listens only for her name, "stop" and yes/no answers, and has to hear you clearly above her own voice from the speakers (she ignores what matches her own words). With loud speakers and no headphones she may miss you; speak a little louder, or turn it off in Settings > Listening and use the hotkey.
- **English voices.** The default voice is English. Other languages work for listening if you pick a multilingual speech model.
- **Wake word matching.** Sounds that aren't speech (music, the TV's background noise, a fan, a clap) are dropped by a small voice detector in about 10 ms. Speech is transcribed to check whether it starts with "Friday", which takes about 0.6 s of CPU per sentence with `base.en`, so a room where people talk a lot keeps the CPU busier. A dedicated wake-word model would be lighter, but none exists for "Friday" yet (openWakeWord would need a custom-trained model).
- **Search is keyword-based.** Memory lookup matches words, not meaning. "Browser" will not find a fact that only says "Firefox".
- **Shell safety is rule-based.** See [Safety model](#safety-model).
- **Quality depends on the LLM.** Small local models are weak at tool calling and at writing new tools.

## License

Friday is free software under the [GNU General Public License v3.0 or later](LICENSE): you can use, study, share
and change it. If you distribute it, changed or not, it has to stay under the same licence and come with its source
code. There is no warranty. `friday --version` and the Settings window show this notice.

Why the GPL: the installers include Piper (`piper-tts`), `phonemizer` and espeak-ng, which are GPL-3.0-or-later,
so the app as distributed has to be GPL-compatible.

Other parts bundled in the installers keep their own licences: Qt and PySide6 (LGPL-3.0), pynput (LGPL-3.0),
faster-whisper, CTranslate2, ONNX Runtime, sounddevice, kokoro-onnx, mss, ddgs, tomlkit and platformdirs (MIT),
the OpenAI SDK (Apache-2.0), psutil and Send2Trash (BSD-3-Clause). The models Friday downloads on first run have
their own licences too: Kokoro-82M is Apache-2.0, and each Piper voice lists its licence in its model card on
[Hugging Face](https://huggingface.co/rhasspy/piper-voices). The source code for every release is the tagged
commit, which GitHub attaches to each release.

