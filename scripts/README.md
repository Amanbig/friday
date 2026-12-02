# Scripts

Setup, start and start-at-login scripts for running Friday from a source checkout, one folder per system.
You need [uv](https://docs.astral.sh/uv/) first; the setup script tells you how to install it if it's missing.

| | Linux | macOS | Windows |
|---|---|---|---|
| Set up (packages + models) | `linux/setup.sh` | `macos/setup.sh` | `windows/setup.bat` (double-click) or `windows/setup.ps1` |
| Start | `linux/run.sh` | `macos/run.sh` | `windows/run.bat` (no console) or `windows/run.ps1` |
| Start at login | `linux/autostart.sh` | `macos/autostart.sh` | `windows/autostart.ps1` |

- Setup is safe to re-run. `--no-models` (`-NoModels` on Windows) skips the model download; Friday then
  downloads the models the first time it needs them.
- The run scripts pass their arguments to Friday: `run.sh --text`, `run.ps1 --mute`, and so on.
- `autostart` takes `--remove` (`-Remove` on Windows) to undo. It does the same as Settings > Interface >
  "Start Friday when I log in".
- Linux also needs PortAudio (`sudo apt install libportaudio2`, or `portaudio` with dnf/pacman/zypper); setup
  checks for it. macOS and Windows need nothing extra.

The scripts run from any folder; they find the project themselves. CI runs each system's setup and run scripts
on real Linux, macOS and Windows machines for every pull request.
