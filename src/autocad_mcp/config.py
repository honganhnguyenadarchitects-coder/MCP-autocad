"""Backend detection and environment configuration."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import structlog

log = structlog.get_logger()

# Paths
LISP_DIR = Path(__file__).resolve().parent.parent.parent / "lisp-code"
IPC_DIR = Path(os.environ.get("AUTOCAD_MCP_IPC_DIR", "C:/temp"))

# Backend selection
BACKEND_DEFAULT = "auto"  # auto | com | file_ipc | ezdxf

# COM backend: start AutoCAD automatically when AUTOCAD_MCP_BACKEND=com and none is running
COM_LAUNCH = os.environ.get("AUTOCAD_MCP_COM_LAUNCH", "1").lower() not in ("0", "false", "no")

# IPC timeout (seconds), clamped to [1, 300]
IPC_TIMEOUT = max(1.0, min(300.0, float(os.environ.get("AUTOCAD_MCP_IPC_TIMEOUT", "30.0"))))
# Long-running operations (execute_lisp, plot) get at least this much time
IPC_LONG_TIMEOUT = max(IPC_TIMEOUT, min(600.0, float(os.environ.get("AUTOCAD_MCP_IPC_LONG_TIMEOUT", "120.0"))))

# Load mcp_dispatch.lsp into the active drawing automatically when it does not answer
# (it is per-document: switching drawing tabs leaves the new one without it)
AUTOLOAD_DISPATCHER = os.environ.get("AUTOCAD_MCP_AUTOLOAD", "1").lower() not in ("0", "false", "no")

# Screenshot
ONLY_TEXT_FEEDBACK = os.environ.get("AUTOCAD_MCP_ONLY_TEXT", "").lower() in ("1", "true", "yes")

# Win32 availability
WIN32_AVAILABLE = sys.platform == "win32"


def _current_backend_env() -> str:
    """Read backend selection from env with normalization."""
    return os.environ.get("AUTOCAD_MCP_BACKEND", BACKEND_DEFAULT).strip().lower()


def _is_wsl() -> bool:
    """Detect WSL Linux runtime."""
    if os.environ.get("WSL_INTEROP"):
        return True
    try:
        return "microsoft" in os.uname().release.lower()
    except AttributeError:
        return False


def _write_debug_snapshot(backend_env: str):
    """Optionally write backend detection debug information.

    Set AUTOCAD_MCP_DEBUG_DETECT_FILE to enable.
    """
    debug_file = os.environ.get("AUTOCAD_MCP_DEBUG_DETECT_FILE", "").strip()
    if not debug_file:
        return

    try:
        debug_path = Path(debug_file)
        debug_path.parent.mkdir(parents=True, exist_ok=True)
        with debug_path.open("w", encoding="utf-8") as f:
            f.write(f"sys.platform={sys.platform}\n")
            f.write(f"WIN32_AVAILABLE={WIN32_AVAILABLE}\n")
            f.write(f"BACKEND_ENV={backend_env}\n")
            f.write(f"python={sys.executable}\n")
    except Exception:
        # Best-effort only; never fail backend detection due debug writes.
        pass


def _com_available(launch: bool = False) -> bool:
    """True when a full AutoCAD answers over COM (AutoCAD LT has no COM automation)."""
    if not WIN32_AVAILABLE:
        return False
    try:
        from autocad_mcp.backends.com_backend import get_autocad_app

        return get_autocad_app(launch=launch) is not None
    except Exception as exc:  # pragma: no cover - Windows only
        log.info("com_probe_failed", error=str(exc))
        return False


def detect_backend() -> str:
    """Return the backend name to use: 'com', 'file_ipc' or 'ezdxf'.

    auto: full AutoCAD over COM -> AutoCAD LT over File IPC -> headless ezdxf (DXF).
    Raises RuntimeError with actionable message if explicit backend fails.
    """
    backend_env = _current_backend_env()
    _write_debug_snapshot(backend_env)

    if backend_env == "ezdxf":
        return "ezdxf"

    if backend_env == "com":
        if not WIN32_AVAILABLE:
            raise RuntimeError(
                "AUTOCAD_MCP_BACKEND=com requires Windows Python with pywin32. "
                "Use AUTOCAD_MCP_BACKEND=ezdxf for headless DXF output."
            )
        if _com_available(launch=COM_LAUNCH):
            return "com"
        raise RuntimeError(
            "AUTOCAD_MCP_BACKEND=com but AutoCAD did not answer over COM. Start full AutoCAD "
            "(AutoCAD LT has no COM; use AUTOCAD_MCP_BACKEND=file_ipc for LT)."
        )

    if backend_env == "auto" and _com_available(launch=False):
        log.info("autocad_com_found")
        return "com"

    if backend_env in ("auto", "file_ipc"):
        if WIN32_AVAILABLE:
            try:
                from autocad_mcp.backends.file_ipc import find_autocad_window

                hwnd = find_autocad_window()
                if hwnd:
                    log.info("autocad_window_found", hwnd=hwnd)
                    return "file_ipc"
                elif backend_env == "file_ipc":
                    raise RuntimeError(
                        "AUTOCAD_MCP_BACKEND=file_ipc but no AutoCAD window found. "
                        "Start AutoCAD LT and open a .dwg file."
                    )
            except ImportError:
                if backend_env == "file_ipc":
                    raise RuntimeError(
                        "AUTOCAD_MCP_BACKEND=file_ipc requires pywin32. "
                        "Install with: pip install pywin32"
                    )
                log.info("win32_deps_missing_fallback_ezdxf")
        elif backend_env == "file_ipc":
            raise RuntimeError(
                "AUTOCAD_MCP_BACKEND=file_ipc requires Windows. "
                "Use AUTOCAD_MCP_BACKEND=ezdxf for headless mode."
            )
        elif _is_wsl():
            log.info(
                "wsl_linux_python_fallback_ezdxf",
                platform=sys.platform,
                python=sys.executable,
                hint="Launch MCP with Windows python.exe for File IPC backend.",
            )

    log.info("using_ezdxf_backend")
    return "ezdxf"
