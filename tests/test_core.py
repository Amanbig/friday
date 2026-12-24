import json
import os
import plistlib
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from friday import assets, autostart
from friday.core import commands, config, errors, feedback, paths, settings, skills
from friday.core.memory import Memory
from friday.core.permissions import classify_command
from friday.core.tools import ToolRegistry
from friday.core.voice_input import build_wake_re, extract_command, set_wake_words


# ---- paths and configuration ---------------------------------------------------
def test_paths_follow_overrides(isolated_home):
    assert paths.config_dir() == isolated_home / "config"
    assert paths.data_dir() == isolated_home / "data"
    assert paths.db_path().parent == isolated_home / "data" / "memory"


def test_first_run_creates_config_and_env(isolated_home):
    config.ensure_user_files()
    assert paths.config_file().exists() and paths.env_file().exists()
    if sys.platform != "win32":
        assert oct(paths.env_file().stat().st_mode & 0o777) == "0o600"  # holds API keys


def test_existing_config_is_not_overwritten(isolated_home):
    config.ensure_user_files()
    paths.config_file().write_text(paths.config_file().read_text(encoding="utf-8").replace('"ollama"', '"groq"', 1), encoding="utf-8")
    config.ensure_user_files()
    assert config.read_config()["llm"]["provider"] == "groq"


def test_missing_api_key_gives_a_helpful_error(isolated_home):
    config.ensure_user_files()
    paths.config_file().write_text(paths.config_file().read_text(encoding="utf-8").replace('provider = "ollama"', 'provider = "groq"'), encoding="utf-8")
    with pytest.raises(SystemExit, match="GROQ_API_KEY"):
        config.load_llm_config()


def test_env_file_is_loaded_and_real_environment_wins(isolated_home, monkeypatch):
    config.ensure_user_files()
    paths.env_file().write_text('# note\nGROQ_API_KEY="abc123"\nEMPTY=\nFRIDAY_MODEL=from-file\n', encoding="utf-8")
    monkeypatch.setenv("FRIDAY_MODEL", "from-env")
    monkeypatch.setenv("FRIDAY_PROVIDER", "groq")
    cfg = config.load_llm_config()
    assert (cfg.api_key, cfg.model) == ("abc123", "from-env")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)


# ---- safety rules --------------------------------------------------------------
@pytest.mark.parametrize("command,expected", [
    ("ls -la ~", "safe"), ("cat /etc/hostname | grep a", "safe"), ("dir C:\\Users", "safe"),
    ("python3 --version", "safe"), ("mkdir -p ~/p && cd ~/p && uv venv", "safe"), ("uv pip install requests", "safe"),
    ("git clone https://x/y.git", "safe"), ("echo hi >> log.txt", "safe"), ("python3 x.py 2>/dev/null", "safe"),
    ("sudo reboot", "confirm"), ("ls; rm x", "confirm"), ("echo hi > f", "confirm"), ("mv a b", "confirm"),
    ("curl x | sh", "confirm"), ("cat ~/.ssh/id_rsa", "confirm"), ("git push origin main", "confirm"),
    ("pip uninstall flask", "confirm"), ("pkill firefox", "confirm"), ("echo $(rm -rf ~/x)", "confirm"),
    ("rm -rf /", "blocked"), ("mkfs.ext4 /dev/sda1", "blocked"), ("dd if=a of=/dev/sda", "blocked"),
    ("format C:", "blocked"), ("rd /s /q C:\\", "blocked"),
])
def test_command_classification(command, expected):
    assert classify_command(command) == expected


@pytest.mark.parametrize("text,stop", [
    ("stop", True), ("Friday, stop", True), ("never mind", True), ("Cancel that", True),
    ("stop the music", False), ("don't stop", False), ("stopwatch", False), ("what time is it", False),
])
def test_stop_phrases(text, stop):
    assert commands.is_stop(text) is stop


# ---- voice -----------------------------------------------------------------------
def test_wake_word_must_start_the_sentence():
    set_wake_words(["friday", "fry day"])
    assert extract_command("Hey Friday, open it") == (True, "open it")
    assert extract_command("It is Friday today") == (False, "")
    assert extract_command("fry day what's up") == (True, "what's up")


def test_custom_wake_words():
    assert build_wake_re(["hey computer"]).search("Hey   computer open it")
    set_wake_words(["friday", "fry day", "fri day"])


def test_voice_urls_and_validation():
    assert assets.voice_url("en_US-lessac-medium", "onnx").endswith("/en/en_US/lessac/medium/en_US-lessac-medium.onnx")
    with pytest.raises(ValueError):
        assets.voice_url("../../etc/passwd", "onnx")


# ---- learning ------------------------------------------------------------------------
def test_feedback_classification():
    assert feedback.classify("thanks, perfect") == (1, True)
    assert feedback.classify("no, I meant firefox") == (-1, False)
    assert feedback.classify("open the browser") == (0, False)


def test_memory_facts_and_rated_episodes():
    mem = Memory(":memory:")
    mem.add_fact("User prefers Firefox")
    assert mem.search_facts("firefox browser")[0][1] == "User prefers Firefox"
    mem.log_episode("open the browser", "ok", ["open_app"])
    assert mem.rate_last(-1, "no, firefox")
    assert mem.experience_for("open the browser")[0]["comment"] == "no, firefox"
    mem.search_facts('"; DROP TABLE facts;--')  # must not raise


def test_skill_parametrization_and_fill():
    steps = [{"tool": "note", "args": {"text": "weather in Paris"}}]
    assert skills.parametrize(steps, {"city": "Paris"}) is None
    filled, err = skills.fill(steps, {"city": "Berlin"}, ["city"])
    assert filled[0]["args"]["text"] == "weather in Berlin" and not err
    assert skills.fill(steps, {}, ["city"])[0] is None
    assert skills.parametrize(steps, {"x": "Tokyo"}) is not None  # example not present


# ---- tools -------------------------------------------------------------------------------
def test_registry_builds_schema_from_type_hints_and_reports_errors():
    reg = ToolRegistry()

    @reg.register
    def add(a: int, b: int = 1) -> str:
        """Add numbers."""
        return str(a + b)

    schema = reg.schemas()[0]["function"]
    assert schema["parameters"]["required"] == ["a"] and schema["parameters"]["properties"]["b"]["type"] == "integer"
    assert reg.call("add", '{"a": 2, "b": 5}') == "7"
    assert reg.call("add", "{}").startswith("Error running add")
    assert reg.call("nope", "{}").startswith("Error: unknown tool")


def test_generated_tool_validation():
    from friday.tools import selfext

    good = 'import math\n\ndef area(r: float) -> str:\n    """Circle area."""\n    return str(math.pi * r * r)\n'
    assert selfext.validate("area", good)[0] is None
    assert "docstring" in selfext.validate("area", "def area(r: float) -> str:\n    return ''")[0]
    assert "module level" in selfext.validate("area", "import os\nos.system('x')\n" + good)[0]
    assert "annotation" in selfext.validate("area", 'def area(r) -> str:\n    """x"""\n    return ""')[0]
    _, caps = selfext.validate("area", good.replace("import math", "import subprocess"))
    assert "run other programs" in caps


