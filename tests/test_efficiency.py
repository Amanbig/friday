"""Tests for token efficiency, prompt-cache stability, tool routing, usage telemetry, and Skydive-style desktop tools."""
from __future__ import annotations

import json
from types import SimpleNamespace as NS

from friday.core import prompt, tool_router, usage, vision
from friday.core.brain import Brain
from friday.core.config import LLMConfig
from friday.core.memory import Memory
from friday.core.skills import SkillStore
from friday.core.tools import ToolRegistry
from friday.tools import computer


def _make_big_registry() -> ToolRegistry:
    reg = ToolRegistry()
    names = [
        ("run_shell", "Run a shell command."),
        ("open_app", "Launch an application."),
        ("open_url", "Open a web URL."),
        ("web_search", "Search the web."),
        ("look_at_screen", "Look at the screen."),
        ("click", "Click something on screen."),
        ("type_text", "Type text."),
        ("press_keys", "Press keyboard shortcuts."),
        ("desktop_actions", "Run a batch of desktop UI actions."),
        ("load_tools", "Find and activate additional tools by keyword."),
        ("set_timer", "Set a countdown timer or reminder."),
        ("list_timers", "List running timers."),
        ("cancel_timers", "Cancel a timer."),
        ("get_weather", "Check current weather and forecast."),
        ("calculate", "Evaluate a math expression."),
        ("find_files", "Find files by name."),
        ("remember", "Save a fact about the user."),
        ("save_skill", "Save a reusable skill."),
        ("mcp_github_create_issue", "Create a GitHub issue."),
        ("mcp_slack_post_message", "Post a message to Slack."),
    ]
    for name, doc in names:
        def _make_fn(n, d):
            def fn(query: str = "") -> str:
                return f"{n}:{query}"
            fn.__name__ = n
            fn.__doc__ = d
            return fn
        reg.register(_make_fn(name, doc))
    return reg


def test_tool_router_selects_relevant_and_handles_mcp():
    reg = _make_big_registry()
    timer_tools = tool_router.select_tools(reg, "set a timer for 10 minutes")
    assert {"set_timer", "list_timers", "cancel_timers", "load_tools"} <= set(timer_tools)
    assert "get_weather" not in timer_tools
    assert "mcp_github_create_issue" not in timer_tools

    gh_tools = tool_router.select_tools(reg, "open a github issue for this bug")
    assert "mcp_github_create_issue" in gh_tools
    assert "mcp_slack_post_message" not in gh_tools

    # Small registries bypass routing completely.
    small = ToolRegistry()
    @small.register
    def ping() -> str:
        """Ping."""
        return "pong"
    assert tool_router.select_tools(small, "anything") == ["ping"]


def test_prompt_prefix_stays_static_across_steps():
    seen = []

    class Client:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    seen.append(kw)
                    if len(seen) == 1:
                        return NS(choices=[NS(message=NS(
                            content=None,
                            tool_calls=[NS(id="t1", function=NS(name="run_shell", arguments='{"query": "ls"}'))],
                        ))], usage=NS(prompt_tokens=100, completion_tokens=10, total_tokens=110))
                    return NS(choices=[NS(message=NS(content="Done.", tool_calls=None))],
                              usage=NS(prompt_tokens=120, completion_tokens=5, total_tokens=125,
                                       prompt_tokens_details=NS(cached_tokens=96)))

    reg = _make_big_registry()
    mem = Memory(":memory:")
    brain = Brain(LLMConfig("openai", "http://x", "gpt-4o-mini", "k", 6), reg, client=Client, memory=mem,
                  skills=SkillStore(mem))
    assert brain.respond("run ls") == "Done."
    assert len(seen) == 2
    # System prompt AND tool list must be byte-identical across steps for prompt caching.
    assert seen[0]["messages"][0]["content"] == seen[1]["messages"][0]["content"]
    assert "Now:" not in seen[0]["messages"][0]["content"]
    assert "step 1 of" not in seen[0]["messages"][0]["content"]
    assert [t["function"]["name"] for t in seen[0]["tools"]] == [t["function"]["name"] for t in seen[1]["tools"]]
    # Volatile notes appear at the tail of each request copy only.
    assert prompt.current_time_note() in seen[0]["messages"][-1]["content"]
    assert "step 2 of 6" in seen[1]["messages"][-1]["content"]
    # Self-history remains clean of transient budget text.
    assert "step 2 of 6" not in json.dumps(brain.history)
    snap = usage.tracker.turn_snapshot()
    assert snap["prompt_tokens"] == 220 and snap["cached_tokens"] == 96 and snap["completion_tokens"] == 15


