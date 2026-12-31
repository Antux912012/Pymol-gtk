# SPDX-License-Identifier: BSD-3-Clause
"""Byte-budgeted session Undo/Redo checkpoints and flock()-backed crash recovery for SilMOriL."""

import fcntl
import json
import os
import sys
import tempfile
import time
from gi.repository import Adw, GLib

from .constants import APP_NAME, APP_SLUG


_DEFAULT_BYTE_BUDGET = 256 * 1024 * 1024  # 256 MiB across undo + redo


def _estimate_bytes(obj, visited=None) -> int:
    if visited is None:
        visited = set()
    oid = id(obj)
    if oid in visited:
        return 0
    visited.add(oid)
    total = sys.getsizeof(obj)
    if isinstance(obj, dict):
        for k, v in obj.items():
            total += _estimate_bytes(k, visited) + _estimate_bytes(v, visited)
    elif isinstance(obj, (list, tuple, set, frozenset)):
        for item in obj:
            total += _estimate_bytes(item, visited)
    return total


class SessionHistoryManager:
    """Byte-budgeted in-memory session snapshot stack for Ctrl+Z / Ctrl+Shift+Z."""

    def __init__(self, gui, max_depth: int = 12, max_bytes: int = _DEFAULT_BYTE_BUDGET):
        self.gui = gui
        self.max_depth = max_depth
        self.max_bytes = max_bytes
        self._undo_stack = []  # (label, snap, size_bytes)
        self._redo_stack = []  # (label, snap, size_bytes)
        self._restoring = False

    def _total_bytes(self) -> int:
        return sum(s for _, _, s in self._undo_stack) + sum(s for _, _, s in self._redo_stack)

    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def push_checkpoint(self, label: str = ""):
        if self._restoring or getattr(self.gui, "_closing", False):
            return
        try:
            if not self.gui.cmd.get_names("objects"):
                return
            snap = self.gui.cmd.get_session(names="", partial=0, quiet=1)
        except Exception:
            return
        est = _estimate_bytes(snap)
        if est > self.max_bytes:
            self.gui.show_toast("Undo skipped: session exceeds memory budget")
            return
        self._redo_stack.clear()
        self._undo_stack.append((label, snap, est))
        while len(self._undo_stack) > self.max_depth or self._total_bytes() > self.max_bytes:
            if len(self._undo_stack) > 1:
                self._undo_stack.pop(0)
            else:
                break
        self._sync_buttons()

    def _step(self, src, dst, verb: str) -> bool:
        if not src:
            self.gui.show_toast(f"Nothing to {verb.lower()}")
            return False
        label, snap, _ = src.pop()
        self._restoring = True
        try:
            curr_snap = self.gui.cmd.get_session(names="", partial=0, quiet=1)
            curr_est = _estimate_bytes(curr_snap)
            dst.append((label, curr_snap, curr_est))
            while self._total_bytes() > self.max_bytes and len(dst) > 1:
                dst.pop(0)
            self.gui.cmd.set_session(snap, partial=0, quiet=1)
            self.gui.viewport.queue_draw()
            self.gui.show_toast(f"{verb} {label}".strip())
            return True
        except Exception as exc:
            self.gui.show_toast(f"{verb} failed: {exc}")
            return False
        finally:
            self._restoring = False
            self._sync_buttons()

    def undo(self):
        return self._step(self._undo_stack, self._redo_stack, "Undid")

    def redo(self):
        return self._step(self._redo_stack, self._undo_stack, "Redid")

    def _sync_buttons(self):
        btn_u = getattr(self.gui, "btn_undo", None)
        btn_r = getattr(self.gui, "btn_redo", None)
        if btn_u is not None:
            btn_u.set_sensitive(self.can_undo())
        if btn_r is not None:
            btn_r.set_sensitive(self.can_redo())