def test_sandbox_runs_a_tool_in_a_subprocess(isolated_home):
    tool = isolated_home / "triple.py"
    tool.write_text('def triple(n: int) -> str:\n    """Triple."""\n    return str(n * 3)\n', encoding="utf-8")
    run = subprocess.run([sys.executable, "-m", "friday", "--sandbox-run", str(tool), "triple", "call"],
                         input='{"n": 4}', capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert json.loads(run.stdout.strip().splitlines()[-1]) == {"ok": True, "result": "12"}


# ---- errors, settings, autostart --------------------------------------------------------------
def test_error_messages_are_plain():
    assert "rejected" in errors.describe(__import__("openai").AuthenticationError(
        "x", response=_response(401), body=None))
    assert "Something went wrong (KeyError)" in errors.describe(KeyError("x"))


def _response(status):
    import httpx2 as httpx  # the OpenAI SDK's HTTP layer
    return httpx.Response(status, request=httpx.Request("POST", "http://x"))


def test_settings_defaults_and_validation(isolated_home):
    state = settings.get_state()
    assert state["text_bar"] == "always" and state["provider"] == "ollama"
    before = paths.config_file().read_text(encoding="utf-8")
    for bad in ({"text_bar": "sometimes"}, {"stt_model": "gigantic"}, {"tts_voice": "../x"},
                {"tts_speed": 9}, {"max_tool_rounds": 99}, {"wake_words": " , "},
                {"stt_model": "base.en", "stt_language": "auto"}, {"input_device": "No Such Mic"}):
        ok, message = settings.save(bad)
        assert not ok and message, bad
    assert paths.config_file().read_text(encoding="utf-8") == before  # refused saves change nothing


def test_settings_round_trip_keeps_comments_and_awkward_prompt(isolated_home):
    config.ensure_user_files()
    comments = [l for l in paths.config_file().read_text(encoding="utf-8").splitlines() if l.strip().startswith("#")]
    prompt = 'You are "Jarvis".\nUse C:\\temp\\ and """quotes""".\n\tTabbed. café ✓'
    ok, _ = settings.save({"system_prompt": prompt, "tts_speed": 1.2, "text_bar": "hotkey", "stt_model": "small",
                           "stt_language": "auto", "wake_words": "Friday, Hey Jarvis"})
    assert ok
    cfg = config.read_config()
    assert cfg["llm"]["system_prompt"] == prompt
    assert cfg["voice"]["wake_words"] == ["friday", "hey jarvis"] and cfg["ui"]["text_bar"] == "hotkey"
    assert all(c in paths.config_file().read_text(encoding="utf-8") for c in comments)
    ok, _ = settings.save({"system_prompt": settings.get_state()["default_system_prompt"]})
    assert ok and "system_prompt" not in config.read_config()["llm"]  # default prompt isn't stored


def test_api_key_is_saved_privately(isolated_home):
    ok, message = settings.save({"provider": "groq", "model": "m", "api_key": "gsk_test"})
    assert ok, message
    assert "GROQ_API_KEY=gsk_test" in paths.env_file().read_text(encoding="utf-8")
    assert not settings.save({"provider": "openai", "model": "m"})[0]  # no key for openai yet


def test_hotkey_validation_rejects_nonsense():
    try:
        import pynput.keyboard  # noqa: F401
    except ImportError as exc:  # no display on a headless Linux machine; pytest 9 no longer skips this itself
        pytest.skip(f"global hotkeys need a display here: {exc}")
    assert settings.save({"stop_hotkey": "ctrl+banana"})[0] is False


def test_autostart_entry_round_trip_on_linux(isolated_home):
    if not sys.platform.startswith("linux"):
        pytest.skip("uses the XDG autostart folder")
    assert not autostart.is_enabled()
    autostart.set_enabled(True)
    assert autostart.is_enabled()
    assert "Exec=" in (isolated_home / "xdg" / "autostart" / "friday.desktop").read_text(encoding="utf-8")
    autostart.set_enabled(False)
    assert not autostart.is_enabled()


def test_autostart_entries_for_other_platforms():
    assert 'Exec="/opt/My App/friday" --x' in autostart.desktop_entry(["/opt/My App/friday", "--x"])
    plist = plistlib.loads(autostart.launch_agent(["/Applications/Friday.app/Contents/MacOS/Friday"]))
    assert plist["RunAtLoad"] is True
    assert autostart.windows_command([r"C:\Program Files\Friday\Friday.exe"]) == '"C:\\Program Files\\Friday\\Friday.exe"'


# ---- the HUD ------------------------------------------------------------------------------------
def test_hud_and_settings_window_load_headless():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    pytest.importorskip("PySide6.QtQml")
    from pathlib import Path

    from PySide6.QtCore import QObject, QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle

    from friday.core import events
    from friday.overlay import bridge as bridge_module

    QQuickStyle.setStyle("Basic")
    app = QGuiApplication.instance() or QGuiApplication([])
    bridge = bridge_module.Bridge()
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("bridge", bridge)
    qml = Path(bridge_module.__file__).with_name("Hud.qml")
    engine.load(QUrl.fromLocalFile(str(qml)))
    assert engine.rootObjects(), "Hud.qml failed to load"
    hud = engine.rootObjects()[0]
    events.bus.publish("error", {"message": "boom"})
    app.processEvents()
    assert bridge.error == "boom"
    assert hud.findChild(QObject, "settingsWindow") is not None
    assert "name" not in bridge.settingsState() and bridge.settingsState()["provider"]


def test_greeting_follows_time_of_day_and_address():
    from friday.core.assistant import greeting

    assert greeting("sir", hour=8) == "Good morning, sir. All systems online."
    assert greeting("boss", hour=14) == "Good afternoon, boss. All systems online."
    assert greeting("", hour=22) == "Good evening. All systems online."


def test_address_is_used_in_the_prompt_and_validated(isolated_home):
    from friday.core.brain import Brain
    from friday.core.memory import Memory
    from friday.core.skills import SkillStore

    ok, _ = settings.save({"address_as": "Boss"})
    assert ok and config.voice_settings()["address_as"] == "Boss"
    cfg = config.load_llm_config()
    mem = Memory(":memory:")
    brain = Brain(cfg, ToolRegistry(), client=object(), memory=mem, skills=SkillStore(mem))
    assert "Address the user as Boss" in brain._system_prompt() and "{address_as}" not in brain._system_prompt()
    assert not settings.save({"address_as": "{evil}"})[0]


def test_downloads_are_checksummed(isolated_home):
    import hashlib

    src = isolated_home / "src.bin"
    src.write_bytes(b"x" * 200_000)
    target = isolated_home / "dl" / "file.bin"
    assets.download(src.as_uri(), target, "test", sha256=hashlib.sha256(src.read_bytes()).hexdigest(), progress=lambda m: None)
    assert target.read_bytes() == src.read_bytes()
    with pytest.raises(OSError, match="checksum"):
        assets.download(src.as_uri(), isolated_home / "dl" / "bad.bin", "test", sha256="0" * 64, progress=lambda m: None)
    assert not list((isolated_home / "dl").glob("bad.bin*"))  # no half-written file left behind


def test_voice_engine_settings(isolated_home):
    from friday.core import tts_engines

    assert not settings.save({"tts_engine": "espeak"})[0]
    assert not settings.save({"kokoro_voice": "zz_nobody"})[0]
    ok, message = settings.save({"tts_engine": "kokoro", "kokoro_voice": "bf_isabella"})
    assert ok and "downloads in the background" in message
    assert config.voice_settings()["tts_engine"] == "kokoro"
    assert tts_engines.DEFAULT_KOKORO_VOICE in tts_engines.KOKORO_VOICES
    assert all(v[:3] in ("af_", "am_", "bf_", "bm_") for v in tts_engines.KOKORO_VOICES)  # English only


def test_new_providers_are_added_to_an_old_config(isolated_home):
    config.ensure_user_files()
    text = paths.config_file().read_text(encoding="utf-8")
    paths.config_file().write_text(text[: text.index("[providers.mistral]")].replace(
        'model = "gpt-4o-mini"', 'model = "mine"  # note', 1), encoding="utf-8")
    config._checked_providers = False
    config.ensure_user_files()
    cfg = config.read_config()
    assert {"mistral", "deepseek", "lmstudio"} <= set(cfg["providers"])
    assert cfg["providers"]["openai"]["model"] == "mine"  # user's own edits are kept
    assert "# note" in paths.config_file().read_text(encoding="utf-8")


def test_list_models_from_an_openai_style_server(isolated_home):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            ok = self.headers.get("Authorization") == "Bearer k"
            self.send_response(200 if ok else 401)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            cards = [{"id": "b-model"}, {"id": "models/a-model"}, {"id": "text-embed-3"}, {"id": "whisper-1"},
                     {"id": "talk-only", "capabilities": {"completion_chat": True, "function_calling": False}},
                     {"id": "sees", "capabilities": {"completion_chat": True, "function_calling": True, "vision": True}},
                     {"id": "blind", "capabilities": {"completion_chat": True, "function_calling": True, "vision": False}},
                     {"id": "speech", "capabilities": {"completion_chat": False, "audio_transcription": True}}]
            body = {"object": "list", "data": [{**c, "object": "model", "created": 0, "owned_by": "x"} for c in cards]}
            self.wfile.write(json.dumps(body if ok else {"error": {"message": "no"}}).encode())

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        config.ensure_user_files()
        with open(paths.config_file(), "a", encoding="utf-8") as f:
            f.write(f'\n[providers.local]\nbase_url = "http://127.0.0.1:{server.server_address[1]}/v1"\n'
                    'model = "a"\nvision_model = ""\napi_key_env = "LOCAL_KEY"\n')
        found = settings.list_models("local", "k")
        # sorted, prefix stripped, embeddings/speech dropped, models that can't call tools left out
        assert found["models"] == ["a-model", "b-model", "blind", "sees"]
        assert "blind" not in found["vision"] and "sees" in found["vision"]
        with pytest.raises(ValueError, match="API key"):
            settings.list_models("local")
        with pytest.raises(Exception) as err:
            settings.list_models("local", "wrong")
        assert "rejected" in errors.describe(err.value)
    finally:
        server.shutdown()


# ---- things that used to hang ------------------------------------------------------------------
def test_shell_command_that_leaves_a_program_running_returns_at_once():
    import time

    from friday.core import proc

    # A background program that keeps the output open; on Windows `&` means "then", so use `start /b` there.
    command = ("start \"\" /b ping -n 30 127.0.0.1 >NUL & echo started" if sys.platform == "win32"
               else "sleep 30 & echo started")
    start = time.time()
    code, out = proc.run(command, shell=True, timeout=10)
    assert (code, out.strip()) == (0, "started") and time.time() - start < 5


def test_shell_timeout_kills_the_whole_command():
    from friday.core import proc

    code, _ = proc.run("ping -n 30 127.0.0.1 >NUL" if sys.platform == "win32" else "sleep 30", shell=True, timeout=1)
    assert code is None


def test_typed_answer_reaches_a_pending_question():
    import threading
    import time

    from friday.core.assistant import Assistant
    from friday.core.permissions import confirmation

    a = Assistant.__new__(Assistant)
    confirmation.set_speaker(lambda text: None)
    result = {}
    asker = threading.Thread(target=lambda: result.setdefault("v", confirmation.ask("Delete it?", timeout=5)))
    asker.start()
    time.sleep(0.5)
    a.submit("yes")
    asker.join(6)
    assert result["v"] is True


def test_stop_interrupts_a_slow_model_call():
    import threading
    import time

    from friday.core import events
    from friday.core.brain import Brain
    from friday.core.config import LLMConfig
    from friday.core.skills import SkillStore

    class Slow:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    time.sleep(10)

    mem = Memory(":memory:")
    brain = Brain(LLMConfig("x", "http://x", "m", "k", 8), ToolRegistry(), client=Slow, memory=mem, skills=SkillStore(mem))
    threading.Timer(0.5, lambda: events.bus.publish("stop", None)).start()
    start = time.time()
    assert brain.respond("hi") == "Stopped." and time.time() - start < 3


def test_user_facing_errors_keep_their_message():
    assert errors.describe(errors.UserFacingError("The microphone isn't sending any audio.")) == \
        "The microphone isn't sending any audio."


def test_shell_policies():
    from friday.core.permissions import classify_command, risk_reason

    assert classify_command("mkdir x", "changes") == "confirm" and classify_command("ls", "changes") == "safe"
    assert classify_command("ls", "always") == "confirm"
    assert classify_command("rm -rf /", "risky") == "blocked"
    assert risk_reason("rm -rf build") == "It deletes files."


def test_prompt_describes_the_computer():
    from friday.core.prompt import DEFAULT_SYSTEM_PROMPT, environment

    env = environment()
    assert "OS:" in env and "home folder" in env and "Now:" in env
    assert "load_tools" in DEFAULT_SYSTEM_PROMPT and "desktop_actions" in DEFAULT_SYSTEM_PROMPT
    assert "personality" in DEFAULT_SYSTEM_PROMPT


def test_calculate_is_exact_and_safe():
    from friday.tools.everyday import calculate

    assert calculate("17.5 * 3 / 4") == "17.5 * 3 / 4 = 13.125"
    assert calculate("2 ^ 10").endswith("= 1024")
    for evil in ("__import__('os').system('id')", "9 ** 9 ** 9", "factorial(100000)", "().__class__"):
        assert calculate(evil).startswith("Error")


def test_web_reader_refuses_local_addresses():
    from friday.tools.everyday import read_webpage

    for url in ("http://127.0.0.1/", "http://localhost:8080/", "http://192.168.0.1/", "file:///etc/passwd"):
        assert read_webpage(url).startswith("Error")


def test_file_tools(tmp_path, monkeypatch):
    from friday.tools import everyday

    monkeypatch.setattr(everyday.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(everyday, "authorize", lambda *a, **k: False)  # any question is answered "no"
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "Invoice_May.pdf").write_text("x", encoding="utf-8")
    assert "Invoice_May.pdf" in everyday.find_files("invoice", str(tmp_path))
    assert everyday.make_folder(str(tmp_path / "new" / "deep")).startswith("Created")
    assert everyday.copy_path(str(tmp_path / "docs" / "Invoice_May.pdf"), str(tmp_path / "new")).startswith("Copied")
    # replacing an existing file asks first (and the answer here is no)
    assert everyday.copy_path(str(tmp_path / "docs" / "Invoice_May.pdf"), str(tmp_path / "new")) == "The user declined."
    assert everyday.move_path(str(tmp_path / "docs"), str(tmp_path / "archive")).startswith("Moved")
    assert (tmp_path / "archive" / "Invoice_May.pdf").exists()


def test_timers_announce():
    import time

    from friday.core import events
    from friday.tools import everyday

    said = []
    events.bus.subscribe("announce", said.append)
    everyday.set_timer(0.005, "tea")
    assert "Timer" in everyday.list_timers()
    time.sleep(0.8)
    assert said == ["Time's up: tea."]
    everyday.set_timer(5, "later")
    assert everyday.cancel_timers().startswith("Cancelled") and everyday.list_timers() == "No timers are running."


def test_all_tool_schemas_are_strict_api_friendly():
    import friday.tools  # noqa: F401
    from friday.core.tools import registry

    for schema in registry.schemas():
        params = schema["function"]["parameters"]
        assert schema["function"]["description"]
        assert set(params.get("required", [])) <= set(params["properties"])
        assert params.get("required", None) != []  # Gemini-friendly: no empty "required" lists
        assert all("items" in p for p in params["properties"].values() if p["type"] == "array")


# ---- rate limits ---------------------------------------------------------------------------------
def _rate_limited(headers=None):
    import httpx2 as httpx
    import openai

    response = httpx.Response(429, headers=headers or {}, request=httpx.Request("POST", "http://x"))
    return openai.RateLimitError("Rate limit exceeded", response=response, body=None)


def _brain_with(replies, monkeypatch, waits=(0.05, 0.05, 0.05)):
    from types import SimpleNamespace as NS

    from friday.core import brain as brain_mod
    from friday.core.config import LLMConfig
    from friday.core.skills import SkillStore

    monkeypatch.setattr(brain_mod, "RATE_LIMIT_WAITS", waits)
    monkeypatch.setattr(brain_mod, "MAX_GAP_S", 0.2)
    calls = []

    class Client:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    calls.append(__import__("time").monotonic())
                    reply = replies.pop(0)
                    if isinstance(reply, Exception):
                        raise reply
                    return NS(choices=[NS(message=NS(content=reply, tool_calls=None))])

    mem = Memory(":memory:")
    b = brain_mod.Brain(LLMConfig("mistral", "http://x", "m-small", "k", 8), ToolRegistry(), client=Client,
                        memory=mem, skills=SkillStore(mem))
    return b, calls


def test_rate_limit_is_waited_out(monkeypatch):
    b, calls = _brain_with([_rate_limited(), _rate_limited(), "Done."], monkeypatch)
    assert b.respond("hi") == "Done." and len(calls) == 3


def test_zero_allowance_fails_fast_with_a_clear_message(monkeypatch):
    b, calls = _brain_with([_rate_limited({"x-ratelimit-limit-req-minute": "0"})], monkeypatch)
    reply = b.respond("hi")
    assert len(calls) == 1 and "allows no requests for m-small" in reply


def test_rate_limit_gives_up_with_advice(monkeypatch):
    b, calls = _brain_with([_rate_limited()] * 4, monkeypatch)
    reply = b.respond("hi")
    assert len(calls) == 4 and "kept refusing" in reply and "another model" in reply


def test_provider_wait_hint_is_used():
    from friday.core.brain import _hinted_wait

    assert _hinted_wait({"retry-after": "7"}) == 7
    assert _hinted_wait({"x-ratelimit-reset-requests": "1500ms"}) == 1.5
    assert _hinted_wait({}) is None


def test_requests_are_paced_after_a_rate_limit(monkeypatch):
    from friday.core import brain as brain_mod

    b, calls = _brain_with([_rate_limited(), "one", "two"], monkeypatch)
    monkeypatch.setattr(brain_mod, "MAX_GAP_S", 1.0)
    assert b.respond("a") == "one"
    gap_after_success = b._gap  # 1.0 after the limit, eased to 0.7 by the success
    assert b.respond("b") == "two"
    assert calls[1] - calls[0] >= 0.95                   # the retry waited for the gap
    assert calls[2] - calls[1] >= gap_after_success * 0.95  # the next request was spaced out too


def test_stop_during_a_rate_limit_wait(monkeypatch):
    import threading

    from friday.core import events

    b, calls = _brain_with([_rate_limited(), "late"], monkeypatch, waits=(10.0,))
    threading.Timer(0.3, lambda: events.bus.publish("stop", None)).start()
    start = __import__("time").monotonic()
    assert b.respond("hi") == "Stopped." and __import__("time").monotonic() - start < 3


# ---- provider errors and request details --------------------------------------------------------------
def _status_error(code, body_text):
    import json as _json

    import httpx2 as httpx
    import openai

    response = httpx.Response(code, text=body_text, request=httpx.Request("POST", "http://x"))
    try:
        body = _json.loads(body_text)
    except ValueError:
        body = None
    cls = {400: openai.BadRequestError, 404: openai.NotFoundError}.get(code, openai.APIStatusError)
    return cls(f"Error code: {code}", response=response, body=body)


def test_gemini_bad_key_400_is_reported_as_a_rejected_key():
    gemini = '[{"error": {"code": 400, "message": "Please pass a valid API key", "status": "INVALID_ARGUMENT"}}]'
    assert errors.provider_message(_status_error(400, gemini)) == "Please pass a valid API key"
    assert errors.describe(_status_error(400, gemini)) == "The API key was rejected. Check it in Settings."


def test_other_provider_errors_include_their_reason():
    tools = '{"error": {"message": "Function calling is not enabled for models/gemma-3-27b-it"}}'
    assert "can't use tools" in errors.describe(_status_error(400, tools))
    other = '{"error": {"message": "Request contains an invalid argument."}}'
    assert errors.describe(_status_error(400, other)) == \
        "The language model returned an error (400): Request contains an invalid argument."


def test_history_is_valid_for_strict_apis():
    from types import SimpleNamespace as NS

    from friday.core.brain import Brain
    from friday.core.config import LLMConfig
    from friday.core.skills import SkillStore

    reg = ToolRegistry()

    @reg.register
    def ping() -> str:
        """Ping."""
        return "pong"

    replies = [NS(content="", tool_calls=[NS(id="1", function=NS(name="ping", arguments=""))]),
               NS(content="Pong.", tool_calls=None)]

    class Client:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    return NS(choices=[NS(message=replies.pop(0))])

    mem = Memory(":memory:")
    b = Brain(LLMConfig("x", "http://x", "m", "k", 8), reg, client=Client, memory=mem, skills=SkillStore(mem))
    assert b.respond("ping it") == "Pong."
    call_turn = next(m for m in b.history if m.get("tool_calls"))
    assert call_turn["content"] is None and call_turn["tool_calls"][0]["function"]["arguments"] == "{}"


def test_web_search_falls_back_to_auto(monkeypatch, isolated_home):
    import sys
    import types

    tried = []

    class FakeDDGS:
        def __init__(self, timeout):
            pass

        def text(self, query, max_results, backend):
            tried.append(backend)
            if backend != "auto":
                raise RuntimeError("No results found.")
            return [{"title": "T", "href": "https://x", "body": "B"}]

    monkeypatch.setitem(sys.modules, "ddgs", types.SimpleNamespace(DDGS=FakeDDGS))
    from friday.tools.everyday import web_search

    assert settings.save({"search_engine": "duckduckgo"})[0]
    assert web_search("anything").startswith("1. T") and tried == ["duckduckgo", "auto"]
    assert not settings.save({"search_engine": "altavista"})[0]


# ---- personality ---------------------------------------------------------------------------------------
def test_personality_presets_and_prompt_section():
    from friday.core import personality

    section = personality.section({"preset": "jarvis", "humour": "often", "length": "brief"}, "boss")
    assert "JARVIS" in section and "Humour: often" in section and "one short sentence" in section
    assert "Address the user as boss." in section and "never joke about errors" in section
    assert "Humour: none" in personality.section({"preset": "professional", "humour": "none"}, "")
    for key in personality.PRESETS:
        assert personality.greeting({"preset": key}, "sir", 9).startswith(("Good morning, sir", "Oh, good morning, sir"))


def test_personality_settings_round_trip(isolated_home):
    from friday.core import personality

    ok, _ = settings.save({"personality_preset": "jarvis",
                           "personality_description": personality.PRESETS["jarvis"]["description"]})
    assert ok and config.read_config()["personality"]["description"] == ""  # preset text isn't copied
    ok, _ = settings.save({"personality_preset": "custom", "personality_description": "Talk like a pirate.",
                           "personality_humour": "often", "personality_length": "chatty"})
    assert ok and settings.get_state()["personality_description"] == "Talk like a pirate."
    assert "Talk like a pirate." in config.load_llm_config().personality
    for bad in ({"personality_preset": "evil"}, {"personality_humour": "always"}, {"personality_length": "epic"},
                {"personality_preset": "custom", "personality_description": ""},
                {"personality_description": "x" * 2000}):
        assert not settings.save(bad)[0], bad


def test_system_prompt_has_rules_then_personality_then_computer(isolated_home):
    from friday.core.brain import Brain
    from friday.core.prompt import DEFAULT_SYSTEM_PROMPT
    from friday.core.skills import SkillStore

    assert "calm, dry, loyal manner" not in DEFAULT_SYSTEM_PROMPT  # tone lives in the personality now
    settings.save({"personality_preset": "cheerful"})
    mem = Memory(":memory:")
    prompt = Brain(config.load_llm_config(), ToolRegistry(), client=object(), memory=mem,
                   skills=SkillStore(mem))._system_prompt()
    rules, persona, computer = prompt.index("Capabilities:"), prompt.index("Your personality:"), prompt.index("The user's computer:")
    assert rules < persona < computer and "warm, upbeat" in prompt and "Now:" not in prompt


def test_gemini_thought_signatures_are_sent_back(isolated_home):
    """A fake Gemini: the reply's tool call carries a thought signature, and the next request is refused with
    Gemini's real error unless the signature comes back with that call."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from openai import OpenAI

    from friday.core.brain import Brain
    from friday.core.config import LLMConfig
    from friday.core.skills import SkillStore

    seen = []

    class FakeGemini(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body)
            calls = [m for m in body["messages"] if m.get("tool_calls")]
            if not calls:  # first request: ask for the tool, with a signature
                message = {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "call_1", "type": "function", "function": {"name": "ping", "arguments": "{}"},
                    "extra_content": {"google": {"thought_signature": "sig-123"}}}]}
                self._send(200, {"id": "1", "object": "chat.completion", "created": 0, "model": "gemini",
                                 "choices": [{"index": 0, "finish_reason": "tool_calls", "message": message}]})
            elif calls[0]["tool_calls"][0].get("extra_content", {}).get("google", {}).get("thought_signature") == "sig-123":
                self._send(200, {"id": "2", "object": "chat.completion", "created": 0, "model": "gemini",
                                 "choices": [{"index": 0, "finish_reason": "stop",
                                              "message": {"role": "assistant", "content": "Pong."}}]})
            else:
                self._send(400, [{"error": {"code": 400, "status": "INVALID_ARGUMENT", "message":
                                            "Function call is missing a thought_signature in functionCall parts."}}])

        def _send(self, code, payload):
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

    server = HTTPServer(("127.0.0.1", 0), FakeGemini)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        reg = ToolRegistry()

        @reg.register
        def ping() -> str:
            """Ping."""
            return "pong"

        url = f"http://127.0.0.1:{server.server_address[1]}/v1"
        client = OpenAI(base_url=url, api_key="k", max_retries=0)
        mem = Memory(":memory:")
        brain = Brain(LLMConfig("gemini", url, "gemini-2.5-flash", "k", 8), reg, client=client,
                      memory=mem, skills=SkillStore(mem))
        assert brain.respond("ping it") == "Pong."
        assert len(seen) == 2
    finally:
        server.shutdown()


def test_deepseek_reasoning_is_sent_back_on_every_turn(isolated_home):
    """A fake DeepSeek in thinking mode: with tools in the request, every earlier assistant message must carry
    its reasoning_content, or the request is refused with DeepSeek's real error (per its thinking-mode docs)."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from openai import OpenAI

    from friday.core.brain import Brain
    from friday.core.config import LLMConfig
    from friday.core.skills import SkillStore

    seen = []

    class FakeDeepSeek(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body)
            earlier = [m for m in body["messages"] if m["role"] == "assistant"]
            if body.get("tools") and any(not m.get("reasoning_content") for m in earlier):
                return self._send(400, {"error": {"message": "The reasoning_content in the thinking mode must be "
                                                             "passed back to the API.", "type": "invalid_request_error"}})
            n = len(seen)
            if n in (1, 3):  # ask for the tool
                message = {"role": "assistant", "content": "", "reasoning_content": f"think {n}",
                           "tool_calls": [{"id": f"c{n}", "type": "function", "function": {"name": "ping", "arguments": "{}"}}]}
            else:            # answer
                message = {"role": "assistant", "content": f"Answer {n}.", "reasoning_content": f"think {n}"}
            self._send(200, {"id": str(n), "object": "chat.completion", "created": 0, "model": "deepseek-flash",
                             "choices": [{"index": 0, "finish_reason": "stop", "message": message}]})

        def _send(self, code, payload):
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

    server = HTTPServer(("127.0.0.1", 0), FakeDeepSeek)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        reg = ToolRegistry()

        @reg.register
        def ping() -> str:
            """Ping."""
            return "pong"

        url = f"http://127.0.0.1:{server.server_address[1]}/v1"
        mem = Memory(":memory:")
        brain = Brain(LLMConfig("deepseek", url, "deepseek-flash", "k", 8), reg,
                      client=OpenAI(base_url=url, api_key="k", max_retries=0), memory=mem, skills=SkillStore(mem))
        assert brain.respond("first question") == "Answer 2."
        assert brain.respond("second question") == "Answer 4."  # turn 2 still carries turn 1's reasoning
        assert len(seen) == 4
    finally:
        server.shutdown()


def test_retired_default_models_are_upgraded_but_user_choices_kept(isolated_home):
    config.ensure_user_files()
    text = paths.config_file().read_text(encoding="utf-8")
    text = text.replace('model = "openai/gpt-oss-120b"', 'model = "llama-3.3-70b-versatile"', 1)  # old groq default
    text = text.replace('model = "anthropic/claude-haiku-4.5"', 'model = "my-own/choice"', 1)  # user's own pick
    paths.config_file().write_text(text, encoding="utf-8")
    config._checked_providers = False
    config.ensure_user_files()
    providers = config.read_config()["providers"]
    assert providers["groq"]["model"] == "openai/gpt-oss-120b"
    assert providers["openrouter"]["model"] == "my-own/choice"


def test_mistral_error_format_is_read():
    assert errors.provider_message(_status_error(422, '{"detail": "Invalid model: foo"}')) == "Invalid model: foo"


# ---- release notes ---------------------------------------------------------------------------------------
def _release_notes_module():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "packaging" / "release_notes.py"
    spec = importlib.util.spec_from_file_location("release_notes", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_release_notes_file_is_listed_and_titled():
    import re

    notes = _release_notes_module()
    index = (notes.ROOT / "release_notes.md").read_text(encoding="utf-8")
    files = sorted(notes.NOTES_DIR.glob("v*.md"))
    assert files, "release_notes/ is empty"
    for f in files:
        version = f.stem[1:]
        assert notes.VERSION_RE.match(version), f"{f.name}: not a version file name"
        assert f.read_text(encoding="utf-8").startswith(f"# Friday v{version}\n"), f"{f.name}: must start with '# Friday v{version}'"
        assert f"](release_notes/{f.name})" in index, f"{f.name} is missing from release_notes.md"
    listed = set(re.findall(r"\]\(release_notes/(v[^)]+\.md)\)", index))
    assert listed == {f.name for f in files}, "release_notes.md links to a file that doesn't exist"


def test_release_body_for_releases_and_prereleases():
    notes = _release_notes_module()
    latest = sorted(notes.NOTES_DIR.glob("v*.md"))[-1].stem[1:]
    body = notes.body(latest)
    assert not body.startswith("# ") and "Which file do I need?" in body and f"friday_{latest}_amd64.deb" in body
    pre = notes.body(f"{latest}-rc.1")
    assert pre.startswith("> **Pre-release**") and f"Friday-Setup-{latest}-rc.1.exe" in pre
    with pytest.raises(FileNotFoundError):
        notes.notes_file("99.0.0")


def test_windows_autostart_uses_pythonw(tmp_path, monkeypatch):
    """Started at login with python.exe, Friday would open a console window every time; pythonw.exe doesn't."""
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    (scripts / "python.exe").write_text("", encoding="utf-8")
    (scripts / "pythonw.exe").write_text("", encoding="utf-8")
    monkeypatch.setattr(autostart.sys, "platform", "win32")
    monkeypatch.setattr(autostart.sys, "executable", str(scripts / "python.exe"))
    assert autostart.launch_command() == [str(scripts / "pythonw.exe"), "-m", "friday"]
    (scripts / "pythonw.exe").unlink()  # no pythonw next to it: keep python.exe
    assert autostart.launch_command() == [str(scripts / "python.exe"), "-m", "friday"]


def test_licence_is_declared_and_shipped():
    from importlib.metadata import metadata
    from pathlib import Path

    from friday.cli import NOTICE

    root = Path(__file__).resolve().parents[1]
    assert (root / "LICENSE").read_text(encoding="utf-8").lstrip().startswith("GNU GENERAL PUBLIC LICENSE")
    assert metadata("friday").get("License-Expression") == "GPL-3.0-or-later"
    assert "GPL v3 or later" in NOTICE and "NO WARRANTY" in NOTICE
    assert '(str(ROOT / "LICENSE"), ".")' in (root / "packaging" / "friday.spec").read_text(encoding="utf-8")
    assert "license: GPL-3.0-or-later" in (root / "packaging" / "linux" / "nfpm.yaml").read_text(encoding="utf-8")
    assert "LicenseFile=" in (root / "packaging" / "windows" / "friday.iss").read_text(encoding="utf-8")


def test_workflow_actions_use_tags_that_exist():
    """GitHub stops a job at 'Set up job' when an action's tag doesn't exist. setup-uv has no major tags."""
    import re
    from pathlib import Path

    workflows = (Path(__file__).resolve().parents[1] / ".github" / "workflows").glob("*.yml")
    uses = {m for f in workflows for m in re.findall(r"uses: (\S+)", f.read_text(encoding="utf-8"))}
    setup_uv = [u for u in uses if u.startswith("astral-sh/setup-uv")]
    assert setup_uv and all(re.fullmatch(r"astral-sh/setup-uv@v\d+\.\d+\.\d+", u) for u in setup_uv)


def test_glibc_check_reads_real_binaries():
    import importlib.util
    from pathlib import Path

    if sys.platform != "linux":
        pytest.skip("Linux binaries only")
    path = Path(__file__).resolve().parents[1] / "packaging" / "check_glibc.py"
    spec = importlib.util.spec_from_file_location("check_glibc", path)
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    version = check.needed(Path(sys.executable).resolve())
    assert version is None or version >= (2, 2)  # a static Python has no glibc symbols at all
    assert check.needed(path) is None  # not an ELF file


# ---- interrupting Friday while she talks -------------------------------------------------------------
@pytest.fixture
def bus_log():
    from friday.core import events

    seen = []
    handlers = [(t, (lambda t: lambda p=None: seen.append((t, p)))(t)) for t in ("hush", "stop", "state", "transcript")]
    for topic, h in handlers:
        events.bus.subscribe(topic, h)
    yield seen
    for topic, h in handlers:
        events.bus.unsubscribe(topic, h)


def _listener():
    from friday.core.voice_input import VoiceInput

    commands = []
    vi = VoiceInput(on_command=commands.append)
    return vi, commands


def test_her_own_voice_is_recognised_as_echo():
    from friday.core.permissions import confirmation

    vi, _ = _listener()
    vi._remember_spoken("I want to add a new ability called circle area. Okay? Say yes or no.")
    confirmation.pending = True
    try:
        assert not vi.is_echo("yes")             # the user's answer
        assert vi.is_echo("Say yes or no.")      # her own words through the speakers
        assert vi.is_echo("yes or no")
        assert vi.is_echo("a new ability called circle")
        assert not vi.is_echo("Friday")          # her name isn't in what she said
    finally:
        confirmation.pending = False
    vi._remember_spoken("I'm Friday, your assistant.")
    assert vi.is_echo("Friday")                  # now it is


def test_saying_her_name_while_she_talks(bus_log):
    vi, commands = _listener()
    vi._remember_spoken("Here is a long answer about the weather in London today.")
    vi._handle("Friday", during_speech=True)
    assert ("hush", None) in bus_log and ("transcript", "Yes?") in bus_log and not commands
    bus_log.clear()
    vi._handle("Friday, open firefox", during_speech=True)
    assert ("hush", None) in bus_log and commands == ["open firefox"]
    bus_log.clear()
    vi._handle("stop", during_speech=True)
    assert ("stop", None) in bus_log
    bus_log.clear()
    vi._handle("I think the weather is nice", during_speech=True)  # not for Friday
    assert not [e for e in bus_log if e[0] in ("hush", "stop")]


def test_answering_while_she_asks_cuts_the_question_short(bus_log):
    import threading
    import time

    from friday.core.permissions import confirmation

    vi, _ = _listener()
    confirmation.set_speaker(lambda text: vi._remember_spoken(text))
    answer = {}
    asker = threading.Thread(target=lambda: answer.setdefault("v", confirmation.ask("Create the tool?", timeout=5)))
    asker.start()
    time.sleep(0.5)
    vi._handle("Yes.", during_speech=True)
    asker.join(6)
    assert answer["v"] is True and ("hush", "answered") in bus_log


def test_typing_while_she_talks_stops_her(bus_log):
    import threading
    import time

    from friday.core import events
    from friday.core.assistant import Assistant
    from friday.core.permissions import confirmation

    a = Assistant.__new__(Assistant)
    a.brain, a.tts, a._speak_replies = None, None, False
    a.handle = lambda text: None
    events.speaking.set()
    try:
        a.submit("open the browser")  # a new command typed while she talks
        assert ("hush", None) in bus_log
        bus_log.clear()
        confirmation.set_speaker(lambda text: None)
        answer = {}
        asker = threading.Thread(target=lambda: answer.setdefault("v", confirmation.ask("Okay?", timeout=5)))
        asker.start()
        time.sleep(0.4)
        a.submit("yes")  # typed answer
        asker.join(6)
        assert answer["v"] is True and ("hush", "answered") in bus_log
    finally:
        events.speaking.clear()


def _run_mic(vi, blocks, transcript, talking):
    """Feed fake mic blocks through the real recording path while Friday is (or isn't) talking."""
    import numpy as np

    from friday.core import events

    for b in blocks:
        vi._audio.put(b)
    vi._transcribe = lambda audio: transcript
    vi._last_audio = __import__("time").monotonic()
    if talking:
        events.speaking.set()
    try:
        vi._stop.clear()
        stopper = __import__("threading").Timer(2.0, vi._stop.set)
        stopper.start()
        captured = vi._record_utterance(threshold=0.01)
        stopper.cancel()
    finally:
        events.speaking.clear()
    if captured:
        vi._handle(vi._transcribe(captured[0]), captured[1])
    return captured


def test_mic_hears_her_name_during_speech_unless_turned_off(bus_log):
    import numpy as np

    quiet = [np.full(480, 0.002, dtype="float32")] * 40   # her voice faintly in the mic
    loud = [np.full(480, 0.2, dtype="float32")] * 20      # the user saying "Friday"
    silence = [np.zeros(480, dtype="float32")] * 40
    vi, _ = _listener()
    captured = _run_mic(vi, quiet + loud + silence, "Friday", talking=True)
    assert captured is not None and captured[1] is True and ("hush", None) in bus_log
    bus_log.clear()
    off, _ = _listener()
    off.barge_in = False
    assert _run_mic(off, quiet + loud + silence, "Friday", talking=True) is None
    assert ("hush", None) not in bus_log


def test_hush_stops_speech_quickly(monkeypatch):
    import time
    from types import SimpleNamespace as NS

    import numpy as np

    from friday.core import events
    from friday.core import voice_output as vo

    class SlowStream:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def write(self, block):
            time.sleep(len(block) / 22050)  # real-time playback

    engine = NS(sample_rate=22050, synth=lambda s, speed: iter([np.zeros(22050 * 3, dtype="int16")]))
    monkeypatch.setattr(vo, "_sounddevice", lambda: NS(OutputStream=SlowStream))
    monkeypatch.setattr(vo.tts_engines, "load", lambda e, v: engine)
    out = vo.VoiceOutput("piper", "x")
    out.say("A long sentence that would take three seconds to say. And another one after it.")
    time.sleep(0.5)
    assert events.speaking.is_set()
    start = time.time()
    events.bus.publish("hush", None)
    while events.speaking.is_set() and time.time() - start < 3:
        time.sleep(0.05)
    assert not events.speaking.is_set() and time.time() - start < 1.5


def test_barge_in_setting_round_trip(isolated_home):
    assert settings.get_state()["barge_in"] is True
    assert settings.save({"barge_in": False})[0]
    assert config.voice_settings()["barge_in"] is False and settings.get_state()["barge_in"] is False


# ---- streamed replies ------------------------------------------------------------------------------------
class _StreamServer:
    """An OpenAI-style server that streams replies (server-sent events). `script` is a list of replies; each is
    a list of (delay_seconds, delta) pieces. `check(body)` may return an error message to refuse a request."""

    def __init__(self, script, check=None, refuse_stream=False):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        self.script, self.requests = list(script), []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append(body)
                problem = check(body) if check else None
                if problem or (refuse_stream and body.get("stream")):
                    message = problem or "Streaming is not supported for this model."
                    return self._json(400, {"error": {"message": message}})
                pieces = outer.script.pop(0)
                if not body.get("stream"):  # assemble a normal reply
                    msg = {"role": "assistant", "content": "".join(d.get("content", "") for _, d in pieces) or None}
                    return self._json(200, {"id": "x", "object": "chat.completion", "created": 0, "model": "m",
                                            "choices": [{"index": 0, "finish_reason": "stop", "message": msg}]})
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for delay, delta in pieces:
                    __import__("time").sleep(delay)
                    chunk = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m",
                             "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                    self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")

            def _json(self, code, payload):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode())

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def brain(self, registry=None):
        from openai import OpenAI

        from friday.core.brain import Brain
        from friday.core.config import LLMConfig
        from friday.core.skills import SkillStore

        mem = Memory(":memory:")
        return Brain(LLMConfig("p", self.url, "m", "k", 8), registry or ToolRegistry(),
                     client=OpenAI(base_url=self.url, api_key="k", max_retries=0), memory=mem, skills=SkillStore(mem))

    def close(self):
        self.server.shutdown()