def test_load_tools_activates_extra_tools_mid_task():
    seen = []

    class Client:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    seen.append(kw)
                    if len(seen) == 1:
                        return NS(choices=[NS(message=NS(
                            content=None,
                            tool_calls=[NS(id="l1", function=NS(name="load_tools", arguments='{"query": "weather"}'))],
                        ))])
                    return NS(choices=[NS(message=NS(content="Ready.", tool_calls=None))])

    reg = _make_big_registry()
    mem = Memory(":memory:")
    brain = Brain(LLMConfig("openai", "http://x", "m", "k", 4), reg, client=Client, memory=mem,
                  skills=SkillStore(mem))
    brain.respond("check something outside")
    step1 = {t["function"]["name"] for t in seen[0]["tools"]}
    step2 = {t["function"]["name"] for t in seen[1]["tools"]}
    assert "get_weather" not in step1
    assert "get_weather" in step2


def test_history_compaction_and_repeat_call_guard():
    big_text = "line of output " * 100  # 1500 chars
    calls = {"n": 0}

    def run_cmd(arg: str) -> str:
        """Run a command."""
        calls["n"] += 1
        return "Error: permission denied" if arg == "bad" else big_text

    reg = ToolRegistry()
    reg.register(run_cmd)
    mem = Memory(":memory:")

    step = {"i": 0}
    seen_requests = []

    class Client:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    seen_requests.append(kw)
                    step["i"] += 1
                    seq = [
                        ("c1", '{"arg": "ok1"}'),
                        ("c2", '{"arg": "ok1"}'),  # repeat exact call -> triggers guard
                        ("c3", '{"arg": "bad"}'),  # error -> never compacted
                        ("c4", '{"arg": "ok2"}'),
                    ]
                    if step["i"] <= len(seq):
                        cid, arg = seq[step["i"] - 1]
                        return NS(choices=[NS(message=NS(
                            content=None, tool_calls=[NS(id=cid, function=NS(name="run_cmd", arguments=arg))],
                        ))])
                    return NS(choices=[NS(message=NS(content="Finished.", tool_calls=None))])

    brain = Brain(LLMConfig("openai", "http://x", "m", "k", 8), reg, client=Client, memory=mem,
                  skills=SkillStore(mem))
    assert brain.respond("do work") == "Finished."
    # Right after the repeated call (step 2 -> request 3), the model saw the repeat guard note.
    assert "repeated identical call" in seen_requests[2]["messages"][-1]["content"]
    # After the turn ends, older large outputs are compacted while errors and recent outputs stay verbatim.
    tool_msgs = [m["content"] for m in brain.history if m["role"] == "tool"]
    assert "compacted: 1500 chars" in tool_msgs[0]
    assert "compacted: 1594 chars" in tool_msgs[1]
    assert tool_msgs[2] == "Error: permission denied"  # errors preserved verbatim
    assert tool_msgs[3] == big_text  # most recent output kept verbatim