class CrashRecoveryManager:
    """Periodic atomic .pse autosave with per-PID flock() locking."""

    def __init__(self, gui, interval_sec: int = 120):
        self.gui = gui
        self.interval_sec = interval_sec
        self.state_dir = os.path.join(GLib.get_user_state_dir(), APP_SLUG)
        os.makedirs(self.state_dir, mode=0o700, exist_ok=True)
        try:
            os.chmod(self.state_dir, 0o700)
        except OSError:
            pass
        pid = os.getpid()
        self.autosave_path = os.path.join(self.state_dir, f"autosave-{pid}.pse")
        self.lock_path = os.path.join(self.state_dir, f"session-{pid}.lock")
        self._lock_fd = None
        self._orphan_autosave = None
        self._timer_id = 0

    def _is_lock_stale(self, lock_path: str) -> bool:
        try:
            with open(lock_path, "r+", encoding="utf-8") as fh:
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                    return True
                except BlockingIOError:
                    return False
        except OSError:
            return True

    def _find_orphaned_autosave(self):
        try:
            entries = os.listdir(self.state_dir)
        except OSError:
            return None
        for name in entries:
            if not name.startswith("autosave-") or not name.endswith(".pse"):
                continue
            full = os.path.join(self.state_dir, name)
            if full == self.autosave_path:
                continue
            pid_part = name[len("autosave-"):-len(".pse")]
            lock = os.path.join(self.state_dir, f"session-{pid_part}.lock")
            if not os.path.exists(lock) or self._is_lock_stale(lock):
                return full
        return None

    def start(self):
        orphan = self._find_orphaned_autosave()
        if orphan:
            self._orphan_autosave = orphan
            self._prompt_recovery()
        self._acquire_lock()
        self._timer_id = GLib.timeout_add_seconds(self.interval_sec, self._on_tick)

    def stop_clean(self):
        if self._timer_id:
            GLib.source_remove(self._timer_id)
            self._timer_id = 0
        if self._lock_fd is not None:
            try:
                fcntl.flock(self._lock_fd.fileno(), fcntl.LOCK_UN)
                self._lock_fd.close()
            except OSError:
                pass
            self._lock_fd = None
        for p in (self.lock_path, self.autosave_path):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass

    def _acquire_lock(self):
        try:
            fh = open(self.lock_path, "w", encoding="utf-8")
            os.chmod(self.lock_path, 0o600)
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            json.dump({"pid": os.getpid(), "ts": time.time()}, fh)
            fh.flush()
            self._lock_fd = fh
        except OSError:
            pass

    def _on_tick(self):
        if getattr(self.gui, "_closing", False):
            self._timer_id = 0
            return False
        self.save_checkpoint()
        return True

    def save_checkpoint(self):
        try:
            if not self.gui.cmd.get_names("objects"):
                return False
            if self.gui.cmd.get_progress() >= 0:
                return False
            fd, tmp_path = tempfile.mkstemp(dir=self.state_dir, suffix=".pse")
            os.close(fd)
            try:
                os.chmod(tmp_path, 0o600)
                self.gui.cmd.save(tmp_path, format="pse", quiet=1)
                os.replace(tmp_path, self.autosave_path)
                return True
            except Exception:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
                return False
        except Exception:
            return False

    def _prompt_recovery(self):
        dialog = Adw.AlertDialog(
            heading="Recover Unsaved Session?",
            body=f"{APP_NAME} found an auto-saved session from an unexpected exit. Would you like to restore it?",
        )
        dialog.add_response("discard", "Discard")
        dialog.add_response("restore", "Restore Session")
        dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_response_appearance("restore", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("restore")
        dialog.set_close_response("discard")
        dialog.connect("response", self._on_recovery_response)
        dialog.present(self.gui)

    def _on_recovery_response(self, _dialog, response):
        path = self._orphan_autosave
        self._orphan_autosave = None
        if not path:
            return
        if response == "restore" and os.path.exists(path):
            try:
                self.gui.cmd.load(path, format="pse", quiet=1)
                self.gui.viewport.queue_draw()
                self.gui.show_toast("Recovered auto-saved session")
            except Exception as exc:
                self.gui.show_toast(f"Recovery failed: {exc}")
        elif os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
