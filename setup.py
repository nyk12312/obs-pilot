"""One-shot setup for obs-pilot (Windows). Safe to run again.

  python setup.py            install deps, enable obs-websocket, load bridge,
                             register the MCP server with Claude Code, verify
  python setup.py --no-register   skip the Claude Code registration

OBS is closed normally for the config changes (never while streaming or
recording) and started again afterwards.
"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def step(msg):
    print(f"[obs-pilot] {msg}", flush=True)


def main():
    if os.name != "nt":
        sys.exit("obs-pilot supports Windows only.")

    step("installing Python packages")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "-r",
                           str(HERE / "requirements.txt")])

    sys.path.insert(0, str(HERE))
    import server  # noqa: E402  (needs the packages above)

    if not server.OBS_EXE.exists():
        sys.exit(f"OBS not found at {server.OBS_EXE}. Install OBS Studio 30+ or set OBS_EXE.")

    ws_cfg = server.OBS_DIR / "plugin_config" / "obs-websocket" / "config.json"
    cfg = json.loads(ws_cfg.read_text(encoding="utf-8")) if ws_cfg.exists() else {}
    need_ws = not (cfg.get("server_enabled") and (cfg.get("server_password") or not cfg.get("auth_required")))
    scenes = list((server.OBS_DIR / "basic" / "scenes").glob("*.json"))
    bridge = str(server.BRIDGE_LUA).replace("\\", "/")
    need_bridge = any(
        not any(s.get("path") == bridge for s in json.loads(server._read_text(f)[0])
                .get("modules", {}).get("scripts-tool", []))
        for f in scenes
    )

    was_running = server._running()
    if (need_ws or need_bridge) and was_running:
        step("closing OBS for config changes")
        r = server.obs_quit() if not need_ws else _quit_without_ws(server)
        if r != "closed":
            sys.exit(f"could not close OBS: {r}")

    if need_ws:
        step("enabling obs-websocket with a generated password")
        cfg.update({"server_enabled": True, "server_port": cfg.get("server_port", 4455),
                    "auth_required": True, "first_load": False, "alerts_enabled": False,
                    "server_password": cfg.get("server_password") or secrets.token_urlsafe(16)})
        ws_cfg.parent.mkdir(parents=True, exist_ok=True)
        ws_cfg.write_text(json.dumps(cfg, indent=4), encoding="utf-8")

    if need_bridge:
        step(f"loading bridge script into {len(scenes)} scene collection(s)")
        server.obs_install_bridge()
    if not scenes:
        step("no scene collection yet: start OBS once, then run setup.py again for the bridge")

    if "--no-register" not in sys.argv:
        claude = shutil.which("claude")
        cmd = [sys.executable, str(HERE / "server.py")]
        if claude:
            step("registering MCP server 'obs' with Claude Code (user scope)")
            subprocess.run([claude, "mcp", "remove", "--scope", "user", "obs"], capture_output=True)
            subprocess.check_call([claude, "mcp", "add", "--scope", "user", "obs", "--", *cmd])
        else:
            step("Claude Code CLI not found. Add this to your MCP client config:")
            print(json.dumps({"mcpServers": {"obs": {"command": cmd[0], "args": cmd[1:]}}}, indent=2))

    step("starting OBS and verifying")
    print(server.obs_launch(), flush=True)
    o = server.obs_overview()
    step(f"websocket ok: OBS {o['version']['obs_version']}, scenes {o['scenes']}")
    try:
        r = server.obs_lua("return obs.obs_frontend_get_current_scene_collection()")
        step(f"bridge ok: collection '{r}'")
    except Exception as e:  # bridge loads on OBS start; first run without scenes has none
        step(f"bridge not answering yet: {e}")
    step("done. Restart your agent session so the 'obs' tools load.")


def _quit_without_ws(server):
    """obs_quit checks for an active stream through the websocket; without it,
    fall back to the window title check and a normal close."""
    out = subprocess.run(["tasklist", "/V", "/FI", "IMAGENAME eq obs64.exe", "/FO", "CSV"],
                         capture_output=True, text=True).stdout
    if "LIVE" in out.upper() or "REC" in out.upper():
        return "refused: OBS seems to be live or recording"
    subprocess.run(["taskkill", "/IM", "obs64.exe"], capture_output=True)
    for _ in range(40):
        time.sleep(0.5)
        if not server._running():
            return "closed"
    return "still running (a dialog may be open in OBS)"


if __name__ == "__main__":
    main()