def test_extract_usage_supports_openai_and_deepseek_formats():
    openai_resp = NS(usage=NS(prompt_tokens=200, completion_tokens=40, total_tokens=240,
                              prompt_tokens_details=NS(cached_tokens=150)))
    assert usage.extract_usage(openai_resp) == {
        "prompt_tokens": 200, "completion_tokens": 40, "cached_tokens": 150, "total_tokens": 240,
    }
    deepseek_chunk = {"usage": {"prompt_tokens": 100, "completion_tokens": 20, "prompt_cache_hit_tokens": 80}}
    assert usage.extract_usage(deepseek_chunk) == {
        "prompt_tokens": 100, "completion_tokens": 20, "cached_tokens": 80, "total_tokens": 120,
    }
    assert usage.extract_usage(NS(usage=None)) == {}


def test_vision_frame_diff_and_screen_cache():
    from PIL import Image, ImageDraw

    img1 = Image.new("RGB", (640, 360), "white")
    img2 = Image.new("RGB", (640, 360), "white")
    img3 = Image.new("RGB", (640, 360), "white")
    ImageDraw.Draw(img3).rectangle([320, 180, 600, 340], fill="black")

    t1, t2, t3 = vision.thumbnail(img1), vision.thumbnail(img2), vision.thumbnail(img3)
    ratio_same, bbox_same = vision.frame_diff(t1, t2)
    assert ratio_same == 0.0 and bbox_same is None
    ratio_chg, bbox_chg = vision.frame_diff(t1, t3)
    assert 0.1 < ratio_chg < 0.5 and bbox_chg is not None and bbox_chg[0] >= 0.4

    cache = vision.ScreenCache()
    cache.store_answer("what error is showing?", t1, "No errors.")
    assert cache.cached_answer("What error is showing?", t2) == "No errors."
    assert cache.cached_answer("What error is showing?", t3) is None
    assert cache.cached_answer("different question?", t2) is None


def test_locate_single_pass_direct_coordinates():
    from PIL import Image

    shot = Image.new("RGB", (1000, 500), "white")
    calls = []

    def ask_xy(jpeg, prompt_text):
        calls.append(prompt_text)
        return '{"x": 250, "y": 500, "label": "Submit"}'

    pt, label = computer.locate("Submit", shot, ask_xy)
    assert len(calls) == 1 and pt == (250.0, 250.0) and label == "Submit"

    calls.clear()
    def ask_box(jpeg, prompt_text):
        calls.append(prompt_text)
        return '{"box": [100, 200, 300, 400], "label": "OK"}'

    pt2, label2 = computer.locate("OK", shot, ask_box)
    assert len(calls) == 1 and pt2 == (200.0, 150.0) and label2 == "OK"


def test_desktop_actions_batches_steps_and_stops_on_failure(monkeypatch):
    from PIL import Image, ImageDraw

    frames = [Image.new("RGB", (320, 180), "white")]
    after = Image.new("RGB", (320, 180), "white")
    ImageDraw.Draw(after).rectangle([10, 10, 200, 120], fill="black")
    frames.append(after)
    idx = {"n": 0}

    def fake_shot():
        img = frames[min(idx["n"], len(frames) - 1)]
        idx["n"] += 1
        return img, {"left": 0, "top": 0, "width": 320, "height": 180}

    done = []
    monkeypatch.setattr(computer, "_unavailable", lambda: None)
    monkeypatch.setattr(computer, "_screenshot", fake_shot)
    monkeypatch.setattr(computer, "type_text", lambda text: done.append(("type", text)) or f"Typed {len(text)} characters.")
    monkeypatch.setattr(computer, "press_keys", lambda keys: done.append(("press", keys)) or f"Pressed {keys}.")
    monkeypatch.setattr(computer, "scroll", lambda d, a: done.append(("scroll", d, a)) or f"Scrolled {d}.")
    monkeypatch.setattr(computer, "BATCH_SETTLE_S", 0.0)

    out = computer.desktop_actions(json.dumps([
        {"action": "type", "text": "hello"},
        {"action": "press", "keys": "enter"},
        {"action": "scroll", "direction": "down", "amount": 3},
    ]))
    assert done == [("type", "hello"), ("press", "enter"), ("scroll", "down", 3)]
    assert "Screen changed" in out

    # Stops immediately on unknown action / failure.
    done.clear()
    out2 = computer.desktop_actions(json.dumps([
        {"action": "type", "text": "first"},
        {"action": "bogus"},
        {"action": "press", "keys": "enter"},
    ]))
    assert done == [("type", "first")] and "unknown action" in out2


