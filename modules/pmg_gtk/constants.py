# SPDX-License-Identifier: BSD-3-Clause
"""Single-point brand, App ID, trademark, and legacy XDG migration constants for SilMOriL."""

import os
import shutil

APP_NAME = "SilMOriL"
APP_SLUG = "silmoril"
APP_ID = "io.github.antux912012.SilMOriL"
LEGACY_APP_SLUG = "pymol-gtk"
LEGACY_APP_ID = "io.github.antux912012.PyMOLGTK"

TAGLINE = "Based on PyMOL\u2122 technology."
TRADEMARK_FOOTNOTE = "PyMOL is a trademark of Schrodinger, LLC."

_MIGRATION_MARKER = ".migrated-from-pymol-gtk"


def migrate_legacy_dirs() -> None:
    """Safely copies legacy `pymol-gtk` XDG directories into `silmoril` once.

    Never deletes the original directories. Must run before PreferencesManager
    or CrashRecoveryManager initialize.
    """
    from gi.repository import GLib

    roots = [
        GLib.get_user_config_dir(),
        GLib.get_user_state_dir(),
        GLib.get_user_cache_dir(),
    ]
    for root in roots:
        if not root:
            continue
        legacy = os.path.join(root, LEGACY_APP_SLUG)
        target = os.path.join(root, APP_SLUG)
        marker = os.path.join(target, _MIGRATION_MARKER)
        if not os.path.isdir(legacy) or os.path.exists(marker):
            continue
        try:
            os.makedirs(target, mode=0o700, exist_ok=True)
            for name in os.listdir(legacy):
                src = os.path.join(legacy, name)
                dst = os.path.join(target, name)
                if os.path.exists(dst):
                    continue
                if os.path.isdir(src) and not os.path.islink(src):
                    shutil.copytree(src, dst, symlinks=True)
                elif os.path.isfile(src) and not os.path.islink(src):
                    shutil.copy2(src, dst)
            with open(marker, "w", encoding="utf-8") as fh:
                fh.write("migrated\n")
            os.chmod(marker, 0o600)
        except OSError:
            pass


def resolve_mcp_socket_path() -> str:
    """Returns the environment-appropriate Unix domain socket path for MCP."""
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/runtime-{os.getuid()}"
    flatpak_id = os.environ.get("FLATPAK_ID")
    if flatpak_id:
        return os.path.join(runtime_dir, "app", flatpak_id, "mcp.sock")
    if os.environ.get("SNAP"):
        return os.path.join(runtime_dir, "mcp.sock")
    return os.path.join(runtime_dir, APP_SLUG, "mcp.sock")