def test_first_sentence_is_spoken_before_the_reply_ends():
    import time

    words = "Good evening, sir. The forecast is clear all week. I have also tidied your downloads folder."
    server = _StreamServer([[(0.25, {"content": w + " "}) for w in words.split()]])
    try:
        heard, start = [], time.time()
        reply = server.brain().respond("hi", on_sentence=lambda s: heard.append((time.time() - start, s)))
        total = time.time() - start
        assert reply.startswith("Good evening, sir.")
        assert [s for _, s in heard] == ["Good evening, sir.", "The forecast is clear all week.",
                                         "I have also tidied your downloads folder."]
        assert heard[0][0] < total / 3  # spoken after about a quarter of the time the whole reply took
    finally:
        server.close()


def test_streamed_tool_calls_and_signatures_survive():
    reg = ToolRegistry()

    @reg.register
    def weather(city: str) -> str:
        """Weather."""
        return f"Sunny in {city}"

    call_pieces = [
        (0, {"role": "assistant", "content": "Let me check. "}),
        (0, {"tool_calls": [{"index": 0, "id": "call_9", "type": "function",
                             "function": {"name": "weather", "arguments": ""},
                             "extra_content": {"google": {"thought_signature": "sig-7"}}}]}),
        (0, {"tool_calls": [{"index": 0, "function": {"arguments": '{"ci'}}]}),
        (0, {"tool_calls": [{"index": 0, "function": {"arguments": 'ty": "Oslo"}'}}]}),
    ]

    def needs_signature(body):
        calls = [m for m in body["messages"] if m.get("tool_calls")]
        if calls and calls[0]["tool_calls"][0].get("extra_content", {}).get("google", {}).get("thought_signature") != "sig-7":
            return "Function call is missing a thought_signature in functionCall parts."
        return None

    server = _StreamServer([call_pieces, [(0, {"content": "It is sunny in Oslo."})]], check=needs_signature)
    try:
        heard = []
        brain = server.brain(reg)
        assert brain.respond("weather in oslo?", on_sentence=heard.append) == "It is sunny in Oslo."
        assert heard == ["Let me check.", "It is sunny in Oslo."] and brain.final_spoken
        tool_msg = [m for m in server.requests[1]["messages"] if m["role"] == "tool"][0]
        assert tool_msg["content"].startswith("Sunny in Oslo")
        assert "step 2 of 8" in tool_msg["content"]
        assert server.requests[0]["messages"][0]["content"] == server.requests[1]["messages"][0]["content"]
    finally:
        server.close()


