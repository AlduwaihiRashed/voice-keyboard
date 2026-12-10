"""Small helpers around hyprctl (Hyprland 0.57+, Lua dispatch syntax)."""

from __future__ import annotations

import json
import subprocess
import time


def _run(*args: str, timeout: float = 2.0) -> str:
    return subprocess.run(["hyprctl", *args], capture_output=True, text=True, timeout=timeout).stdout


def lua_str(s: str) -> str:
    return json.dumps(s)  # a JSON string is a valid Lua string literal for our inputs


def active_window() -> dict:
    try:
        return json.loads(_run("activewindow", "-j") or "{}")
    except (json.JSONDecodeError, subprocess.SubprocessError, OSError):
        return {}


def send_shortcut(mods: str, key: str, address: str | None = None) -> bool:
    fields = [f"mods = {lua_str(mods)}", f"key = {lua_str(key)}"]
    if address:
        fields.append(f"window = {lua_str('address:' + address)}")
    out = _run("dispatch", f"hl.dsp.send_shortcut({{ {', '.join(fields)} }})")
    return out.strip() == "ok"


MODIFIER_KEYS = ("Control_L", "Control_R", "Shift_L", "Shift_R", "Alt_L", "Alt_R", "Super_L", "Super_R")


def modifiers_down() -> list[str]:
    expr = "{" + ", ".join(lua_str(k) for k in MODIFIER_KEYS) + "}"
    code = (f"local r = {{}} for _, k in ipairs({expr}) do if hl.is_key_down(k) then "
            "r[#r + 1] = k end end return table.concat(r, ' ')")
    try:
        out = subprocess.run(["hyprctl", "repl", code], capture_output=True, text=True, timeout=2,
                             stdin=subprocess.DEVNULL).stdout
    except (subprocess.SubprocessError, OSError):
        return []
    return [w for w in out.split() if w in MODIFIER_KEYS]


def wait_modifiers_released(timeout: float = 3.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not modifiers_down():
            return True
        time.sleep(0.03)
    return False