def test_a11y_role_normalization_and_matching():
    from friday.core import a11y

    assert a11y.normalize_role("push button") == "button"
    assert a11y.normalize_role("ControlType.Hyperlink") == "link"
    assert a11y.normalize_role("AXTextField") == "textbox"
    assert a11y.normalize_role("page tab") == "tab"

    elems = [
        a11y.UIElement("Send", "button", (900, 600, 980, 640), "atspi"),
        a11y.UIElement("Send feedback to support", "link", (100, 600, 300, 620), "atspi"),
        a11y.UIElement("Search", "textbox", (200, 40, 600, 80), "uia"),
        a11y.UIElement("Sign in", "link", (1100, 20, 1180, 50), "ax"),
        # Duplicate controls far apart -> ambiguous.
        a11y.UIElement("Delete", "button", (100, 100, 180, 130), "atspi"),
        a11y.UIElement("Delete", "button", (500, 400, 580, 430), "atspi"),
        # Nested duplicate at nearly same center -> picks smaller inner element.
        a11y.UIElement("Save", "menu", (300, 200, 420, 260), "atspi"),
        a11y.UIElement("Save", "button", (310, 210, 400, 245), "atspi"),
    ]

    hit, reason = a11y.match_target("the Send button", elems)
    assert hit is not None and reason == "matched" and hit.name == "Send" and hit.center == (940, 620)

    search, _ = a11y.match_target("search box", elems)
    assert search is not None and search.role == "textbox" and search.center == (400, 60)

    # Ambiguous target refuses to guess and falls back to vision.
    assert a11y.match_target("Delete button", elems) == (None, "ambiguous")

    # Nested same-spot duplicate picks the tighter button.
    save, reason = a11y.match_target("Save button", elems)
    assert save is not None and reason == "matched" and save.role == "button"

    # Visual/ordinal queries bypass OS probing completely.
    called = []
    res, why = a11y.find_element("the second result", reader=lambda w: called.append(w) or elems)
    assert res is None and why == "visual_query" and called == []

    # Quoted exact label overrides visual word check.
    q_hit, q_why = a11y.find_element('click "Sign in"', reader=lambda w: elems)
    assert q_hit is not None and q_why == "matched" and q_hit.name == "Sign in"


def test_a11y_json_parser_filters_invalid_entries():
    from friday.core import a11y

    raw = 'noise line\n' + json.dumps([
        {"name": "OK", "role": "push button", "bounds": [10, 20, 90, 50]},
        {"name": "", "role": "button", "bounds": [10, 20, 90, 50]},
        {"name": "Zero", "role": "button", "bounds": [10, 20, 10, 50]},
        {"name": "BadBounds", "role": "button", "bounds": [1, 2]},
    ])
    parsed = a11y._parse_json_elements(raw, "atspi")
    assert len(parsed) == 1 and parsed[0].name == "OK" and parsed[0].role == "button"