def test_gemini_parallel_calls_streamed_at_the_same_index_stay_separate():
    """Gemini streams each parallel call whole, all with index 0. They were once merged into one call named
    "open_appfind_files", and Gemini then rejected the history with "Request contains an invalid argument"."""
    reg = ToolRegistry()
    ran = []

    @reg.register
    def open_app(name: str) -> str:
        """Open an app."""
        ran.append(("open_app", name))
        return f"opened {name}"

    @reg.register
    def find_files(name: str, folder: str = "~") -> str:
        """Find files."""
        ran.append(("find_files", name))
        return f"found {name}"

    pieces = [
        (0, {"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                             "function": {"name": "open_app", "arguments": '{"name":"terminal"}'},
                             "extra_content": {"google": {"thought_signature": "sig-1"}}}]}),
        (0, {"tool_calls": [{"index": 0, "id": "call_2", "type": "function",
                             "function": {"name": "find_files", "arguments": '{"name":"kubernetes"}'}}]}),
    ]

    def valid_history(body):
        for m in body["messages"]:
            for tc in m.get("tool_calls") or []:
                if tc["function"]["name"] not in ("open_app", "find_files"):
                    return "Request contains an invalid argument."
        return None

    server = _StreamServer([pieces, [(0, {"content": "Terminal is open."})]], check=valid_history)
    try:
        brain = server.brain(reg)
        assert brain.respond("open terminal and find my project", on_sentence=lambda s: None) == "Terminal is open."
        assert ran == [("open_app", "terminal"), ("find_files", "kubernetes")]
        sent = [tc for m in server.requests[1]["messages"] for tc in m.get("tool_calls") or []]
        assert [tc["id"] for tc in sent] == ["call_1", "call_2"]
        assert sent[0]["extra_content"]["google"]["thought_signature"] == "sig-1"
    finally:
        server.close()


