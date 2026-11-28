# SPDX-License-Identifier: BSD-3-Clause
"""GDK4 key and modifier mapping to PyMOL internal GLUT-style input codes."""

from gi.repository import Gdk

# Special key codes expected by PyMOL_Special (layer5/PyMOL.cpp)
SPECIAL_KEY_MAP = {
    Gdk.KEY_F1: 1,
    Gdk.KEY_F2: 2,
    Gdk.KEY_F3: 3,
    Gdk.KEY_F4: 4,
    Gdk.KEY_F5: 5,
    Gdk.KEY_F6: 6,
    Gdk.KEY_F7: 7,
    Gdk.KEY_F8: 8,
    Gdk.KEY_F9: 9,
    Gdk.KEY_F10: 10,
    Gdk.KEY_F11: 11,
    Gdk.KEY_F12: 12,
    Gdk.KEY_Left: 100,
    Gdk.KEY_KP_Left: 100,
    Gdk.KEY_Up: 101,
    Gdk.KEY_KP_Up: 101,
    Gdk.KEY_Right: 102,
    Gdk.KEY_KP_Right: 102,
    Gdk.KEY_Down: 103,
    Gdk.KEY_KP_Down: 103,
    Gdk.KEY_Page_Up: 104,
    Gdk.KEY_KP_Page_Up: 104,
    Gdk.KEY_Page_Down: 105,
    Gdk.KEY_KP_Page_Down: 105,
    Gdk.KEY_Home: 106,
    Gdk.KEY_KP_Home: 106,
    Gdk.KEY_End: 107,
    Gdk.KEY_KP_End: 107,
    Gdk.KEY_Insert: 108,
    Gdk.KEY_KP_Insert: 108,
}

ASCII_SPECIAL_MAP = {
    Gdk.KEY_Return: 13,
    Gdk.KEY_KP_Enter: 13,
    Gdk.KEY_BackSpace: 8,
    Gdk.KEY_Tab: 9,
    Gdk.KEY_ISO_Left_Tab: 9,
    Gdk.KEY_Escape: 27,
    Gdk.KEY_Delete: 127,
    Gdk.KEY_KP_Delete: 127,
}


def gdk_modifiers_to_pymol(state: Gdk.ModifierType) -> int:
    """Convert GDK4 ModifierType bitmask to PyMOL GLUT modifier bitmask."""
    mod = 0
    if state & Gdk.ModifierType.SHIFT_MASK:
        mod |= 0x1
    if state & Gdk.ModifierType.CONTROL_MASK:
        mod |= 0x2
    if state & (Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.META_MASK):
        mod |= 0x4
    return mod


def gdk_key_to_pymol(keyval: int, state: Gdk.ModifierType):
    """Map a GDK4 keyval + modifiers to (code, state_flag, mod).

    Returns (code, -1, mod) for ASCII/PyMOL_Key, (code, -2, mod) for
    GLUT special keys/PyMOL_Special, or None if unmapped.
    """
    mod = gdk_modifiers_to_pymol(state)

    if keyval in SPECIAL_KEY_MAP:
        return (SPECIAL_KEY_MAP[keyval], -2, mod)

    if keyval in ASCII_SPECIAL_MAP:
        return (ASCII_SPECIAL_MAP[keyval], -1, mod)

    unichar = Gdk.keyval_to_unicode(keyval)
    if unichar and unichar < 128:
        # Handle Ctrl+A..Z control codes when Control is held
        if (state & Gdk.ModifierType.CONTROL_MASK) and 65 <= unichar <= 122:
            ctrl_code = (unichar & 0x1F)
            return (ctrl_code, -1, mod)
        return (unichar, -1, mod)

    return None