def test_click_uses_a11y_first_without_vision_and_respects_confirm(monkeypatch):
    import sys
    import types

    from friday.core import a11y, desktop, permissions

    mouse_events = []
    asked = []
    allow = {"yes": True}

    class FakeMouse:
        position = (0, 0)

        def click(self, btn, count):
            mouse_events.append((self.position, str(btn), count))

    fake_mouse_mod = types.SimpleNamespace(Button=types.SimpleNamespace(left="left", right="right"), Controller=FakeMouse)
    fake_pynput = types.SimpleNamespace(mouse=fake_mouse_mod)
    monkeypatch.setitem(sys.modules, "pynput", fake_pynput)
    monkeypatch.setitem(sys.modules, "pynput.mouse", fake_mouse_mod)
    monkeypatch.setattr(computer, "_unavailable", lambda: None)
    monkeypatch.setattr(computer, "_screenshot", lambda: (_ for _ in ()).throw(RuntimeError("no vision shot needed")))
    monkeypatch.setattr(computer, "settings", lambda data=None: {"enabled": True, "confirm": "risky", "prefer_accessibility": True})
    monkeypatch.setattr(desktop, "refocus_user_window", lambda: None)
    monkeypatch.setattr(desktop.tracker, "current", lambda: {"app": "firefox", "pid": 123})
    monkeypatch.setattr(permissions, "authorize", lambda msg, *a, **kw: asked.append(msg) or allow["yes"])
    monkeypatch.setattr(computer, "authorize", lambda msg, *a, **kw: asked.append(msg) or allow["yes"])

    send_btn = a11y.UIElement("Send", "button", (100, 200, 180, 240), "atspi")
    monkeypatch.setattr(a11y, "find_element", lambda target, window=None: (send_btn, "matched"))

    # Works with zero vision calls and still asks before risky click ("Send").
    usage.tracker.start_turn()
    out = computer.click("the Send button")
    assert "[a11y]" in out and len(asked) == 1 and "Send" in asked[0]
    assert mouse_events == [((140, 220), "left", 1)]
    assert usage.tracker.turn_snapshot()["a11y_hits"] == 1
    assert usage.tracker.turn_snapshot()["vision_calls"] == 0

    # Declined risky click does not move/click mouse.
    mouse_events.clear()
    allow["yes"] = False
    assert computer.click("the Send button") == "The user declined."
    assert mouse_events == []

    # When a11y misses and no vision model is set, reports the clear combined error.
    monkeypatch.setattr(a11y, "find_element", lambda target, window=None: (None, "no_match"))
    from friday.core import config as cfg_mod
    monkeypatch.setattr(cfg_mod, "load_llm_config", lambda: LLMConfig("deepseek", "http://x", "m", "k", 4, vision_model=""))
    assert "accessibility" in computer.click("mystery icon").lower()


def test_a11y_linux_probe_never_raises():
    from friday.core import a11y

    res = a11y.read_elements({"app": "__nonexistent_test_app__", "pid": 999999})
    assert isinstance(res, list)


def test_model_router_classifies_and_escalates():
    from friday.core import model_router

    assert model_router.is_active("gpt-4o-mini", "gpt-4o")
    assert not model_router.is_active("", "gpt-4o")
    assert not model_router.is_active("gpt-4o", "gpt-4o")

    assert model_router.classify_tier("what time is it")[0] == "fast"
    assert model_router.classify_tier("set volume to 40 percent")[0] == "fast"
    assert model_router.classify_tier("weather in Tokyo")[0] == "fast"

    assert model_router.classify_tier("debug why my docker container keeps crashing")[0] == "strong"
    assert model_router.classify_tier("write a script to rename photos")[0] == "strong"
    assert model_router.classify_tier("open it", continuing=True)[0] == "strong"
    assert model_router.classify_tier("x " * 110)[0] == "strong"

    assert model_router.should_escalate("fast", 1, tool_failed=False) == (False, "")
    assert model_router.should_escalate("fast", 1, tool_failed=True) == (True, "tool_failed")
    assert model_router.should_escalate("fast", 2, repeated_call=True) == (True, "repeated_call")
    assert model_router.should_escalate("fast", 3) == (True, "multi_step")
    assert model_router.should_escalate("strong", 5, tool_failed=True) == (False, "")