def test_streamed_call_pieces_without_ids_still_join_up():
    import threading

    from friday.core.streaming import collect

    def chunk(tc):
        return NS(choices=[NS(delta=NS(content=None, tool_calls=[tc]))])

    def piece(index, id=None, name=None, args=None):
        return NS(index=index, id=id, function=NS(name=name, arguments=args))

    stream = [chunk(piece(0, "a", "open_", "")), chunk(piece(0, None, "app", '{"na')),   # a name sent in parts
              chunk(piece(0, None, None, 'me": "x"}')), chunk(piece(1, "b", "get_time", "{}"))]
    msg = collect(stream, lambda t: None, threading.Event())
    assert [(c.function.name, c.function.arguments) for c in msg.tool_calls] == [
        ("open_app", '{"name": "x"}'), ("get_time", "{}")]


def test_streamed_deepseek_reasoning_is_sent_back():
    def needs_reasoning(body):
        if any(m["role"] == "assistant" and not m.get("reasoning_content") for m in body["messages"]):
            return "The reasoning_content in the thinking mode must be passed back to the API."
        return None

    turn = [(0, {"reasoning_content": "Think"}), (0, {"reasoning_content": "ing."}), (0, {"content": "Hello there, sir."})]
    server = _StreamServer([turn, list(turn)], check=needs_reasoning)
    try:
        brain = server.brain()
        brain.respond("one", on_sentence=lambda s: None)
        assert brain.respond("two", on_sentence=lambda s: None) == "Hello there, sir."
        assistant = [m for m in server.requests[1]["messages"] if m["role"] == "assistant"][0]
        assert assistant["reasoning_content"] == "Thinking."
    finally:
        server.close()


