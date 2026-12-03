"""Ask Claude from inside AutoCAD (lenh CLAUDE trong AutoCAD).

lisp-code/claude.lsp writes the user's request to a text file and starts this module
without waiting:

    python -m autocad_mcp.ask_claude --request C:\\...\\request.txt

It then sends the request to Claude (Anthropic API) with the same tools the MCP server
exposes (architecture, entity, layer, annotation, ...) and runs every tool call Claude
makes against the open drawing through COM. Because the AutoLISP command has already
returned, AutoCAD is idle and accepts the COM calls. Progress and Claude's answer are
printed on the AutoCAD command line; everything Claude draws is one undo group, so a
single U removes it.

Request file: first line `HANDLES: <h1>,<h2>,...` (objects selected before CLAUDE,
may be empty), the rest is the request text. UTF-8 (AutoCAD 2021+) or the Windows
ANSI code page (older AutoCAD); `\\U+XXXX` escapes are decoded.

Credentials: ANTHROPIC_API_KEY, or "api_key" in %USERPROFILE%\\.autocad-mcp\\claude.json,
or an `ant auth login` profile. The key is never stored in the drawing or the LISP file.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"
MAX_TOOL_ROUNDS = 40
# Start a fresh conversation after this long without a request, or when it gets large
HISTORY_IDLE_SECONDS = 2 * 3600
HISTORY_MAX_BYTES = 3_000_000
EXCLUDED_TOOLS = {"pid"}

CONFIG_DIR = Path(os.environ.get("USERPROFILE") or Path.home()) / ".autocad-mcp"
CONFIG_FILE = CONFIG_DIR / "claude.json"
WORK_DIR = Path(os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp") / "autocad-claude"
HISTORY_FILE = WORK_DIR / "history.json"
LOG_FILE = WORK_DIR / "claude-log.txt"
LOCK_FILE = WORK_DIR / "running.lock"

SYSTEM_PROMPT = """\
Ban la tro ly ve AutoCAD cho mot kien truc su Viet Nam. Nguoi dung go yeu cau ngay tren dong lenh \
AutoCAD (lenh CLAUDE); ban thuc hien bang cac cong cu duoc cung cap, cac cong cu nay ve thang vao \
ban ve dang mo.

Quy uoc:
- Don vi ban ve la mm, goc tinh bang do, truc X sang phai, Y len tren.
- Uu tien cong cu `architecture` cho tuong, cua, phong, luoi truc, cot, ten phong, kich thuoc. \
Goi `architecture` setup mot lan neu ban ve chua co cac layer A-TUONG, A-CUA...
- Neu nguoi dung khong noi vi tri, dat hinh moi o cho trong: xem `drawing` info (extents) truoc \
de khong ve de len doi tuong co san.
- Khi nguoi dung noi "doi tuong da chon", dung cac handle trong phan [Doi tuong dang chon].
- Khong xoa, khong luu de, khong mo ban ve khac neu nguoi dung khong yeu cau ro rang.
- Sau khi ve xong, goi `view` zoom_extents neu hinh moi nam ngoai man hinh.

