"""Global session Undo/Redo checkpoints and crash auto-save recovery for PyMOL-GTK."""

import json
import os
import time
from gi.repository import Adw, GLib


class SessionHistoryManager:
    """Bounded in-memory session snapshot stack for reliable Ctrl+Z / Ctrl+Shift+Z."""

    def __init__(self, gui, max_depth: int = 12):
        self.gui = gui
        self.max_depth = max_depth
        self._undo_stack = []
        self._redo_stack = []
        self._restoring = False

    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def push_checkpoint(self, label: str = ""):
        """Capture current PyMOL session state before a mutating action."""
        if self._restoring or getattr(self.gui, "_closing", False):
            return
        try:
            if not self.gui.cmd.get_names("objects"):
                return
            snap = self.gui.cmd.get_session(names="", partial=0, quiet=1)
        except Exception:
            return
        self._undo_stack.append((label, snap))
        if len(self._undo_stack) > self.max_depth:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._sync_buttons()

    def undo(self):
        if not self._undo_stack:
            self.gui.show_toast("Nothing to undo")
            return False
        label, prev_snap = self._undo_stack.pop()
        self._restoring = True
        try:
            curr_snap = self.gui.cmd.get_session(names="", partial=0, quiet=1)
            self._redo_stack.append((label, curr_snap))
            self.gui.cmd.set_session(prev_snap, partial=0, quiet=1)
            self.gui.viewport.queue_draw()
            self.gui.show_toast(f"Undid {label}" if label else "Undid last action")
            return True
        except Exception as exc:
            self.gui.show_toast(f"Undo failed: {exc}")
            return False
        finally:
            self._restoring = False
            self._sync_buttons()

    def redo(self):
        if not self._redo_stack:
            self.gui.show_toast("Nothing to redo")
            return False
        label, next_snap = self._redo_stack.pop()
        self._restoring = True
        try:
            curr_snap = self.gui.cmd.get_session(names="", partial=0, quiet=1)
            self._undo_stack.append((label, curr_snap))
            self.gui.cmd.set_session(next_snap, partial=0, quiet=1)
            self.gui.viewport.queue_draw()
            self.gui.show_toast(f"Redid {label}" if label else "Redid action")
            return True
        except Exception as exc:
            self.gui.show_toast(f"Redo failed: {exc}")
            return False
        finally:
            self._restoring = False
            self._sync_buttons()

    def _sync_buttons(self):
        btn_u = getattr(self.gui, "btn_undo", None)
        btn_r = getattr(self.gui, "btn_redo", None)
        if btn_u is not None:
            btn_u.set_sensitive(self.can_undo())
        if btn_r is not None:
            btn_r.set_sensitive(self.can_redo())


class CrashRecoveryManager:
    """Periodic atomic .pse autosave and unclean-exit recovery prompt."""

    def __init__(self, gui, interval_sec: int = 120):
        self.gui = gui
        self.interval_sec = interval_sec
        self.state_dir = os.path.join(GLib.get_user_state_dir(), "pymol-gtk")
        os.makedirs(self.state_dir, exist_ok=True)
        self.autosave_path = os.path.join(self.state_dir, "autosave.pse")
        self.lock_path = os.path.join(self.state_dir, "session.lock")
        self._timer_id = 0

    def start(self):
        """Check for orphaned recovery session, then write active lock and start timer."""
        if os.path.exists(self.lock_path) and os.path.exists(self.autosave_path):
            self._prompt_recovery()
        self._write_lock()
        self._timer_id = GLib.timeout_add_seconds(self.interval_sec, self._on_tick)

    def stop_clean(self):
        """Remove timer and lockfile on clean shutdown."""
        if self._timer_id:
            GLib.source_remove(self._timer_id)
            self._timer_id = 0
        for p in (self.lock_path, self.autosave_path):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass

    def _write_lock(self):
        try:
            with open(self.lock_path, "w", encoding="utf-8") as fh:
                json.dump({"pid": os.getpid(), "ts": time.time()}, fh)
        except OSError:
            pass

    def _on_tick(self):
        if getattr(self.gui, "_closing", False):
            self._timer_id = 0
            return False
        self.save_checkpoint()
        return True

    def save_checkpoint(self):
        """Atomically save current objects to autosave.pse if idle and non-empty."""
        try:
            if not self.gui.cmd.get_names("objects"):
                return False
            if self.gui.cmd.get_progress() >= 0:
                return False
            tmp_path = self.autosave_path + ".tmp.pse"
            self.gui.cmd.save(tmp_path, format="pse", quiet=1)
            os.replace(tmp_path, self.autosave_path)
            self._write_lock()
            return True
        except Exception:
            return False

    def _prompt_recovery(self):
        dialog = Adw.AlertDialog(
            heading="Recover Unsaved Session?",
            body="PyMOL-GTK found an auto-saved session from an unexpected exit. Would you like to restore it?",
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
        if response == "restore" and os.path.exists(self.autosave_path):
            try:
                self.gui.cmd.load(self.autosave_path, format="pse", quiet=1)
                self.gui.viewport.queue_draw()
                self.gui.show_toast("Recovered auto-saved session")
            except Exception as exc:
                self.gui.show_toast(f"Recovery failed: {exc}")
        elif os.path.exists(self.autosave_path):
            try:
                os.remove(self.autosave_path)
            except OSError:
                pass