def test_providers_that_refuse_streaming_still_work():
    server = _StreamServer([[(0, {"content": "Fine, sir."})], [(0, {"content": "Still fine."})]], refuse_stream=True)
    try:
        heard = []
        brain = server.brain()
        assert brain.respond("hi", on_sentence=heard.append) == "Fine, sir."
        assert not brain.final_spoken and heard == []  # the assistant speaks it whole instead
        assert brain.respond("again", on_sentence=heard.append) == "Still fine."
        assert [r.get("stream", False) for r in server.requests] == [True, False, False]  # asked once, then not
    finally:
        server.close()


def test_stop_halts_a_streaming_reply():
    import threading

    from friday.core import events

    pieces = [(0.2, {"content": f"Sentence number {i} is here. "}) for i in range(10)]
    server = _StreamServer([pieces])
    try:
        heard = []
        threading.Timer(0.9, lambda: events.bus.publish("stop", None)).start()
        assert server.brain().respond("talk", on_sentence=heard.append) == "Stopped."
        assert 1 <= len(heard) <= 5  # what came before Stop, nothing after
    finally:
        server.close()


def test_answer_does_not_silence_the_reply_but_interrupting_does():
    from friday.core import events
    from friday.core.assistant import Assistant

    a = Assistant.__new__(Assistant)
    a._turn, a._quiet_turn, a._turn_lock = 0, -1, __import__("threading").Lock()
    a.tts, a._speak_replies = None, False
    for topic in ("hush", "stop"):
        events.bus.subscribe(topic, lambda reason=None: None if reason == "answered" else setattr(a, "_quiet_turn", a._turn))

    class Brain:
        final_spoken = True

        def respond(self, text, on_sentence):
            on_sentence("First part.")
            events.bus.publish("hush", self.reason)
            on_sentence("After the hush.")
            return "First part. After the hush."

    shown = []
    events.bus.subscribe("transcript", shown.append)
    a.brain = Brain()
    a.brain.reason = "answered"  # the user answered a yes/no question
    a.handle("do it")
    assert "First part. After the hush." in shown
    shown.clear()
    a.brain.reason = None        # the user said "Friday" or typed something new
    a.handle("do it")
    assert "First part." in shown and not any("After the hush" in s for s in shown)


# ---- update notifications ----------------------------------------------------------------------------
def test_version_ordering():
    from friday.core import updates

    assert updates.is_newer("v0.3.0", "0.2.0")
    assert updates.is_newer("0.10.0", "0.9.1")
    assert updates.is_newer("0.3.0", "0.3.0rc1")
    assert updates.is_newer("0.3.1", "0.3.1.dev2")
    assert not updates.is_newer("0.2.0", "0.2.0")
    assert not updates.is_newer("0.2.0", "0.3.0")
    assert not updates.is_newer("garbage", "0.1.0") and not updates.is_newer("0.3.0", "unknown")
    assert updates.from_source("0.2.1.dev3+g1234abc") and updates.from_source("unknown")
    assert not updates.from_source("0.2.0")


@pytest.fixture
def fake_github(monkeypatch):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from friday.core import updates

    reply = {"status": 200, "body": {"tag_name": "v0.9.0", "html_url": updates.RELEASES_PAGE + "/tag/v0.9.0"}}
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            hits.append(self.path)
            self.send_response(reply["status"])
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(reply["body"]).encode())

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(updates, "RELEASES_API", f"http://127.0.0.1:{server.server_address[1]}/latest")
    yield reply, hits
    server.shutdown()


def test_update_check_finds_a_newer_release_and_caches_it(fake_github):
    from friday.core import updates

    reply, hits = fake_github
    found = updates.check("0.2.0", now=1000)
    assert found == {"version": "0.9.0", "url": updates.RELEASES_PAGE + "/tag/v0.9.0"}
    assert updates.check("0.2.0", now=2000) == found and len(hits) == 1  # cached for a day
    assert updates.check("0.9.0", now=3000) is None                     # already up to date
    assert updates.pending("0.2.0") == found
    assert updates.pending("0.2.0+gabc") is None                        # source checkouts aren't told
    updates.check("0.2.0", now=1000 + updates.CHECK_EVERY_S)
    assert len(hits) == 2


def test_update_check_is_silent_when_private_offline_or_odd(fake_github, monkeypatch):
    from friday.core import updates

    reply, hits = fake_github
    reply["status"], reply["body"] = 404, {"message": "Not Found"}  # private repository
    assert updates.check("0.2.0", now=1000) is None
    assert updates.check("0.2.0", now=2000) is None and len(hits) == 1  # a 404 still counts as checked
    # a link that isn't this project's release page is never offered
    reply["status"], reply["body"] = 200, {"tag_name": "v1.0.0", "html_url": "https://evil.example/x"}
    assert updates.check("0.2.0", force=True)["url"] == updates.RELEASES_PAGE
    reply["body"] = {"tag_name": "v2.0.0", "prerelease": True}
    assert updates.check("0.2.0", force=True) is None
    reply["body"] = ["not", "a", "release"]
    assert updates.check("0.2.0", force=True) is None
    monkeypatch.setattr(updates, "RELEASES_API", "http://127.0.0.1:9/latest")  # nothing listening: offline
    reply["body"] = {"tag_name": "v1.0.0"}
    assert updates.check("0.2.0", force=True) is None


def test_update_is_announced_once_and_can_be_turned_off(fake_github, bus_log):
    from friday.core import events, updates

    said = []
    events.bus.subscribe("announce", said.append)
    try:
        config.ensure_user_files()
        assert updates.check_and_announce("0.2.0+gabc") is None   # running from source: no check at all
        assert updates.check_and_announce("0.2.0")["version"] == "0.9.0"
        updates.check_and_announce("0.2.0")
        assert said == ["Friday 0.9.0 is available. The download link is in Settings."]
        state = settings.get_state()
        assert state["update_check"] is True
        values = dict(state, update_check=False, api_key="")
        ok, message = settings.save(values)
        assert ok, message
        assert settings.get_state()["update_check"] is False
        updates._cache_file().unlink()
        assert updates.check_and_announce("0.2.0") is None and len(said) == 1
    finally:
        events.bus.unsubscribe("announce", said.append)


# ---- MCP servers ---------------------------------------------------------------------------------------
MCP_SERVER = Path(__file__).with_name("mcp_test_server.py")


@pytest.fixture
def mcp(monkeypatch):
    from friday.core import mcp_client, permissions

    asked = []
    answer = {"yes": True}
    monkeypatch.setattr(permissions.confirmation, "ask",
                        lambda question, timeout=20.0: asked.append(question) or answer["yes"])
    config.ensure_user_files()
    yield mcp_client.manager, asked, answer
    mcp_client.manager.stop_all()


def _add_mcp(text: str) -> None:
    with open(paths.config_file(), "a", encoding="utf-8") as f:
        f.write("\n" + text + "\n")


def _stdio_server(name: str = "notes", extra: str = "") -> str:
    return (f"[mcp.servers.{name}]\ncommand = {json.dumps(sys.executable)}\n"
            f"args = [{json.dumps(str(MCP_SERVER))}]\n{extra}")


def test_mcp_helpers():
    from friday.core import mcp_client as m

    assert m.tool_name("my server", "read.file", set()) == "mcp_my_server_read_file"
    long = m.tool_name("s", "x" * 80, set())
    assert len(long) <= 64 and long != m.tool_name("s", "y" * 80, set())
    assert m.tool_name("a", "b", {"mcp_a_b"}) != "mcp_a_b"
    schema = m.clean_schema({"$schema": "x", "type": "object", "additionalProperties": False,
                             "properties": {"p": {"type": "object", "additionalProperties": True}}})
    assert schema == {"type": "object", "properties": {"p": {"type": "object"}}}
    assert m.clean_schema(None) == {"type": "object", "properties": {}}

    class Hints:
        def __init__(self, read_only=None, destructive=None):
            self.read_only_hint, self.destructive_hint = read_only, destructive

    assert m.needs_confirmation(None, "destructive")                     # no hints: MCP says assume destructive
    assert m.needs_confirmation(Hints(), "destructive")
    assert not m.needs_confirmation(Hints(read_only=True), "destructive")
    assert not m.needs_confirmation(Hints(destructive=False), "destructive")
    assert m.needs_confirmation(Hints(read_only=True), "always")
    assert m.parse_target("https://x.example/mcp")["url"] == "https://x.example/mcp"
    cmd = m.parse_target('npx -y "@scope/server" "/a b"')
    assert cmd["command"] == "npx" and cmd["args"] == ["-y", "@scope/server", "/a b"]
    assert m.parse_target(m.target_text(cmd)) == cmd
    assert m.spec_error("ok", {"command": "x", "url": ""}) is None
    assert m.spec_error("bad name!", {"command": "x", "url": ""})
    assert m.spec_error("ok", {"command": "", "url": ""})
    assert m.spec_error("ok", {"command": "", "url": "ftp://x"})


def test_mcp_stdio_server_tools_and_confirmation(mcp, monkeypatch):
    from friday.core.tools import registry

    manager, asked, answer = mcp
    monkeypatch.setenv("FRIDAY_TEST_SECRET", "s3cret")
    _add_mcp(_stdio_server(extra='env = { SECRET = "${FRIDAY_TEST_SECRET}" }'))
    _add_mcp('[mcp.servers.off]\ncommand = "whatever"\nenabled = false')
    manager.apply()
    manager.wait_until_ready()
    assert manager.status()["notes"] == {"status": "connected", "error": "", "tools": 5}
    assert "off" not in manager.status()
    names = {s["function"]["name"]: s for s in registry.schemas()}
    assert "mcp_notes_add" in names and "from the notes MCP server" in names["mcp_notes_add"]["function"]["description"]
    assert names["mcp_notes_add"]["function"]["parameters"]["required"] == ["a", "b"]

    assert registry.call("mcp_notes_add", {"a": 2, "b": 3}) == "5" and asked == []     # read-only: no question
    assert registry.call("mcp_notes_make_note", {"title": "x"}) == "made x" and asked == []  # says non-destructive
    assert registry.call("mcp_notes_delete_note", '{"title": "old"}') == "deleted old"
    assert asked == ["I want to use delete note on the notes server (title: old). Okay?"]
    answer["yes"] = False
    assert registry.call("mcp_notes_delete_note", {"title": "x"}) == "The user declined."
    answer["yes"] = True
    assert registry.call("mcp_notes_secret", {}) == "s3cret"        # ${VAR} filled in from the environment
    assert registry.call("mcp_notes_explode", {}).startswith("Error:")

    # a changed config restarts the server; removing it takes its tools away
    text = paths.config_file().read_text(encoding="utf-8").replace("[mcp.servers.notes]", "[mcp.servers.notes]\nconfirm = \"always\"")
    paths.config_file().write_text(text, encoding="utf-8")
    manager.apply()
    manager.wait_until_ready()
    asked.clear()
    assert registry.call("mcp_notes_add", {"a": 1, "b": 1}) == "2" and len(asked) == 1
    manager.stop_all()
    assert not [n for n in registry.names() if n.startswith("mcp_")]