def test_brain_routes_fast_escalates_on_failure_and_handles_missing_fast_model(isolated_home, monkeypatch):
    import httpx2 as httpx
    import openai

    from friday.core import config as cfg_mod

    # 1. Config picks up FRIDAY_FAST_MODEL cleanly.
    cfg_mod.ensure_user_files()
    monkeypatch.setenv("FRIDAY_FAST_MODEL", "mini-model")
    assert cfg_mod.load_llm_config().fast_model == "mini-model"

    models_called = []

    def tool_fn(kind: str) -> str:
        """Run action."""
        return "Error: boom" if kind == "fail" else "ok"

    reg = ToolRegistry()
    reg.register(tool_fn)
    mem = Memory(":memory:")

    mode = {"case": "simple"}

    class Client:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    models_called.append(kw["model"])
                    if mode["case"] == "simple":
                        return NS(choices=[NS(message=NS(content="4:00 PM.", tool_calls=None))])
                    if mode["case"] == "escalate":
                        if len(models_called) == 1:
                            return NS(choices=[NS(message=NS(
                                content=None,
                                tool_calls=[NS(id="e1", function=NS(name="tool_fn", arguments='{"kind": "fail"}'))],
                            ))])
                        return NS(choices=[NS(message=NS(content="Recovered.", tool_calls=None))])
                    if mode["case"] == "missing_fast" and kw["model"] == "gpt-4o-mini":
                        resp = httpx.Response(404, request=httpx.Request("POST", "http://x"),
                                              json={"error": {"message": "model not found"}})
                        raise openai.NotFoundError("404", response=resp, body={"error": {"message": "model not found"}})
                    return NS(choices=[NS(message=NS(content="Fallback ok.", tool_calls=None))])

    cfg = LLMConfig("openai", "http://x", "gpt-4o", "k", 6, fast_model="gpt-4o-mini", model_routing=True)
    brain = Brain(cfg, reg, client=Client, memory=mem, skills=SkillStore(mem))

    # Simple request stays on fast model.
    assert brain.respond("what time is it") == "4:00 PM."
    assert models_called == ["gpt-4o-mini"]
    assert usage.tracker.turn_snapshot()["fast_calls"] == 1
    assert usage.tracker.turn_snapshot()["strong_calls"] == 0

    # Complex request starts straight on strong model.
    models_called.clear()
    assert brain.respond("debug this traceback please") == "4:00 PM."
    assert models_called == ["gpt-4o"]

    # Tool failure escalates mid-turn from fast -> strong.
    models_called.clear()
    mode["case"] = "escalate"
    assert brain.respond("check status") == "Recovered."
    assert models_called == ["gpt-4o-mini", "gpt-4o"]
    snap = usage.tracker.turn_snapshot()
    assert snap["fast_calls"] == 1 and snap["strong_calls"] == 1 and snap["escalations"] == 1
    assert "fast 1/strong 1, 1 esc" in usage.tracker.format_line(snap)

    # Unavailable fast_model (404) falls back to strong and disables fast_model for the session.
    models_called.clear()
    mode["case"] = "missing_fast"
    assert brain.respond("hello") == "Fallback ok."
    assert models_called == ["gpt-4o-mini", "gpt-4o"]
    models_called.clear()
    assert brain.respond("hello again") == "Fallback ok."
    assert models_called == ["gpt-4o"]