Cau tra loi cuoi cung hien tren dong lenh AutoCAD: viet tieng Viet, ngan gon (1-3 cau), \
khong dung Markdown, bang hay ky hieu dac biet. Neu yeu cau chua ro, hoi lai mot cau cu the.
"""


# ---------------------------------------------------------------------------
# Request / config / history files
# ---------------------------------------------------------------------------


def decode_text(raw: bytes) -> str:
    """Decode text written by AutoLISP: UTF-8 when possible, else the ANSI code page."""
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            text = raw.decode("mbcs")  # Windows ANSI code page (cp1258 on Vietnamese Windows)
        except LookupError:
            text = raw.decode("cp1258", errors="replace")
    # Older AutoCAD writes non-ANSI characters as \U+XXXX
    return re.sub(r"\\U\+([0-9A-Fa-f]{4})", lambda m: chr(int(m.group(1), 16)), text)


def read_request(path: Path) -> tuple[str, list[str]]:
    """Return (request text, selected handles) from the file written by claude.lsp."""
    text = decode_text(path.read_bytes()).replace("\r\n", "\n")
    handles: list[str] = []
    lines = text.split("\n")
    if lines and lines[0].upper().startswith("HANDLES:"):
        handles = [h.strip() for h in lines[0].split(":", 1)[1].split(",") if h.strip()]
        lines = lines[1:]
    return "\n".join(lines).strip(), handles


def load_config() -> dict[str, Any]:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            log(f"Khong doc duoc {CONFIG_FILE}: {exc}")
    return {}


def load_history(now: float | None = None) -> list[dict]:
    now = now or time.time()
    try:
        if not HISTORY_FILE.exists():
            return []
        if now - HISTORY_FILE.stat().st_mtime > HISTORY_IDLE_SECONDS:
            return []
        if HISTORY_FILE.stat().st_size > HISTORY_MAX_BYTES:
            return []
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_history(messages: list[dict]) -> None:
    try:
        WORK_DIR.mkdir(parents=True, exist_ok=True)
        HISTORY_FILE.write_text(json.dumps(messages, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:
        log(f"Khong luu duoc lich su hoi thoai: {exc}")


def log(text: str) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {text}"
    print(line, flush=True)
    try:
        WORK_DIR.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# AutoCAD side (command line messages, undo group)
# ---------------------------------------------------------------------------


class AcadUI:
    """Command-line messages and one undo group, best effort (no-ops without COM)."""

    def __init__(self, backend=None):
        self._app = getattr(backend, "_app", None)

    def _doc(self):
        return self._app.ActiveDocument if self._app is not None else None

    def prompt(self, text: str) -> None:
        log(text)
        try:
            doc = self._doc()
            if doc is not None:
                doc.Utility.Prompt("\n" + text.replace("\r", "") + "\n")
        except Exception:
            pass

    def start_undo(self) -> None:
        try:
            self._doc().StartUndoMark()
        except Exception:
            pass

    def end_undo(self) -> None:
        try:
            self._doc().EndUndoMark()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Tools: reuse the MCP server's tools in-process
# ---------------------------------------------------------------------------


async def build_tools(server) -> list[dict]:
    tools = []
    for t in await server.list_tools():
        if t.name in EXCLUDED_TOOLS:
            continue
        tools.append({"name": t.name, "description": t.description or t.name, "input_schema": t.inputSchema})
    return tools


def content_to_blocks(result) -> list[dict]:
    """Convert an MCP tool result to tool_result content blocks for the Messages API."""
    if isinstance(result, tuple):  # (content, structured) in some mcp versions
        result = result[0]
    if isinstance(result, dict):
        return [{"type": "text", "text": json.dumps(result, ensure_ascii=False, default=str)}]
    blocks: list[dict] = []
    for item in result or []:
        kind = getattr(item, "type", None)
        if kind == "text":
            blocks.append({"type": "text", "text": item.text})
        elif kind == "image":
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": item.mimeType, "data": item.data}})
        else:
            blocks.append({"type": "text", "text": str(item)})
    return blocks or [{"type": "text", "text": "(khong co ket qua)"}]


def _is_error(blocks: list[dict]) -> bool:
    for b in blocks:
        if b.get("type") == "text":
            try:
                data = json.loads(b["text"])
            except Exception:
                continue
            if isinstance(data, dict) and (data.get("error") or data.get("ok") is False):
                return True
    return False


def _short(tool: str, args: dict) -> str:
    op = args.get("operation", "")
    return f"{tool} {op}".strip()


# ---------------------------------------------------------------------------
# Conversation loop
# ---------------------------------------------------------------------------


def _dump(block) -> dict:
    return block.model_dump(mode="json", exclude_none=True) if hasattr(block, "model_dump") else dict(block)


async def run_conversation(client, server, ui: AcadUI, request: str, handles: list[str],
                           history: list[dict], model: str, effort: str,
                           use_fallbacks: bool = True) -> tuple[str, list[dict]]:
    """Run one CLAUDE request to completion. Returns (final text, updated history)."""
    tools = await build_tools(server)
    user_text = request
    if handles:
        user_text += "\n\n[Doi tuong dang chon] handle: " + ", ".join(handles)
    messages = list(history) + [{"role": "user", "content": user_text}]

    extra: dict[str, Any] = {}
    if use_fallbacks:
        extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}

    final_text = ""
    for _ in range(MAX_TOOL_ROUNDS):
        response = client.beta.messages.create(
            model=model,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            tools=tools,
            messages=messages,
            output_config={"effort": effort},
            cache_control={"type": "ephemeral"},
            **extra,
        )
        messages.append({"role": "assistant", "content": [_dump(b) for b in response.content]})
        texts = [b.text for b in response.content if getattr(b, "type", None) == "text" and b.text.strip()]

        if response.stop_reason == "refusal":
            return "Claude tu choi yeu cau nay.", messages
        if response.stop_reason == "pause_turn":
            continue
        tool_uses = [b for b in response.content if getattr(b, "type", None) == "tool_use"]
        if response.stop_reason != "tool_use" or not tool_uses:
            final_text = "\n".join(texts)
            if response.stop_reason == "max_tokens":
                final_text += "\n(Cau tra loi bi cat vi qua dai.)"
            return final_text, messages

        if texts:
            ui.prompt("Claude: " + texts[-1])
        results = []
        for tu in tool_uses:
            args = dict(tu.input or {})
            ui.prompt(f"Claude dang chay: {_short(tu.name, args)} ...")
            try:
                blocks = content_to_blocks(await server.call_tool(tu.name, args))
                is_error = _is_error(blocks)
            except Exception as exc:
                blocks, is_error = [{"type": "text", "text": f"Loi: {exc}"}], True
            if is_error:
                log(f"  loi: {blocks[0].get('text', '')[:300]}")
            results.append({"type": "tool_result", "tool_use_id": tu.id, "content": blocks,
                            **({"is_error": True} if is_error else {})})
        messages.append({"role": "user", "content": results})

    return "Da dung sau qua nhieu buoc. Go CLAUDE de tiep tuc.", messages


def make_client(config: dict):
    import anthropic

    api_key = os.environ.get("ANTHROPIC_API_KEY") or config.get("api_key")
    return anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()


def _api_error_text(exc: Exception) -> str:
    import anthropic

    if isinstance(exc, anthropic.AuthenticationError):
        return f"API key khong hop le. Sua file {CONFIG_FILE} hoac chay lai cai-dat.bat."
    if isinstance(exc, anthropic.PermissionDeniedError):
        return "API key khong co quyen dung model nay."
    if isinstance(exc, anthropic.RateLimitError):
        return "Dang bi gioi han so lan goi (rate limit). Thu lai sau it phut."
    if isinstance(exc, anthropic.APIConnectionError):
        return "Khong ket noi duoc may chu Anthropic. Kiem tra Internet."
    if isinstance(exc, anthropic.APIStatusError):
        return f"Loi API ({exc.status_code}): {exc.message}"
    return f"Loi: {exc}"


async def main_async(args) -> int:
    os.environ.setdefault("AUTOCAD_MCP_BACKEND", "com")
    os.environ.setdefault("AUTOCAD_MCP_COM_LAUNCH", "0")
    os.environ.setdefault("AUTOCAD_MCP_ONLY_TEXT", "")

    from autocad_mcp import client as mcp_client
    from autocad_mcp.server import mcp as server

    config = load_config()
    model = args.model or os.environ.get("AUTOCAD_CLAUDE_MODEL") or config.get("model") or DEFAULT_MODEL
    effort = args.effort or config.get("effort") or DEFAULT_EFFORT

    backend = None
    try:
        backend = await mcp_client.get_backend()
    except Exception as exc:
        log(f"Khong ket noi duoc AutoCAD: {exc}")
    ui = AcadUI(backend)

    if args.new:
        HISTORY_FILE.unlink(missing_ok=True)
        ui.prompt("Claude: da bat dau cuoc hoi thoai moi.")
        if not args.request and not args.text:
            return 0

    if args.request:
        request, handles = read_request(Path(args.request))
    else:
        request, handles = " ".join(args.text).strip(), []
    if not request:
        ui.prompt("Claude: chua co noi dung yeu cau.")
        return 1

    if backend is None:
        ui.prompt("Claude: khong ket noi duoc AutoCAD qua COM (can AutoCAD ban day du, da mo ban ve).")
        return 2

    log(f"Yeu cau: {request}" + (f"  [chon: {len(handles)} doi tuong]" if handles else ""))
    try:
        claude = make_client(config)
    except Exception as exc:
        ui.prompt(f"Claude: chua co API key ({exc}). Chay lai cai-dat.bat hoac xem HUONG-DAN-CLAUDE-LISP.md.")
        return 3

    history = load_history()
    ui.prompt(f"Claude dang xu ly: {request[:80]}{'...' if len(request) > 80 else ''}")
    ui.start_undo()
    try:
        text, messages = await run_conversation(
            claude, server, ui, request, handles, history, model, effort,
            use_fallbacks=config.get("fallbacks", True),
        )
        save_history(messages)
        ui.prompt("Claude: " + (text or "Xong."))
        return 0
    except Exception as exc:
        log(traceback.format_exc())
        ui.prompt("Claude: " + _api_error_text(exc))
        return 4
    finally:
        ui.end_undo()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hoi Claude va ve vao AutoCAD dang mo")
    parser.add_argument("--request", help="File yeu cau do claude.lsp ghi ra")
    parser.add_argument("--new", action="store_true", help="Bat dau cuoc hoi thoai moi")
    parser.add_argument("--model", help=f"Model Claude (mac dinh {DEFAULT_MODEL})")
    parser.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"])
    parser.add_argument("text", nargs="*", help="Yeu cau (neu khong dung --request)")
    args = parser.parse_args(argv)

    WORK_DIR.mkdir(parents=True, exist_ok=True)
    try:
        LOCK_FILE.write_text(str(os.getpid()), encoding="ascii")
    except Exception:
        pass
    try:
        return asyncio.run(main_async(args))
    finally:
        try:
            LOCK_FILE.unlink(missing_ok=True)
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
