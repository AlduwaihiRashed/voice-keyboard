"""The `vk` command: talks to the daemon over its Unix socket.

Kept import-light so the Right Alt binds react quickly.
"""

from __future__ import annotations

import json
import os
import socket
import sys

SOCKET = os.path.join(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"), "voice-keyboard.sock")

USAGE = """usage: vk <command>

  start | stop      begin / finish a push-to-talk take (bound to the talk key)
  toggle            start or finish a hands-free take
  cancel            discard the current take
  status            daemon, model and timing information
  last              type the previous dictation again
  reload            re-read ~/.config/voice-keyboard/config.toml
  file WAV [--raw]  transcribe a WAV file without typing (--raw: no AI polish)
  devices           list microphones
  config            write an example config if none exists
"""

FAST = {"start", "stop", "cancel", "toggle"}


def send(req: dict, timeout: float = 5.0) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(SOCKET)
        s.sendall((json.dumps(req) + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
    return json.loads(data)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    cmd = args[0]

    if cmd == "devices":
        import sounddevice as sd

        print(sd.query_devices())
        return 0
    if cmd == "config":
        from .config import CONFIG_PATH, write_example

        print(("wrote " if write_example() else "exists: ") + str(CONFIG_PATH))
        return 0

    req: dict = {"cmd": cmd}
    timeout = 5.0
    if cmd == "file":
        if len(args) < 2:
            print(USAGE, file=sys.stderr)
            return 2
        req.update(path=os.path.abspath(args[1]), polish="--raw" not in args)
        timeout = 600
    elif cmd == "last":
        timeout = 15

    try:
        resp = send(req, timeout)
    except (FileNotFoundError, ConnectionRefusedError):
        if cmd not in FAST:
            print("voice-keyboard daemon is not running: systemctl --user start voice-keyboard", file=sys.stderr)
        return 1
    except TimeoutError:
        print("daemon did not answer in time", file=sys.stderr)
        return 1

    if cmd not in FAST or not resp.get("ok"):
        print(json.dumps(resp, indent=2, ensure_ascii=False))
    return 0 if resp.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