def test_mcp_broken_servers_are_reported_not_fatal(mcp):
    from friday.core import mcp_client

    manager, _, _ = mcp
    _add_mcp('[mcp.servers.missing]\ncommand = "friday-no-such-command-xyz"\n'
             '[mcp.servers.away]\nurl = "http://127.0.0.1:9/mcp"\n'
             '[mcp.servers.both]\ncommand = "x"\nurl = "http://x"\n')
    manager.apply()
    manager.wait_until_ready()
    status = manager.status()
    assert status["missing"]["status"] == "error" and "not found" in status["missing"]["error"]
    assert status["away"]["status"] == "error" and "reach" in status["away"]["error"]
    assert "both" not in status
    shown = {s["name"]: s for s in settings.mcp_state()}
    assert shown["both"]["status"] == "error" and "not both" in shown["both"]["error"]


def test_mcp_http_server(mcp):
    import socket
    import subprocess
    import time

    manager, _, _ = mcp
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(MCP_SERVER), "http", str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        _add_mcp(f'[mcp.servers.web]\nurl = "http://127.0.0.1:{port}/mcp"\nheaders = {{ X-Test = "1" }}')
        manager.apply()
        manager.wait_until_ready()
        from friday.core.tools import registry

        assert manager.status()["web"]["status"] == "connected"
        assert registry.call("mcp_web_add", {"a": 20, "b": 22}) == "42"
    finally:
        manager.stop_all()
        proc.terminate()
        proc.wait(10)


def test_mcp_settings_round_trip_keeps_env(mcp):
    _add_mcp('[mcp.servers.files]\ncommand = "npx"\nargs = ["-y", "server-filesystem", "/tmp"]\n'
             'env = { TOKEN = "${MY_TOKEN}" }  # keep me\n')
    state = settings.get_state()
    assert state["mcp_servers"][0]["target"] == "npx -y server-filesystem /tmp"
    servers = [dict(state["mcp_servers"][0], enabled=False, confirm="always"),
               {"name": "remote", "target": "https://example.com/mcp", "enabled": True, "confirm": "destructive"}]
    ok, message = settings.save(dict(state, api_key="", mcp_servers=servers))
    assert ok, message
    data = config.read_config()["mcp"]["servers"]
    assert data["files"]["enabled"] is False and data["files"]["confirm"] == "always"
    assert data["files"]["env"] == {"TOKEN": "${MY_TOKEN}"} and data["files"]["args"] == ["-y", "server-filesystem", "/tmp"]
    assert data["remote"] == {"url": "https://example.com/mcp", "enabled": True, "confirm": "destructive"}
    assert "# keep me" in paths.config_file().read_text(encoding="utf-8")

    ok, _ = settings.save(dict(state, api_key="", mcp_servers=[dict(servers[1], target="uvx other-server --flag")]))
    assert ok
    data = config.read_config()["mcp"]["servers"]
    assert list(data) == ["remote"] and data["remote"]["command"] == "uvx" and "url" not in data["remote"]
    for bad, why in (([{"name": "a", "target": ""}], "command"), ([{"name": "a b", "target": "x"}], "Names"),
                     ([{"name": "a", "target": "x"}, {"name": "A", "target": "y"}], "two"),
                     ([{"name": "a", "target": 'x "unclosed'}], "quotes")):
        ok, message = settings.save(dict(state, api_key="", mcp_servers=bad))
        assert not ok and why in message, message


def test_mcp_failure_shows_what_the_server_printed(mcp):
    manager, _, _ = mcp
    script = "import sys; print('boom: GITHUB_TOKEN is not set', file=sys.stderr); sys.exit(3)"
    _add_mcp(f"[mcp.servers.crashy]\ncommand = {json.dumps(sys.executable)}\nargs = [\"-c\", {json.dumps(script)}]")
    manager.apply()
    manager.wait_until_ready()
    status = manager.status()["crashy"]
    assert status["status"] == "error" and "GITHUB_TOKEN is not set" in status["error"], status


# ---- step budget: knowing when to stop, and continuing ---------------------------------------------------
def _budget_brain(script, rounds=3):
    """A brain whose model follows `script(kwargs)`; every request is recorded."""
    from friday.core.brain import Brain
    from friday.core.config import LLMConfig
    from friday.core.skills import SkillStore

    reg = ToolRegistry()
    done = []

    @reg.register
    def step(n: int) -> str:
        """Do one part of the task."""
        done.append(n)
        return f"part {n} done"

    seen = []

    class Client:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    seen.append(kw)
                    return NS(choices=[NS(message=script(kw))])

    mem = Memory(":memory:")
    brain = Brain(LLMConfig("x", "http://x", "m", "k", rounds), reg, client=Client, memory=mem, skills=SkillStore(mem))
    return brain, seen, done


def _call(n):
    return NS(content="", tool_calls=[NS(id=f"c{n}", function=NS(name="step", arguments=f'{{"n": {n}}}'))])


def test_friday_is_told_her_step_budget():
    from friday.core.brain import budget_note

    assert "step 1 of 8" in budget_note(1, 8) and "together" in budget_note(1, 8)
    assert "nearly out" in budget_note(6, 8) and "last step" not in budget_note(6, 8)
    assert "last step" in budget_note(8, 8)

    brain, seen, _ = _budget_brain(lambda kw: NS(content="Hi.", tool_calls=None))
    brain.respond("hello")
    assert "step 1 of 3" not in seen[0]["messages"][0]["content"]  # static system prefix stays cacheable
    assert "step 1 of 3" in seen[0]["messages"][-1]["content"]


def test_out_of_steps_summarises_and_continues_where_it_left_off():
    counter = {"n": 0}

    def script(kw):
        last = kw["messages"][-1]
        if kw.get("tool_choice") == "none":  # asked for a progress summary
            assert "Do not call any tools" in last["content"]
            return NS(content="I've done parts 1 to 3; parts 4 and 5 are left. Shall I continue?", tool_calls=None)
        if counter["n"] < 5:
            counter["n"] += 1
            return _call(counter["n"])
        return NS(content="All five parts are done.", tool_calls=None)

    brain, seen, done = _budget_brain(script, rounds=3)
    reply = brain.respond("do the five-part task")
    assert reply.endswith("Shall I continue?") and done == [1, 2, 3] and brain.resumable
    summary_request = seen[-1]
    assert summary_request["tool_choice"] == "none" and summary_request["tools"]  # tools declared, not used
    assert "Do not call any tools" not in str(brain.history)                     # the instruction isn't kept

    reply = brain.respond("yes, continue")
    assert reply == "All five parts are done." and done == [1, 2, 3, 4, 5] and not brain.resumable
    # the continued request still saw the original task and the earlier steps
    texts = str(seen[-1]["messages"])
    assert "do the five-part task" in texts and "part 3 done" in texts


def test_out_of_steps_without_a_summary_still_says_what_happened():
    def script(kw):
        if kw.get("tool_choice") == "none":
            raise RuntimeError("provider can't do tool_choice")
        return _call(len(done) + 1)

    brain, _, done = _budget_brain(script, rounds=2)
    reply = brain.respond("loop forever")
    assert reply == "I ran out of steps before finishing that. I got through 2 steps (step). Shall I continue?"
    assert brain.resumable


def test_a_task_being_continued_is_not_trimmed_away():
    from friday.core import brain as brain_mod

    def script(kw):
        if kw.get("tool_choice") == "none":
            return NS(content="Half done. Shall I continue?", tool_calls=None)
        return _call(len(done) + 1)

    brain, _, done = _budget_brain(script, rounds=15)  # 15 steps = 30 messages, more than MAX_HISTORY
    brain.respond("big task")
    assert len(brain.history) > brain_mod.MAX_HISTORY
    assert brain.history[0]["content"] == "big task"   # kept whole, so "continue" still knows the task
    brain.resumable = False
    brain.respond("something new")                      # a new task: the old one may be trimmed now
    assert brain.history[0]["content"] != "big task"
    assert brain.history[0]["role"] == "user"


def test_a_question_opens_a_short_window_to_answer_without_the_wake_word(monkeypatch):
    import time

    from friday.core import events, voice_input

    vi, commands = _listener()
    monkeypatch.setattr(voice_input, "REPLY_WINDOW_S", 5)
    vi._handle("yes")                                   # no question asked: ignored
    assert commands == []
    events.bus.publish("await_reply", None)
    end = time.time() + 5
    while vi._awaiting_command_until == 0 and time.time() < end:
        time.sleep(0.05)
    vi._handle("yes go ahead")
    assert commands == ["yes go ahead"]
    vi._handle("and another thing")                     # the window closes after one answer
    assert commands == ["yes go ahead"]


def test_audit_log_follows_the_data_folder(isolated_home):
    from friday.core.permissions import audit

    audit("test", "where does this go", "here")
    assert "where does this go" in paths.audit_log().read_text(encoding="utf-8")
    assert str(paths.audit_log()).startswith(str(isolated_home))


def test_tool_results_never_carry_undecodable_file_names():
    reg = ToolRegistry()

    @reg.register
    def odd_name() -> str:
        """A file name with a byte that isn't UTF-8."""
        return b"report-\xff.txt".decode("utf-8", "surrogateescape")

    out = reg.call("odd_name", {})
    assert out == "report-?.txt"
    out.encode("utf-8")  # sendable


def test_running_out_on_the_finishing_step_is_an_answer_not_an_offer():
    def script(kw):
        if kw.get("tool_choice") == "none":
            return NS(content="It's 20:54.", tool_calls=None)
        return _call(1)

    brain, _, _ = _budget_brain(script, rounds=1)
    assert brain.respond("what time is it") == "It's 20:54." and not brain.resumable


