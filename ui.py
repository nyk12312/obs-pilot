"""Read and operate OBS's own windows and dialogs through Windows UI Automation.
Only windows of the obs64.exe process are touched. No mouse or keyboard is
simulated unless action "click_input" / "type_keys" is asked for explicitly.

stdin: JSON {"cmd": "windows" | "tree" | "do" | "shot", ...}; stdout: JSON.
"""
import ctypes
import json
import struct
import subprocess
import sys
import time
import zlib
from ctypes import wintypes
from pathlib import Path

from pywinauto import Application
from pywinauto.findwindows import ElementNotFoundError


def obs_pid() -> int:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True).stdout.strip()
    if "obs64.exe" not in out:
        raise RuntimeError("OBS is not running")
    return int(out.splitlines()[0].split('","')[1])


def app():
    return Application(backend="uia").connect(process=obs_pid())


def windows(a):
    """Top-level OBS windows plus the dialogs and docks nested under them."""
    out = []

    def add(w, depth):
        out.append(w)
        if depth < 3:
            for c in w.children(control_type="Window"):
                add(c, depth + 1)

    for w in a.windows():
        if w.element_info.control_type in ("Window", "Dialog", "Pane"):
            add(w, 0)
    return out


def title_of(w) -> str:
    return w.element_info.name or w.window_text() or ""


def find_window(a, title):
    ws = windows(a)
    if not title:
        return ws[0]
    for w in ws:
        if title.lower() in title_of(w).lower() or title == (w.element_info.automation_id or ""):
            return w
    raise RuntimeError(f"no OBS window matching {title!r}; open: {[title_of(w) for w in ws]}")


def state(w) -> dict:
    d = {}
    ei = w.element_info
    try:
        d["value"] = w.iface_value.CurrentValue
    except Exception:
        pass
    try:
        d["toggle"] = w.iface_toggle.CurrentToggleState
    except Exception:
        pass
    try:
        d["selected"] = bool(w.iface_selection_item.CurrentIsSelected)
    except Exception:
        pass
    try:
        d["range"] = w.iface_range_value.CurrentValue
    except Exception:
        pass
    if not ei.enabled:
        d["enabled"] = False
    return d


def tree(w, max_depth, text_filter, path="", depth=0, out=None):
    out = [] if out is None else out
    for i, c in enumerate(w.children()):
        p = f"{path}.{i}" if path else str(i)
        ei = c.element_info
        row = {"path": p, "type": ei.control_type, "name": ei.name or ""}
        if ei.automation_id:
            row["id"] = ei.automation_id
        row.update(state(c))
        if not text_filter or text_filter.lower() in json.dumps(row, ensure_ascii=False).lower():
            out.append(row)
        if depth + 1 < max_depth:
            tree(c, max_depth, text_filter, p, depth + 1, out)
    return out


def locate(w, req):
    if req.get("path"):
        for i in str(req["path"]).split("."):
            w = w.children()[int(i)]
        return w
    crit = {}
    if req.get("name") is not None:
        crit["title"] = req["name"]
    if req.get("type"):
        crit["control_type"] = req["type"]
    found = w.descendants(**crit)
    if req.get("id"):
        want = req["id"]
        crit["id"] = want
        found = [c for c in found
                 if (c.element_info.automation_id or "") == want
                 or (c.element_info.automation_id or "").endswith("." + want)]
    if not found:
        raise ElementNotFoundError(f"no control matching {crit}")
    return found[int(req.get("index", 0))]


VK = {"UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27, "HOME": 0x24, "END": 0x23,
      "PGUP": 0x21, "PGDN": 0x22, "TAB": 0x09, "ENTER": 0x0D, "SPACE": 0x20, "ESC": 0x1B,
      "BACK": 0x08, "DEL": 0x2E, "F2": 0x71}


def post_keys(hwnd, keys):
    """Post keystrokes to one OBS window's message queue (no global input,
    the user's mouse and keyboard are untouched). Keys: VK names or 'text:...'."""
    pm = ctypes.windll.user32.PostMessageW
    for k in keys:
        if k.startswith("text:"):
            for ch in k[5:]:
                pm(wintypes.HWND(hwnd), 0x0102, ord(ch), 1)  # WM_CHAR
        else:
            vk = VK[k.upper()]
            pm(wintypes.HWND(hwnd), 0x0100, vk, 1)
            pm(wintypes.HWND(hwnd), 0x0101, vk, 0xC0000001)
        time.sleep(0.03)
    time.sleep(0.3)


