"""Channel protocol v2: the colour cells tmux paints on its last status row.

  1. encode/decode round trip with the +-1 guard band on every channel, foreign colours
     rejected, and no data colour reads as the marker or as another group
  2. real tmux renders the groups in order with the right widths, per pane, and the global
     defaults (from tmux/clawdtron.tmux.conf) for a pane the hook never wrote
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import REPO  # noqa: E402

import protocol as P  # noqa: E402

CONF = REPO / "tmux" / "clawdtron.tmux.conf"
TMUX = shutil.which("tmux")
OFFS = (-1, 0, 1)


def _hex(rgb):
    return "#%02x%02x%02x" % rgb


def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


class TestCodec(unittest.TestCase):
    def test_roundtrip_tolerance_and_no_aliasing(self):
        sigs = [P.SIG[n] for n in P.GROUPS]
        bad = []
        for s in sigs:
            for g in range(64):
                for b in sorted({0, g, 63 - g, 63}):
                    h = P.encode(s, g, b)
                    self.assertEqual(h, "#%02x%02x%02x" % (s, 4 * g + 2, 4 * b + 2))
                    r0, g0, b0 = _rgb(h)
                    for dr in OFFS:
                        for dg in OFFS:
                            for db in OFFS:
                                rgb = (r0 + dr, g0 + dg, b0 + db)
                                if P.decode(rgb) != (s, g, b):          # +-1 on any channel is still v
                                    bad.append(("decode", rgb))
                                if P.is_marker(rgb):
                                    bad.append(("marker", rgb))
                                for other in sigs:                   # the shader's per-group R check
                                    if (abs(rgb[0] - other) < P.CHANNEL_TOL) != (other == s):
                                        bad.append(("alias", other, rgb))
        for dr in OFFS:
            for dg in OFFS:
                for db in OFFS:
                    mk = (P.MARK_RGB[0] + dr, P.MARK_RGB[1] + dg, P.MARK_RGB[2] + db)
                    if not P.is_marker(mk) or any(abs(mk[0] - o) < P.CHANNEL_TOL for o in sigs):
                        bad.append(("marker", mk))
        self.assertEqual(bad[:5], [])
        # off by 2, foreign colours and the old v1 state cell are not ours
        for rgb in ((0, 0, 0), (255, 255, 255), (0x10, 6, 6), (0x0e, 8, 6), (0x0e, 6, 4), (0x26, 6, 6)):
            self.assertIsNone(P.decode(rgb), rgb)
        self.assertNotEqual((P.decode((0x0b, 6, 6)) or (None,))[0], P.SIG["scene"])


@unittest.skipIf(TMUX is None, "tmux not installed")
class TestTmuxRender(unittest.TestCase):
    def setUp(self):
        self.sock = f"clawdtest-{os.getpid()}-{self._testMethodName}"
        self.env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
        self.env["PATH"] = os.pathsep.join(p for p in self.env.get("PATH", "").split(os.pathsep)
                                           if not p.startswith("/mnt/"))
        self.addCleanup(lambda: subprocess.run([TMUX, "-L", self.sock, "kill-server"],
                                               capture_output=True, env=self.env))
        self.tmux("-f", str(CONF), "new", "-d", "-s", "t", "-x", "120", "-y", "30")
        self.tmux("split-window", "-d", "-t", "t")

    def tmux(self, *args) -> str:
        r = subprocess.run([TMUX, "-L", self.sock, *args], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def render(self, target: str) -> list[tuple[str, int]]:
        out = self.tmux("display", "-p", "-t", target, "#{E:status-format[4]}").rstrip("\n")
        runs = re.findall(r"#\[bg=(#[0-9a-f]{6})\]( *)", out)
        self.assertEqual("".join(f"#[bg={c}]{s}" for c, s in runs) + "#[default]", out, "unexpected text in the row")
        return [(c, len(s)) for c, s in runs]

    def expected(self, values: dict[str, str]) -> list[tuple[str, int]]:
        return [(_hex(P.MARK_RGB), P.MARK_CELLS)] + [(values[n], P.GROUP_CELLS) for n in P.GROUPS]

    def test_tmux_renders_groups_per_pane_with_defaults(self):
        a, b = self.tmux("list-panes", "-t", "t", "-F", "#{pane_id}").split()
        mine = {
            "scene": P.encode(P.SIG["scene"], 1, 37),
            "rand": P.encode(P.SIG["rand"], 5, 2),
            "play": P.encode(P.SIG["play"], 12, 40),
            "hw": P.encode(P.SIG["hw"], *P.pack_hw(1, 2, 1, 4)),
            "team": P.encode(P.SIG["team"], *P.pack_team(3, True, 9)),
            "meter": P.encode(P.SIG["meter"], 50, 0),
        }
        for n, v in mine.items():
            self.tmux("set", "-p", "-t", a, f"@clawd_{n}", v)
        self.assertEqual(self.render(a), self.expected(mine))
        self.assertEqual(self.render(b), self.expected(P.DEFAULTS), "a pane without options shows the defaults")
        # the real status row is drawn for the session's active pane
        self.tmux("select-pane", "-t", a)
        self.assertEqual(self.render("t"), self.expected(mine))
        self.tmux("select-pane", "-t", b)
        self.assertEqual(self.render("t"), self.expected(P.DEFAULTS))
        for (c, _), n in zip(self.render(a)[1:], P.GROUPS):
            self.assertEqual(P.decode(_rgb(c))[0], P.SIG[n])


if __name__ == "__main__":
    unittest.main()