def test_settings_round_trip_for_routing_and_accessibility(isolated_home):
    from friday.core import config as cfg_mod
    from friday.core import settings

    cfg_mod.ensure_user_files()
    state = settings.get_state()
    assert state["model_routing"] is True
    assert state["tool_routing"] is True
    assert state["tool_top_k"] == 8
    assert state["prefer_accessibility"] is True
    assert state["providers"]["ollama"]["fast_model"] == ""

    # Validation rejects out-of-range tool_top_k.
    ok, msg = settings.save({"tool_top_k": 99})
    assert not ok and "0 and 30" in msg

    # Saving updates config.toml and clears fast_model cleanly when set back to "".
    ok, msg = settings.save({
        "provider": "ollama",
        "model": "qwen2.5:7b",
        "fast_model": "qwen2.5:3b",
        "model_routing": True,
        "tool_routing": False,
        "tool_top_k": 12,
        "prefer_accessibility": False,
    })
    assert ok, msg
    cfg = cfg_mod.read_config()
    assert cfg["providers"]["ollama"]["model"] == "qwen2.5:7b"
    assert cfg["providers"]["ollama"]["fast_model"] == "qwen2.5:3b"
    assert cfg["llm"]["tool_routing"] is False and cfg["llm"]["tool_top_k"] == 12
    assert cfg["computer"]["prefer_accessibility"] is False

    ok, msg = settings.save({"provider": "ollama", "model": "qwen2.5:7b", "fast_model": ""})
    assert ok, msg
    assert "fast_model" not in cfg_mod.read_config()["providers"]["ollama"]


def test_hud_style_settings_round_trip(isolated_home):
    from friday.core import config as cfg_mod
    from friday.core import settings

    cfg_mod.ensure_user_files()
    state = settings.get_state()
    assert state["hud_style"] == "reactor"
    assert set(state["hud_styles"]) == {"reactor", "orb", "compact", "minimal"}
    assert not settings.save({"hud_style": "neon_disco"})[0]
    for style in ("orb", "compact", "minimal", "reactor"):
        ok, msg = settings.save({"hud_style": style})
        assert ok, msg
        assert cfg_mod.ui_settings()["hud_style"] == style


def test_hud_label_and_name_round_trip(isolated_home):
    from friday.core import config as cfg_mod
    from friday.core import settings

    cfg_mod.ensure_user_files()
    state = settings.get_state()
    assert state["assistant_name"] == "F.R.I.D.A.Y"
    assert state["show_name"] is True and state["show_state"] is True and state["show_usage"] is True
    assert state["show_transcript"] is True
    assert not settings.save({"assistant_name": "X" * 30})[0]
    ok, msg = settings.save({
        "assistant_name": "JARVIS",
        "show_name": True,
        "show_state": False,
        "show_usage": False,
        "show_transcript": False,
    })
    assert ok, msg
    ui = cfg_mod.ui_settings()
    assert ui["assistant_name"] == "JARVIS"
    assert ui["show_name"] is True and ui["show_state"] is False
    assert ui["show_usage"] is False and ui["show_transcript"] is False
    # Clearing the name falls back cleanly to F.R.I.D.A.Y.
    assert settings.save({"assistant_name": "   "})[0]
    assert cfg_mod.ui_settings()["assistant_name"] == "F.R.I.D.A.Y"

    # Custom assistant_name also updates system prompt & personality identity.
    mem = Memory(":memory:")
    default_cfg = LLMConfig("openai", "http://x", "m", "k", 4, personality="You are FRIDAY: calm.", assistant_name="F.R.I.D.A.Y")
    default_prompt = Brain(default_cfg, ToolRegistry(), client=object(), memory=mem, skills=SkillStore(mem))._system_prompt()
    assert "You are Friday, the AI assistant from the Iron Man films" in default_prompt

    nova_cfg = LLMConfig("openai", "http://x", "m", "k", 4, personality="You are FRIDAY: calm.", assistant_name="N.O.V.A")
    nova_prompt = Brain(nova_cfg, ToolRegistry(), client=object(), memory=mem, skills=SkillStore(mem))._system_prompt()
    assert "You are NOVA, an AI assistant" in nova_prompt
    assert "You are NOVA: calm." in nova_prompt
    assert "Your name is NOVA" in nova_prompt
    assert "Iron Man" not in nova_prompt

    # Custom user system prompt also gets "You are Friday" replaced cleanly.
    custom_cfg = LLMConfig("openai", "http://x", "m", "k", 4, system_prompt="You are Friday, be concise.", assistant_name="Atlas")
    custom_prompt = Brain(custom_cfg, ToolRegistry(), client=object(), memory=mem, skills=SkillStore(mem))._system_prompt()
    assert "You are Atlas, be concise." in custom_prompt and "Your name is Atlas" in custom_prompt