def top_hwnd(c):
    w = c
    while w.element_info.handle in (None, 0) or w.element_info.control_type not in ("Window", "Dialog"):
        w = w.parent()
    return w.element_info.handle


def select_list_item(c):
    """Make a list item the current one (Qt switches pages on that), not just selected."""
    lst = c.parent()
    items = lst.children(control_type="ListItem")
    idx = next(i for i, x in enumerate(items) if x.element_info.runtime_id == c.element_info.runtime_id)
    for target in (c, items[0], lst):  # Qt accepts focus on items, not always on the list
        try:
            target.element_info.element.SetFocus()
            break
        except Exception:
            continue
    time.sleep(0.25)
    hwnd = top_hwnd(lst)
    for _ in range(4):
        post_keys(hwnd, ["HOME"] + ["DOWN"] * idx)
        time.sleep(0.2)
        if c.iface_selection_item.CurrentIsSelected:
            return {"selected": True, "index": idx}
    return {"selected": False, "index": idx}


def do(c, action, value):
    if action == "invoke":
        try:
            c.iface_invoke.Invoke()
        except Exception:
            c.iface_legacy_iaccessible.DoDefaultAction()
    elif action == "toggle":
        c.iface_toggle.Toggle()
    elif action == "check":
        if c.iface_toggle.CurrentToggleState != (1 if value in (True, None, 1) else 0):
            c.iface_toggle.Toggle()
    elif action == "set_text":
        c.iface_value.SetValue(str(value))
    elif action == "set_range":
        c.iface_range_value.SetValue(float(value))
    elif action == "select":
        if value is None and c.element_info.control_type == "ListItem":
            return select_list_item(c)
        if value is None:
            c.iface_selection_item.Select()
        else:
            c.select(value)
    elif action == "keys":  # posted to the window, no global input
        c.element_info.element.SetFocus()
        time.sleep(0.1)
        post_keys(top_hwnd(c), value if isinstance(value, list) else [value])
    elif action == "expand":
        c.iface_expand_collapse.Expand()
    elif action == "collapse":
        c.iface_expand_collapse.Collapse()
    elif action == "focus":
        c.set_focus()
    elif action == "close":
        c.close()
    elif action == "click_input":  # real mouse click, last resort
        c.click_input()
    elif action == "type_keys":  # real keystrokes into the control, last resort
        c.type_keys(str(value), with_spaces=True)
    else:
        raise ValueError(f"unknown action {action}")
    return state(c)


def shot(w, path: Path) -> str:
    """Capture one OBS window with PrintWindow (works when covered) and save a PNG."""
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    for f in (user32.GetWindowDC, gdi32.CreateCompatibleDC, gdi32.CreateCompatibleBitmap, gdi32.SelectObject):
        f.restype = ctypes.c_void_p
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    hwnd = w.handle
    r = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    width, height = r.right - r.left, r.bottom - r.top
    wdc = ctypes.c_void_p(user32.GetWindowDC(wintypes.HWND(hwnd)))
    mdc = ctypes.c_void_p(gdi32.CreateCompatibleDC(wdc))
    bmp = ctypes.c_void_p(gdi32.CreateCompatibleBitmap(wdc, width, height))
    gdi32.SelectObject(mdc, bmp)
    user32.PrintWindow(wintypes.HWND(hwnd), mdc, 2)
    bi = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(width * height * 4)
    gdi32.GetDIBits(mdc, bmp, 0, height, buf, bi, 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mdc)
    user32.ReleaseDC(wintypes.HWND(hwnd), wdc)
    raw = bytearray()
    row = width * 4
    data = buf.raw
    for y in range(height):
        line = bytearray(data[y * row:(y + 1) * row])
        line[0::4], line[2::4] = line[2::4], line[0::4]  # BGRA -> RGBA
        line[3::4] = b"\xff" * width
        raw += b"\x00" + line

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(png)
    return str(path)


def main():
    req = json.loads(sys.stdin.read())
    a = app()
    cmd = req["cmd"]
    if cmd == "windows":
        res = [{"title": title_of(w), "id": w.element_info.automation_id,
                "class": w.element_info.class_name, "handle": w.handle} for w in windows(a)]
    else:
        w = find_window(a, req.get("window"))
        if cmd == "tree":
            res = tree(w, int(req.get("max_depth", 8)), req.get("filter"))
        elif cmd == "do":
            target = w if req.get("target") == "window" else locate(w, req)
            res = do(target, req["action"], req.get("value"))
        elif cmd == "shot":
            res = shot(w, Path(req["out"]))
        else:
            raise ValueError(cmd)
    print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
