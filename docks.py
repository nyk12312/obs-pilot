"""Build a Qt QMainWindow dock-state blob for OBS.

Reads a JSON spec on stdin, prints the base64 state on stdout.
Spec:
{
  "width": 1920, "height": 1040, "side_docks": true,
  "areas": {
    "left":   {"size": 260, "groups": [{"docks": ["scenesDock"], "size": 300}, ...]},
    "right":  {...}, "top": {...}, "bottom": {...}
  },
  "hidden": ["transitionsDock", ...]
}
A group is a set of docks tabbed together; the first is the visible tab.
Left/right areas stack their groups vertically, top/bottom place them side by side.
"""
import base64
import json
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDockWidget, QMainWindow, QWidget  # noqa: E402

AREAS = {
    "left": Qt.LeftDockWidgetArea,
    "right": Qt.RightDockWidgetArea,
    "top": Qt.TopDockWidgetArea,
    "bottom": Qt.BottomDockWidgetArea,
}


def build(spec: dict) -> str:
    app = QApplication.instance() or QApplication([])
    win = QMainWindow()
    win.setDockOptions(
        QMainWindow.AnimatedDocks | QMainWindow.AllowNestedDocks | QMainWindow.AllowTabbedDocks
    )
    win.resize(int(spec.get("width", 1920)), int(spec.get("height", 1040)))
    central = QWidget()
    central.setMinimumSize(320, 180)
    win.setCentralWidget(central)

    if spec.get("side_docks", True):
        win.setCorner(Qt.TopLeftCorner, Qt.LeftDockWidgetArea)
        win.setCorner(Qt.BottomLeftCorner, Qt.LeftDockWidgetArea)
        win.setCorner(Qt.TopRightCorner, Qt.RightDockWidgetArea)
        win.setCorner(Qt.BottomRightCorner, Qt.RightDockWidgetArea)

    def make(name: str) -> QDockWidget:
        d = QDockWidget(name, win)
        d.setObjectName(name)
        d.setWidget(QWidget())
        return d

    area_firsts = []  # (first dock, area size, is_side)
    stacks = []  # (docks, sizes, orientation)
    for area_name, area in (spec.get("areas") or {}).items():
        qarea = AREAS[area_name]
        side = area_name in ("left", "right")
        stack_orient = Qt.Vertical if side else Qt.Horizontal
        firsts, sizes = [], []
        for group in area.get("groups", []):
            docks = [make(n) for n in group["docks"]]
            win.addDockWidget(qarea, docks[0], stack_orient)
            for other in docks[1:]:
                win.tabifyDockWidget(docks[0], other)
            firsts.append(docks[0])
            sizes.append(int(group.get("size", 300)))
        if firsts:
            area_firsts.append((firsts[0], int(area.get("size", 300)), side))
            stacks.append((firsts, sizes, stack_orient))

    hidden = [make(n) for n in spec.get("hidden", [])]
    for d in hidden:
        win.addDockWidget(Qt.BottomDockWidgetArea, d)

    win.show()
    app.processEvents()
    for d in hidden:
        d.hide()
    for stack_docks, sizes, orient in stacks:
        for d in stack_docks:
            d.raise_()
        if len(stack_docks) > 1:
            win.resizeDocks(stack_docks, sizes, orient)
    for first, size, side in area_firsts:
        win.resizeDocks([first], [size], Qt.Horizontal if side else Qt.Vertical)
    app.processEvents()
    return bytes(win.saveState().toBase64()).decode("ascii")


if __name__ == "__main__":
    print(build(json.loads(sys.stdin.read())))