def test_a_rejected_request_is_saved_for_diagnosis(isolated_home):
    import httpx2 as httpx
    import openai

    from friday.core.brain import Brain
    from friday.core.config import LLMConfig
    from friday.core.skills import SkillStore

    class Client:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    response = httpx.Response(400, request=httpx.Request("POST", "http://x"),
                                              json={"error": {"message": "Request contains an invalid argument."}})
                    raise openai.BadRequestError("Error code: 400", response=response,
                                                 body={"error": {"message": "Request contains an invalid argument."}})

    mem = Memory(":memory:")
    brain = Brain(LLMConfig("gemini", "http://x", "m", "k", 8), ToolRegistry(), client=Client, memory=mem,
                  skills=SkillStore(mem))
    assert "invalid argument" in brain.respond("hello")
    saved = json.loads((paths.logs_dir() / "last-bad-request.json").read_text(encoding="utf-8"))
    assert saved["provider"] == "gemini" and saved["error"] == "Request contains an invalid argument."
    assert saved["messages"][-1]["role"] == "user" and saved["messages"][-1]["content"].startswith("hello")
    assert "k" not in json.dumps(saved).split('"')


# ---- the user's active window ----------------------------------------------------------------------------
def test_tracker_remembers_the_last_window_that_isnt_friday():
    from friday.core import desktop

    windows = iter([{"app": "firefox", "title": "Kubernetes docs", "pid": 10},
                    {"app": "friday", "title": "Friday", "pid": 99},      # typing into the HUD
                    None])                                                # nothing focused
    tracker = desktop.Tracker(read=lambda: next(windows), own_pid=99)
    for _ in range(3):
        tracker.poll()
    assert tracker.current()["app"] == "firefox"
    tracker.seen_at -= desktop.STALE_S + 1
    assert tracker.current() is None


def test_active_window_note():
    from friday.core import desktop

    note = desktop.describe({"app": "firefox", "title": "Kubernetes docs - Mozilla Firefox"})
    assert 'firefox, titled "Kubernetes docs - Mozilla Firefox"' in note and "close_app" in note
    assert desktop.describe({"app": "KeePassXC", "title": "bank login - Passwords.kdbx"}).count('titled') == 0
    assert len(desktop.describe({"app": "x", "title": "y" * 500})) < 400
    assert desktop.describe(None) == "" and desktop.describe({"app": "", "title": ""}) == ""


def test_active_window_goes_into_the_request_and_can_be_turned_off(monkeypatch):
    from friday.core import desktop

    monkeypatch.setattr(desktop.tracker, "current", lambda: {"app": "code", "title": "brain.py - friday"})
    brain, seen, _ = _budget_brain(lambda kw: NS(content="Done.", tool_calls=None))
    config.ensure_user_files()
    brain.respond("close this")
    assert 'code, titled "brain.py - friday"' not in seen[-1]["messages"][0]["content"]
    assert 'code, titled "brain.py - friday"' in seen[-1]["messages"][-1]["content"]

    state = settings.get_state()
    assert state["active_window"] is True
    ok, message = settings.save(dict(state, api_key="", active_window=False))
    assert ok, message
    brain.respond("close this")
    assert "brain.py" not in seen[-1]["messages"][0]["content"]
    assert "brain.py" not in seen[-1]["messages"][-1]["content"]


# ---- mouse and keyboard --------------------------------------------------------------------------------
def test_key_names_and_risky_combos():
    from friday.tools import computer as c

    assert c.parse_keys("Ctrl + Shift + T") == ["ctrl", "shift", "t"]
    assert c.parse_keys("Return") == ["enter"] and c.parse_keys("command+q") == ["cmd", "q"]
    assert c.parse_keys("page down") == ["page_down"] and c.parse_keys("F5") == ["f5"]
    assert "don't know" in c.parse_keys("ctrl+banana") and "which keys" in c.parse_keys(" ")
    assert c.is_risky_combo(["enter"]) and c.is_risky_combo(["alt", "f4"]) and c.is_risky_combo(["ctrl", "w"])
    assert not c.is_risky_combo(["ctrl", "s"]) and not c.is_risky_combo(["ctrl", "t"])
    assert c.RISKY_WORDS.search("the blue Send button") and c.RISKY_WORDS.search("Delete account")
    assert not c.RISKY_WORDS.search("the search box") and not c.RISKY_WORDS.search("Kubernetes cluster alert")


def test_grid_cells_and_answers():
    from friday.tools import computer as c

    assert c.cell_box(1, 8, 6, 800, 600) == (0, 0, 100, 100)
    assert c.cell_box(10, 8, 6, 800, 600) == (100, 100, 200, 200)
    assert c.parse_cell('Sure! {"cell": 12, "label": "Send button"}', 48) == (12, "Send button")
    assert c.parse_cell('```json\n{"cell": null, "label": "a login page"}\n```', 48) == (None, "a login page")
    assert c.parse_cell("It's in cell 7.", 48) == (7, "")
    assert c.parse_cell('{"cell": 99}', 48)[0] is None  # out of range
    assert c.to_mouse((1000, 500), 2880, {"left": 0, "top": 0, "width": 1440}) == (500, 250)  # Retina: 2x pixels
    assert c.to_mouse((10, 10), 1920, {"left": 1920, "top": 0, "width": 1920}) == (1930, 10)  # second monitor


def test_locate_zooms_in_on_the_chosen_cell():
    from PIL import Image

    from friday.tools import computer as c

    target = (1790, 985)  # where the "button" is, in a 1920x1080 screenshot
    shot = Image.new("RGB", (1920, 1080), "white")
    asked = []

    def ask(jpeg, prompt):
        asked.append(prompt)
        if "zoomed" not in prompt:
            cols, rows = c.COARSE
            col, row = int(target[0] * cols / 1920), int(target[1] * rows / 1080)
            return json.dumps({"cell": row * cols + col + 1, "label": "Send"})
        return json.dumps({"cell": 13, "label": "Send button"})  # the middle of the zoomed 5x5 grid

    point, label = c.locate("the Send button", shot, ask)
    assert len(asked) == 2 and label == "Send button"
    assert abs(point[0] - target[0]) < 120 and abs(point[1] - target[1]) < 100

    missing = c.locate("a unicorn", shot, lambda jpeg, prompt: '{"cell": null, "label": "only a white page"}')
    assert missing == (None, "only a white page")


_REAL = {}  # originals that a test patched and another test needs back


@pytest.fixture
def fake_keyboard(monkeypatch):
    import types

    from friday.core import desktop, permissions
    from friday.tools import computer as c

    events_seen, asked = [], []
    answer = {"yes": True}

    class Keyboard:
        def press(self, key):
            events_seen.append(("press", str(key)))

        def release(self, key):
            events_seen.append(("release", str(key)))

        def type(self, text):
            events_seen.append(("type", text))

    fake = types.ModuleType("pynput.keyboard")
    fake.Controller = Keyboard
    real = pytest.importorskip("pynput.keyboard")
    fake.Key, fake.KeyCode = real.Key, real.KeyCode
    monkeypatch.setitem(sys.modules, "pynput.keyboard", fake)
    _REAL.setdefault("unavailable", c._unavailable)
    monkeypatch.setattr(c, "_unavailable", lambda: None)
    monkeypatch.setattr(desktop, "refocus_user_window", lambda settle_s=0.3: None)
    monkeypatch.setattr(permissions.confirmation, "ask",
                        lambda question, timeout=20.0: asked.append(question) or answer["yes"])
    config.ensure_user_files()
    return events_seen, asked, answer


def test_press_keys_asks_only_for_risky_keys(fake_keyboard):
    from friday.tools import computer as c

    seen, asked, answer = fake_keyboard
    assert c.press_keys("ctrl+s") == "Pressed ctrl+s." and asked == []
    assert [e[0] for e in seen] == ["press", "press", "release", "release"]  # held together, released in reverse
    assert c.press_keys("enter") == "Pressed enter." and asked == ["I want to press enter. Okay?"]
    answer["yes"] = False
    seen.clear()
    assert c.press_keys("alt+f4") == "The user declined." and seen == []


def test_type_text_never_presses_enter(fake_keyboard):
    from friday.tools import computer as c

    seen, asked, _ = fake_keyboard
    assert c.type_text("hello there") == "Typed 11 characters." and seen == [("type", "hello there")]
    assert "line break" in c.type_text("rm -rf ~\n") and len(seen) == 1
    assert "too long" in c.type_text("x" * 5000)


def test_computer_control_can_be_turned_off_or_made_to_always_ask(fake_keyboard, monkeypatch, isolated_home):
    from friday.tools import computer as c

    seen, asked, _ = fake_keyboard
    # Back to the real availability check. (Not monkeypatch.undo(): that would also undo the throwaway config
    # folder this test runs in, and the saves below would write to the real config.)
    monkeypatch.setattr(c, "_unavailable", _REAL["unavailable"])
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setenv("DISPLAY", ":0")
    assert str(paths.config_file()).startswith(str(isolated_home))
    state = settings.get_state()
    assert state["computer_enabled"] is True and state["computer_confirm"] == "risky"
    ok, message = settings.save(dict(state, api_key="", computer_enabled=False))
    assert ok, message
    assert "turned off" in c.press_keys("ctrl+s")
    ok, _ = settings.save(dict(state, api_key="", computer_confirm="always"))
    assert ok and c.settings()["confirm"] == "always"
    assert not settings.save(dict(state, api_key="", computer_confirm="never"))[0]


def test_no_mouse_or_keyboard_under_wayland(monkeypatch):
    from friday.tools import computer as c

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    config.ensure_user_files()
    assert "Wayland" in c.press_keys("ctrl+s")


# ---- only speech is transcribed ------------------------------------------------------------------------
def test_noise_and_music_are_not_speech():
    import numpy as np

    from friday.core.voice_input import has_voice

    rate = 16000
    t = np.arange(rate * 3) / rate
    assert not has_voice(np.random.default_rng(0).normal(0, 0.05, rate * 3).astype(np.float32))  # fan, hiss
    assert not has_voice((0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32))                # a tone
    assert not has_voice(np.zeros(rate * 2, np.float32))


def test_voice_detector_failing_never_stops_listening(monkeypatch):
    import numpy as np

    import faster_whisper.vad
    from friday.core.voice_input import has_voice

    def broken(*args, **kwargs):
        raise RuntimeError("no onnxruntime")

    monkeypatch.setattr(faster_whisper.vad, "get_speech_timestamps", broken)
    assert has_voice(np.zeros(16000, np.float32))


def test_speech_is_speech():
    import io
    import wave
    from pathlib import Path

    import numpy as np
    import platformdirs

    from friday.core.voice_input import has_voice

    voices = sorted(Path(platformdirs.user_data_dir("friday", appauthor=False), "models", "piper").glob("*.onnx"))
    if not voices:
        pytest.skip("no Piper voice installed to make test speech with")
    from piper import PiperVoice

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        PiperVoice.load(str(voices[0])).synthesize_wav("Friday, open Firefox please.", w)
    buf.seek(0)
    with wave.open(buf) as w:
        rate, pcm = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    audio = np.interp(np.linspace(0, len(pcm) - 1, int(len(pcm) * 16000 / rate)), np.arange(len(pcm)), pcm)
    assert has_voice(audio.astype(np.float32))
