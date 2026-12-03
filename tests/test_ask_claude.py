"""Tests for the CLAUDE command bridge (ask_claude), with a fake Anthropic client."""

import json
from types import SimpleNamespace

import pytest

from autocad_mcp import ask_claude
from autocad_mcp.server import mcp as server


def test_decode_utf8_and_bom():
    assert ask_claude.decode_text("﻿Vẽ phòng ngủ".encode("utf-8")) == "Vẽ phòng ngủ"


def test_decode_autocad_unicode_escapes():
    assert ask_claude.decode_text(rb"V\U+1EBD ph\U+00F2ng") == "Vẽ phòng"


def test_decode_ansi_fallback():
    raw = "Đư".encode("cp1258")
    assert ask_claude.decode_text(raw) == "Đư"


def test_read_request_with_handles(tmp_path):
    f = tmp_path / "request.txt"
    f.write_bytes("HANDLES: 2A,2B\r\nDời các đối tượng đã chọn sang phải 1000\r\n".encode("utf-8"))
    text, handles = ask_claude.read_request(f)
    assert handles == ["2A", "2B"]
    assert text == "Dời các đối tượng đã chọn sang phải 1000"


def test_read_request_without_selection(tmp_path):
    f = tmp_path / "request.txt"
    f.write_text("HANDLES: \nVẽ lưới trục 3600x3\n", encoding="utf-8")
    assert ask_claude.read_request(f) == ("Vẽ lưới trục 3600x3", [])


async def test_build_tools_reuses_server_tools_without_pid():
    tools = await ask_claude.build_tools(server)
    names = {t["name"] for t in tools}
    assert {"architecture", "entity", "layer", "drawing", "view"} <= names
    assert "pid" not in names
    arch = next(t for t in tools if t["name"] == "architecture")
    assert arch["input_schema"]["type"] == "object"
    assert "operation" in arch["input_schema"]["properties"]


def test_history_expires(tmp_path, monkeypatch):
    monkeypatch.setattr(ask_claude, "WORK_DIR", tmp_path)
    monkeypatch.setattr(ask_claude, "HISTORY_FILE", tmp_path / "history.json")
    ask_claude.save_history([{"role": "user", "content": "x"}])
    assert ask_claude.load_history() == [{"role": "user", "content": "x"}]
    import time
    assert ask_claude.load_history(now=time.time() + ask_claude.HISTORY_IDLE_SECONDS + 10) == []


# ---------------------------------------------------------------------------
# Conversation loop with a fake client
# ---------------------------------------------------------------------------


class _Block(SimpleNamespace):
    def model_dump(self, **_):
        return {k: v for k, v in vars(self).items() if v is not None}


class FakeMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(json.loads(json.dumps(kwargs, default=str)))
        return self.responses.pop(0)


class FakeClient:
    def __init__(self, responses):
        self.beta = SimpleNamespace(messages=FakeMessages(responses))


class FakeUI:
    def __init__(self):
        self.lines = []

    def prompt(self, text):
        self.lines.append(text)


def _resp(stop, *blocks):
    return SimpleNamespace(stop_reason=stop, content=list(blocks))


async def test_conversation_runs_architecture_tool_and_returns_answer():
    room = {"operation": "room", "data": {"x": 0, "y": 0, "width": 3600, "depth": 4500, "name": "PHONG NGU"}}
    client = FakeClient([
        _resp("tool_use",
              _Block(type="text", text="Toi se ve phong ngu."),
              _Block(type="tool_use", id="tu_1", name="architecture", input=room)),
        _resp("end_turn", _Block(type="text", text="Da ve phong ngu 3600x4500.")),
    ])
    ui = FakeUI()
    text, messages = await ask_claude.run_conversation(
        client, server, ui, "Ve phong ngu 3600x4500", ["2A"], [], "claude-opus-5-5", "medium")

    assert text == "Da ve phong ngu 3600x4500."
    calls = client.beta.messages.calls
    assert calls[0]["model"] == "claude-opus-5-5"
    assert calls[0]["output_config"] == {"effort": "medium"}
    assert calls[0]["fallbacks"] == "default"
    assert "handle: 2A" in calls[0]["messages"][0]["content"]
    # second request carries the tool result for tu_1, and it is not an error
    result = calls[1]["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "tu_1"
    assert "is_error" not in result
    assert json.loads(result["content"][0]["text"])["ok"] is True
    assert any("architecture room" in line for line in ui.lines)
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]


async def test_conversation_marks_failed_tool_as_error():
    client = FakeClient([
        _resp("tool_use", _Block(type="tool_use", id="tu_1", name="architecture",
                                 input={"operation": "khong_co"})),
        _resp("end_turn", _Block(type="text", text="Xin loi.")),
    ])
    await ask_claude.run_conversation(client, server, FakeUI(), "x", [], [], "m", "low", use_fallbacks=False)
    calls = client.beta.messages.calls
    assert "fallbacks" not in calls[0]
    assert calls[1]["messages"][-1]["content"][0]["is_error"] is True


async def test_refusal_stops():
    client = FakeClient([_resp("refusal")])
    text, _ = await ask_claude.run_conversation(client, server, FakeUI(), "x", [], [], "m", "low")
    assert "tu choi" in text


@pytest.mark.parametrize("raw", [[], None])
def test_content_to_blocks_never_empty(raw):
    assert ask_claude.content_to_blocks(raw)[0]["type"] == "text"