def test_mcp_schema_compaction_keeps_param_named_title():
    from friday.core import mcp_client

    raw = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "CreateIssueArgs",
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "title": {"type": "string", "title": "Title", "examples": ["Bug"], "description": "x" * 400},
        },
        "required": ["title"],
    }
    cleaned = mcp_client.clean_schema(raw)
    assert "$schema" not in cleaned and "title" not in cleaned and "additionalProperties" not in cleaned
    # The actual parameter named "title" MUST survive!
    assert "title" in cleaned["properties"]
    prop = cleaned["properties"]["title"]
    assert "title" not in prop and "examples" not in prop
    assert len(prop["description"]) <= mcp_client.MAX_SCHEMA_DESC_CHARS


def test_everyday_ttl_cache_and_a11y_cache(monkeypatch):
    from friday.core import a11y
    from friday.tools import everyday

    everyday._TTL_CACHE.clear()
    fetches = {"n": 0}

    def fake_fetch(url, timeout=15):
        fetches["n"] += 1
        return "text/plain", f"hello #{fetches['n']}"

    monkeypatch.setattr(everyday, "_fetch", fake_fetch)
    assert everyday.read_webpage("https://example.com/a") == "hello #1"
    assert everyday.read_webpage("https://example.com/a") == "hello #1"
    assert fetches["n"] == 1

    # a11y short-TTL cache reuses active window tree across quick chained clicks.
    a11y.invalidate_cache()
    reads = {"n": 0}
    win = {"pid": 42, "app": "firefox", "title": "Docs"}
    fake_el = [a11y.UIElement("OK", "button", (10, 10, 60, 40), "atspi")]

    def fake_atspi(w):
        reads["n"] += 1
        return fake_el

    monkeypatch.setattr(a11y, "_read_atspi", fake_atspi)
    assert a11y.read_elements(win) == fake_el
    assert a11y.read_elements(win) == fake_el
    assert reads["n"] == 1
    assert a11y.read_elements({"pid": 99, "app": "code", "title": "app.py"}) == fake_el
    assert reads["n"] == 2


def test_max_turn_tokens_stops_loop_and_saves_in_settings(isolated_home):
    from friday.core import config as cfg_mod
    from friday.core import settings

    cfg_mod.ensure_user_files()
    assert not settings.save({"max_turn_tokens": -5})[0]
    ok, msg = settings.save({"max_turn_tokens": 12000})
    assert ok, msg
    assert cfg_mod.load_llm_config().max_turn_tokens == 12000

    calls = {"n": 0}

    def step_fn(n: int) -> str:
        """Step."""
        return f"done {n}"

    reg = ToolRegistry()
    reg.register(step_fn)
    mem = Memory(":memory:")

    class Client:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    calls["n"] += 1
                    if kw.get("tool_choice") == "none":
                        return NS(choices=[NS(message=NS(content="Hit token budget. Shall I continue?", tool_calls=None))])
                    return NS(
                        choices=[NS(message=NS(
                            content=None,
                            tool_calls=[NS(id=f"c{calls['n']}", function=NS(name="step_fn", arguments='{"n": 1}'))],
                        ))],
                        usage=NS(prompt_tokens=600, completion_tokens=50, total_tokens=650),
                    )

    brain = Brain(LLMConfig("openai", "http://x", "m", "k", 8, max_turn_tokens=500),
                  reg, client=Client, memory=mem, skills=SkillStore(mem))
    reply = brain.respond("run lots of steps")
    assert "token budget" in reply.lower() and brain.resumable
    assert calls["n"] == 2  # 1 work call (650 tok >= 500 cap) + 1 summary call





