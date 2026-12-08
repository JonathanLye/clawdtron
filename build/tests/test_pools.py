"""The animation pools as the hook and the shader see them (the committed hooks/clawd-pools.sh and
shaders/clawdtron.hlsl; test_build.py checks both are what the build makes today).

  1. every pool member's sheet and meta exist in assets/
  2. the hook's CLAWD_POOL ids, member counts and the shader's POOL rows / POOL_* defines agree
  3. each oneshot member's CLAWD_FRAMES (the stepper's frame times) are the clip's frame times,
     sum to the clip length and match the shader's MFR end times
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ASSETS, REPO, SHADERS  # noqa: E402  (also puts build/ on sys.path)

import pools  # noqa: E402

POOLS_SH = REPO / "hooks" / "clawd-pools.sh"
HLSL = SHADERS / "clawdtron.hlsl"


def _array(hlsl: str, name: str) -> list[list[float]]:
    """Rows of a generated `static const floatN NAME[...] = { floatN(...), ... };` table."""
    m = re.search(r"static const float\d? " + name + r"\[\w+\] = \{(.*?)\};", hlsl, re.S)
    assert m, f"table {name} missing"
    rows = re.findall(r"float\d\(([^)]*)\)", m.group(1))
    if not rows:  # a scalar table: `static const float NAME[...] = { 0.0, 1.0, ... };`
        return [[float(v)] for v in m.group(1).split(",") if v.strip()]
    return [[float(v) for v in row.split(",")] for row in rows]


def _define(hlsl: str, name: str) -> float:
    m = re.search(r"#define " + name + r" (\S+)", hlsl)
    assert m, f"define {name} missing"
    return float(m.group(1))


def _bash_tables() -> dict[str, dict[str, str]]:
    """CLAWD_POOL, CLAWD_NMEM and CLAWD_FRAMES from the committed hooks/clawd-pools.sh, one bash call."""
    script = ('source "$1"; for a in CLAWD_POOL CLAWD_NMEM CLAWD_FRAMES; do declare -n t=$a; '
              'for k in "${!t[@]}"; do printf "%s\\t%s\\t%s\\n" "$a" "$k" "${t[$k]}"; done; done')
    proc = subprocess.run(["bash", "-c", script, "_", str(POOLS_SH)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    out: dict[str, dict[str, str]] = {"CLAWD_POOL": {}, "CLAWD_NMEM": {}, "CLAWD_FRAMES": {}}
    for line in proc.stdout.splitlines():
        a, k, v = line.split("\t")
        out[a][k] = v
    return out


def _meta(nnn: str) -> dict:
    return json.loads((ASSETS / "meta" / f"{nnn}.json").read_text(encoding="utf-8"))


class TestPools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sh = _bash_tables()
        cls.hlsl = HLSL.read_text(encoding="ascii")

    def test_every_member_clip_exists_in_assets(self):
        for p in pools.POOLS:
            for nnn, loops in p.members:
                self.assertTrue((ASSETS / "sheets" / f"{nnn}.png").is_file(), (p.name, nnn))
                self.assertTrue((ASSETS / "meta" / f"{nnn}.json").is_file(), (p.name, nnn))
                self.assertGreaterEqual(loops, 1)

    def test_bash_pool_ids_match_hlsl(self):
        pool_rows = _array(self.hlsl, "POOL")
        oneshot = _array(self.hlsl, "POOL_ONESHOT")
        self.assertEqual(len(pool_rows), len(pools.POOLS))
        self.assertEqual(set(self.sh["CLAWD_POOL"]), {p.name for p in pools.POOLS})
        for p in pools.POOLS:
            idx = int(self.sh["CLAWD_POOL"][p.name])
            self.assertEqual(idx, pools.pool_index(p.name), p.name)
            self.assertEqual(_define(self.hlsl, "POOL_" + p.name.upper().replace("@", "_")), idx, p.name)
            self.assertEqual(int(self.sh["CLAWD_NMEM"][p.name]), len(p.members), p.name)
            self.assertEqual(pool_rows[idx][1], len(p.members), p.name)
            self.assertEqual(oneshot[idx][0], 1.0 if p.kind == "oneshot" else 0.0, p.name)

    def test_oneshot_frame_tables_match_the_clips(self):
        pool_rows, members, mfr = (_array(self.hlsl, t) for t in ("POOL", "MEMBER", "MFR"))
        checked = 0
        for p in pools.POOLS:
            idx = pools.pool_index(p.name)
            for k, (nnn, loops) in enumerate(p.members):
                key = f"{p.name}.{k}"
                if p.kind != "oneshot":
                    self.assertNotIn(key, self.sh["CLAWD_FRAMES"])
                    continue
                ms = [int(v) for v in self.sh["CLAWD_FRAMES"][key].split()]
                clip = _meta(nnn)["frames"]
                self.assertEqual(ms, clip["durations_ms"] * loops, key)
                self.assertEqual(sum(ms), clip["total_ms"] * loops, key)
                first, count, start, length = members[int(pool_rows[idx][0]) + k]
                rows = mfr[int(first): int(first + count)]
                self.assertEqual(len(ms), count, key)
                ends = [round((r[0] - start) * 1000) for r in rows]
                self.assertEqual(ends, [sum(ms[:i + 1]) for i in range(len(ms))], key)
                self.assertAlmostEqual(length * 1000, sum(ms), places=0)
                checked += 1
        self.assertGreater(checked, 20)


if __name__ == "__main__":
    unittest.main()
