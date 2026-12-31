# SPDX-License-Identifier: BSD-3-Clause
"""Built-in hardened Model Context Protocol (MCP) JSON-RPC 2.0 server & stdio bridge for SilMOriL."""

import base64
import hmac
import http.client
import json
import os
import re
import secrets
import socket
import stat
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingMixIn

from . import __version__
from .constants import APP_NAME, resolve_mcp_socket_path

from gi.repository import GLib


_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_ALLOWED_FETCH_TYPES = {"pdb", "cif", "bcif", "2fofc", "fofc", "emd", "cid", "sid"}
_MAX_BODY_BYTES = 1048576  # 1 MiB cap


class JsonRpcError(Exception):
    """Structured JSON-RPC 2.0 error returned verbatim to clients."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class _ThreadingUnixHTTPServer(ThreadingMixIn, socket.socket):
    """Minimal AF_UNIX threaded HTTP server avoiding AF_INET TCP exposure."""

    daemon_threads = True


def _build_tools_spec(allow_exec: bool):
    tools = [
        {
            "name": "pymol_fetch",
            "description": "Fetch a structure from PDB/EMDB/AlphaFold into the live SilMOriL viewport.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "PDB/EMDB/AlphaFold ID (e.g. 1BBB, 1UBQ)"},
                    "name": {"type": "string", "description": "Optional object name", "default": ""},
                    "type": {"type": "string", "enum": sorted(_ALLOWED_FETCH_TYPES), "default": "pdb"},
                },
                "required": ["code"],
            },
        },
        {
            "name": "pymol_get_state",
            "description": "Return loaded objects, atom counts, chains, selections, and current camera view.",
            "inputSchema": {"type": "object", "properties": {}},
        },
        {
            "name": "pymol_inspect_pocket",
            "description": "Focus a ligand binding site with pocket residues, H-bonds, and optional surface.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "default": "organic"},
                    "radius": {"type": "number", "default": 5.0},
                    "show_surface": {"type": "boolean", "default": True},
                },
            },
        },
        {
            "name": "pymol_align",
            "description": "Align two loaded structures and return the RMSD in Angstroms.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "mobile": {"type": "string"},
                    "target": {"type": "string"},
                    "method": {"type": "string", "enum": ["align", "super", "cealign"], "default": "align"},
                },
                "required": ["mobile", "target"],
            },
        },
        {
            "name": "pymol_screenshot",
            "description": "Render the current SilMOriL viewport to a base64-encoded PNG image.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "width": {"type": "integer", "default": 1280},
                    "height": {"type": "integer", "default": 800},
                    "ray": {"type": "boolean", "default": False},
                },
            },
        },
    ]
    if allow_exec:
        tools.insert(
            0,
            {
                "name": "pymol_run_command",
                "description": "Execute a PyMOL CLI command (requires SILMARIL_MCP_ALLOW_EXEC=1).",
                "inputSchema": {
                    "type": "object",
                    "properties": {"command": {"type": "string"}},
                    "required": ["command"],
                },
            },
        )
    return tools


class PyMOLMCPServer:
    """Opt-in Unix-socket MCP server dispatching typed operations onto the GTK main loop."""

    def __init__(self, gui, socket_path: str = ""):
        self.gui = gui
        self.socket_path = socket_path or resolve_mcp_socket_path()
        self.token = os.environ.get("SILMARIL_MCP_TOKEN") or secrets.token_urlsafe(32)
        self.allow_exec = os.environ.get("SILMARIL_MCP_ALLOW_EXEC") == "1"
        self._httpd = None
        self._thread = None

    @property
    def running(self) -> bool:
        return self._httpd is not None

    @property
    def endpoint_url(self) -> str:
        return f"unix://{self.socket_path}"

    def _cleanup_stale_socket(self) -> None:
        if not os.path.exists(self.socket_path):
            return
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.settimeout(0.2)
            probe.connect(self.socket_path)
        except OSError:
            try:
                os.unlink(self.socket_path)
            except OSError:
                pass
        finally:
            probe.close()

    def start(self) -> bool:
        if self._httpd is not None:
            return True
        from socketserver import UnixStreamServer

        sock_dir = os.path.dirname(self.socket_path)
        os.makedirs(sock_dir, mode=0o700, exist_ok=True)
        self._cleanup_stale_socket()

        server_ref = self

        class ThreadedUnixServer(ThreadingMixIn, UnixStreamServer):
            daemon_threads = True

        class Handler(BaseHTTPRequestHandler):
            def address_string(self):
                return "unix-local"

            def log_message(self, format, *args):
                return

            def _is_authorized(self) -> bool:
                if self.headers.get("Origin") is not None:
                    self._send_json({"error": "Cross-origin requests are forbidden"}, 403)
                    return False
                auth = self.headers.get("Authorization") or ""
                if not auth.startswith("Bearer ") or not hmac.compare_digest(
                    auth[7:].strip(), server_ref.token
                ):
                    self._send_json({"error": "Unauthorized"}, 401)
                    return False
                return True

            def do_GET(self):
                if self.path == "/health":
                    self._send_json({"status": "ok", "server": "silmoril-mcp", "version": __version__}, 200)
                else:
                    self.send_error(404)

            def do_POST(self):
                if self.path not in ("/mcp", "/"):
                    self.send_error(404)
                    return
                if not self._is_authorized():
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self._send_json({"error": "Invalid Content-Length"}, 400)
                    return
                if length < 0 or length > _MAX_BODY_BYTES:
                    self._send_json({"error": "Payload too large"}, 413)
                    return
                raw = self.rfile.read(length)
                try:
                    req = json.loads(raw.decode("utf-8"))
                except Exception as exc:
                    self._send_json(
                        {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}},
                        400,
                    )
                    return
                if not isinstance(req, dict):
                    self._send_json(
                        {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Expected JSON object"}},
                        400,
                    )
                    return
                resp = server_ref.handle_rpc(req)
                if resp is None:
                    self.send_response(204)
                    self.end_headers()
                else:
                    self._send_json(resp, 200)

            def _send_json(self, obj, code=200):
                body = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        old_umask = os.umask(0o177)
        try:
            self._httpd = ThreadedUnixServer(self.socket_path, Handler)
            os.chmod(self.socket_path, 0o600)
        except OSError:
            return False
        finally:
            os.umask(old_umask)

        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return True

    def stop(self):
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            if self._thread is not None and self._thread.is_alive():
                self._thread.join(timeout=2.0)
            self._httpd = None
            self._thread = None
        if os.path.exists(self.socket_path):
            try:
                os.unlink(self.socket_path)
            except OSError:
                pass

    def _run_on_main(self, fn):
        if threading.current_thread() is getattr(self.gui, "_main_thread", None):
            return fn()
        done = threading.Event()
        box = {}

        def _cb():
            try:
                box["res"] = fn()
            except Exception as exc:
                box["err"] = exc
            finally:
                done.set()
            return False

        GLib.idle_add(_cb)
        if not done.wait(timeout=30.0):
            raise TimeoutError(f"Timed out waiting for {APP_NAME} main thread")
        if "err" in box:
            raise box["err"]
        return box.get("res")

    def handle_rpc(self, req: dict):
        rid = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}
        if not isinstance(params, dict):
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "params must be an object"}}

        if method == "notifications/initialized":
            return None
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": {"name": "silmoril-mcp", "version": __version__},
                },
            }
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": rid, "result": {"tools": _build_tools_spec(self.allow_exec)}}
        if method == "resources/list":
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "resources": [
                        {
                            "uri": "pymol://session/state",
                            "name": f"{APP_NAME} Session State",
                            "mimeType": "application/json",
                        }
                    ]
                },
            }
        if method == "resources/read":
            uri = params.get("uri", "")
            if uri == "pymol://session/state":
                state = self._run_on_main(self._tool_get_state)
                return {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "result": {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(state, indent=2)}]},
                }
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"Unknown resource: {uri}"}}
        if method == "tools/call":
            name = params.get("name", "")
            args = params.get("arguments") or {}
            if not isinstance(args, dict):
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "arguments must be an object"}}
            try:
                content = self._dispatch_tool(name, args)
                return {"jsonrpc": "2.0", "id": rid, "result": {"content": content, "isError": False}}
            except JsonRpcError as jerr:
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": jerr.code, "message": jerr.message}}
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True},
                }
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}

    def _dispatch_tool(self, name: str, args: dict):
        if name == "pymol_run_command":
            if not self.allow_exec:
                raise JsonRpcError(-32602, "pymol_run_command is disabled; set SILMARIL_MCP_ALLOW_EXEC=1 to enable")
            cmd_str = args.get("command")
            if not isinstance(cmd_str, str) or not cmd_str.strip():
                raise JsonRpcError(-32602, "command must be a non-empty string")
            self._run_on_main(lambda: self.gui._run_cmd(cmd_str))
            return [{"type": "text", "text": f"Executed: {cmd_str}"}]
        if name == "pymol_fetch":
            code = str(args.get("code", "")).strip()
            obj_name = str(args.get("name") or code).strip()
            ftype = str(args.get("type", "pdb")).strip().lower()
            if not _ID_RE.match(code) or not _ID_RE.match(obj_name):
                raise JsonRpcError(-32602, "Invalid code or object name format")
            if ftype not in _ALLOWED_FETCH_TYPES:
                raise JsonRpcError(-32602, f"Unsupported fetch type: {ftype}")
            res = self._run_on_main(lambda: self._tool_fetch(code, obj_name, ftype))
            return [{"type": "text", "text": json.dumps(res)}]
        if name == "pymol_get_state":
            res = self._run_on_main(self._tool_get_state)
            return [{"type": "text", "text": json.dumps(res, indent=2)}]
        if name == "pymol_inspect_pocket":
            from .style_popovers import _run_inspect_pocket
            target = str(args.get("target", "organic"))
            radius = float(args.get("radius", 5.0))
            surf = bool(args.get("show_surface", True))
            self._run_on_main(lambda: _run_inspect_pocket(self.gui, target, radius, surf))
            return [{"type": "text", "text": f"Focused pocket for {target} (radius={radius} A)"}]
        if name == "pymol_align":
            mobile = args.get("mobile")
            target = args.get("target")
            method = args.get("method", "align")
            if not isinstance(mobile, str) or not isinstance(target, str):
                raise JsonRpcError(-32602, "mobile and target must be strings")
            if method not in ("align", "super", "cealign"):
                raise JsonRpcError(-32602, f"Unsupported alignment method: {method}")
            res = self._run_on_main(lambda: self._tool_align(mobile, target, method))
            return [{"type": "text", "text": json.dumps(res)}]
        if name == "pymol_screenshot":
            b64 = self._run_on_main(
                lambda: self._tool_screenshot(
                    int(args.get("width", 1280)),
                    int(args.get("height", 800)),
                    bool(args.get("ray", False)),
                )
            )
            return [{"type": "image", "data": b64, "mimeType": "image/png"}]
        raise JsonRpcError(-32601, f"Unknown tool: {name}")

    def _tool_fetch(self, code: str, obj_name: str, ftype: str):
        self.gui.cmd.fetch(code, obj_name, type=ftype, async_=0)
        self.gui.cmd.zoom(obj_name, animate=0)
        self.gui._refresh_header_telemetry(force=True)
        self.gui.viewport.queue_draw()
        return {"object": obj_name, "atoms": self.gui.cmd.count_atoms(obj_name)}

    def _tool_get_state(self):
        objs = self.gui.cmd.get_names("public_objects") or []
        return {
            "objects": [
                {"name": o, "atoms": self.gui.cmd.count_atoms(o), "chains": self.gui.cmd.get_chains(o) or []}
                for o in objs
            ],
            "selections": self.gui.cmd.get_names("selections") or [],
            "total_atoms": self.gui.cmd.count_atoms("all") if objs else 0,
            "view": list(self.gui.cmd.get_view(0)),
        }

    def _tool_align(self, mobile: str, target: str, method: str):
        align_methods = {
            "align": self.gui.cmd.align,
            "super": self.gui.cmd.super,
            "cealign": self.gui.cmd.cealign,
        }
        fn = align_methods.get(method)
        if fn is None:
            raise JsonRpcError(-32602, f"Unsupported alignment method: {method}")
        res = fn(mobile, target)
        rmsd = res[0] if isinstance(res, (tuple, list)) and res else res
        self.gui.viewport.queue_draw()
        return {"method": method, "mobile": mobile, "target": target, "rmsd": float(rmsd)}

    def _tool_screenshot(self, width: int, height: int, ray: bool) -> str:
        width = max(16, min(int(width), 8192))
        height = max(16, min(int(height), 8192))
        fd, tmp = tempfile.mkstemp(suffix=".png", prefix="silmoril_mcp_")
        os.close(fd)
        try:
            self.gui.cmd.png(tmp, width=width, height=height, ray=1 if ray else 0, quiet=1)
            with open(tmp, "rb") as fh:
                return base64.b64encode(fh.read()).decode("ascii")
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str, timeout: float = 35.0):
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._socket_path)
        self.sock = sock


def _read_token_file(path: str) -> str:
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise ValueError("Token file must be a regular non-symlink file")
    if st.st_uid != os.getuid():
        raise ValueError("Token file must be owned by the current user")
    if (st.st_mode & 0o077) != 0:
        raise ValueError("Token file permissions must be 0600")
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read().strip()


def _run_stdio_bridge(socket_path: str, token: str = ""):
    """Forward newline-delimited JSON-RPC from stdin/stdout to running SilMOriL Unix socket MCP server."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            conn = _UnixHTTPConnection(socket_path, timeout=35.0)
            conn.request("POST", "/mcp", body=line.encode("utf-8"), headers=headers)
            resp = conn.getresponse()
            if resp.status == 204:
                conn.close()
                continue
            data = resp.read().decode("utf-8")
            conn.close()
            sys.stdout.write(data + "\n")
            sys.stdout.flush()
        except Exception as exc:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": str(exc)}}) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    sock = resolve_mcp_socket_path()
    bearer_token = os.environ.get("SILMARIL_MCP_TOKEN", "")
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--socket" and i + 1 < len(args):
            sock = args[i + 1]
        elif a == "--token-file" and i + 1 < len(args):
            bearer_token = _read_token_file(args[i + 1])
    _run_stdio_bridge(sock, bearer_token)
