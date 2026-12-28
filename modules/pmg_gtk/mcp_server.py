"""Built-in Model Context Protocol (MCP) JSON-RPC 2.0 server & stdio bridge for PyMOL-GTK."""

import base64
import hmac
import json
import os
import secrets
import sys
import tempfile
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__

from gi.repository import GLib


TOOLS_SPEC = [
    {
        "name": "pymol_run_command",
        "description": "Execute any PyMOL CLI command in the live PyMOL-GTK session.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "PyMOL command string (e.g. 'as cartoon; util.cbc')"}
            },
            "required": ["command"],
        },
    },
    {
        "name": "pymol_fetch",
        "description": "Fetch a structure from PDB/EMDB/AlphaFold into the live PyMOL-GTK viewport.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "PDB/EMDB/AlphaFold ID (e.g. 1BBB, 1UBQ)"},
                "name": {"type": "string", "description": "Optional object name", "default": ""},
                "type": {"type": "string", "description": "Format (pdb, cif, 2fofc, fofc, emd)", "default": "pdb"},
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
        "description": "Render the current PyMOL-GTK viewport to a base64-encoded PNG image.",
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


_MAX_BODY_BYTES = 1048576  # 1 MiB cap for local JSON-RPC requests


class PyMOLMCPServer:
    """Thread-safe local HTTP MCP server dispatching onto the GTK main loop."""

    def __init__(self, gui, host: str = "127.0.0.1", port: int = 8765):
        self.gui = gui
        self.host = host
        self.port = port
        self.token = secrets.token_urlsafe(32)
        self._httpd = None
        self._thread = None

    @property
    def running(self) -> bool:
        return self._httpd is not None

    @property
    def endpoint_url(self) -> str:
        return f"http://{self.host}:{self.port}/mcp"

    def start(self) -> bool:
        if self._httpd is not None:
            return True
        server_ref = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_GET(self):
                if self.path == "/health":
                    body = json.dumps({"status": "ok", "server": "pymol-gtk-mcp"}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_error(404)

            def _is_authorized_origin_and_host(self) -> bool:
                # Block browser CSRF and DNS rebinding attacks against localhost
                if self.headers.get("Origin") is not None:
                    self._send_json({"error": "Cross-origin requests are forbidden"}, 403)
                    return False
                host = (self.headers.get("Host") or "").strip().lower()
                allowed = {
                    f"127.0.0.1:{server_ref.port}",
                    f"localhost:{server_ref.port}",
                    "127.0.0.1",
                    "localhost",
                }
                if host not in allowed:
                    self._send_json({"error": "Invalid Host header"}, 403)
                    return False
                auth = self.headers.get("Authorization") or ""
                if not auth.startswith("Bearer ") or not hmac.compare_digest(
                    auth[7:].strip(), server_ref.token
                ):
                    self._send_json({"error": "Unauthorized"}, 401)
                    return False
                return True

            def do_POST(self):
                if self.path not in ("/mcp", "/"):
                    self.send_error(404)
                    return
                if not self._is_authorized_origin_and_host():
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
                    self._send_json({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}, 400)
                    return
                if not isinstance(req, dict):
                    self._send_json({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request: expected JSON object"}}, 400)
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

        try:
            self._httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        except OSError:
            return False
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
            raise TimeoutError("Timed out waiting for PyMOL-GTK main thread")
        if "err" in box:
            raise box["err"]
        return box.get("res")

    def handle_rpc(self, req: dict):
        rid = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if method == "notifications/initialized":
            return None
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": {"name": "pymol-gtk-mcp", "version": __version__},
                },
            }
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS_SPEC}}
        if method == "resources/list":
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "resources": [
                        {
                            "uri": "pymol://session/state",
                            "name": "PyMOL-GTK Session State",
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
            try:
                content = self._dispatch_tool(name, args)
                return {"jsonrpc": "2.0", "id": rid, "result": {"content": content, "isError": False}}
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True},
                }
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}

    def _dispatch_tool(self, name: str, args: dict):
        if name == "pymol_run_command":
            cmd_str = args["command"]
            self._run_on_main(lambda: self.gui._run_cmd(cmd_str))
            return [{"type": "text", "text": f"Executed: {cmd_str}"}]
        if name == "pymol_fetch":
            code = args["code"].strip()
            obj_name = (args.get("name") or code).strip()
            ftype = args.get("type", "pdb")
            res = self._run_on_main(lambda: self._tool_fetch(code, obj_name, ftype))
            return [{"type": "text", "text": json.dumps(res)}]
        if name == "pymol_get_state":
            res = self._run_on_main(self._tool_get_state)
            return [{"type": "text", "text": json.dumps(res, indent=2)}]
        if name == "pymol_inspect_pocket":
            from .style_popovers import _run_inspect_pocket
            target = args.get("target", "organic")
            radius = float(args.get("radius", 5.0))
            surf = bool(args.get("show_surface", True))
            self._run_on_main(lambda: _run_inspect_pocket(self.gui, target, radius, surf))
            return [{"type": "text", "text": f"Focused pocket for {target} (radius={radius} A)"}]
        if name == "pymol_align":
            res = self._run_on_main(lambda: self._tool_align(args["mobile"], args["target"], args.get("method", "align")))
            return [{"type": "text", "text": json.dumps(res)}]
        if name == "pymol_screenshot":
            b64 = self._run_on_main(
                lambda: self._tool_screenshot(int(args.get("width", 1280)), int(args.get("height", 800)), bool(args.get("ray", False)))
            )
            return [{"type": "image", "data": b64, "mimeType": "image/png"}]
        raise ValueError(f"Unknown tool: {name}")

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
        fn = getattr(self.gui.cmd, method)
        res = fn(mobile, target)
        rmsd = res[0] if isinstance(res, (tuple, list)) and res else res
        self.gui.viewport.queue_draw()
        return {"method": method, "mobile": mobile, "target": target, "rmsd": float(rmsd)}

    def _tool_screenshot(self, width: int, height: int, ray: bool) -> str:
        width = max(16, min(int(width), 8192))
        height = max(16, min(int(height), 8192))
        fd, tmp = tempfile.mkstemp(suffix=".png", prefix="pymol_mcp_")
        os.close(fd)
        try:
            self.gui.cmd.png(tmp, width=width, height=height, ray=1 if ray else 0, quiet=1)
            with open(tmp, "rb") as fh:
                return base64.b64encode(fh.read()).decode("ascii")
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


def _run_stdio_bridge(url: str, token: str = ""):
    """Forward newline-delimited JSON-RPC from stdin/stdout to running PyMOL-GTK HTTP MCP server."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = urllib.request.Request(
            url,
            data=line.encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=35) as resp:
                if resp.status == 204:
                    continue
                sys.stdout.write(resp.read().decode("utf-8") + "\n")
                sys.stdout.flush()
        except Exception as exc:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": str(exc)}}) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    target_url = "http://127.0.0.1:8765/mcp"
    bearer_token = os.environ.get("PYMOL_MCP_TOKEN", "")
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--url" and i + 1 < len(args):
            target_url = args[i + 1]
        elif a == "--token" and i + 1 < len(args):
            bearer_token = args[i + 1]
    _run_stdio_bridge(target_url, bearer_token)
