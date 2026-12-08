"""Animation pools: which Clawd 400 clips play for each Claude Code moment (spec section 7).

One Python source for the shader tables (POOL / MEMBER / MFR in the generated block) and
the bash table hooks/clawd-pools.sh, both written by build/build_atlas.py.

Pool ids are the index in POOLS; pool 0 is the walking day timeline (build_timeline), not
a member list. The hook picks a pool (and, in season, its `<pool>@<season>` variant); the
shader picks a member by hash(seed, floor(Time / rotate_s)) for "loop" pools, while
"oneshot" members are played frame by frame by the hook's stepper (<= MAX_ONESHOT_FRAMES).

Member tuples are (clip number, loops): the clip's frames repeated `loops` times. Loop counts
above 1 carry over from the v1 STATES table (190 x2, 173 x5, 018 x3, 076 x2, 062 x2); for a
oneshot member the stepper plays the repeated frames, so the repeat stays visible.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

WALK, STOP, BUSY, SLEEP = 0, 1, 2, 3

MAX_ONESHOT_FRAMES = 62  # P group: frame 0..62, 63 = shader plays on its own
MAX_MEMBERS = 64  # R group carries the member number 0..63


@dataclass
class Pool:
    name: str
    kind: Literal["loop", "oneshot"]
    members: list[tuple[str, int]]
    rotate_s: float = 12.0
    flag: int = STOP


def _m(*clips: str | tuple[str, int]) -> list[tuple[str, int]]:
    return [c if isinstance(c, tuple) else (c, 1) for c in clips]


def L(name, *clips, rotate_s=12.0, flag=STOP):
    return Pool(name, "loop", _m(*clips), rotate_s, flag)


def O(name, *clips, flag=STOP):
    return Pool(name, "oneshot", _m(*clips), 12.0, flag)


BASE_POOLS: list[Pool] = [
    Pool("day", "loop", []),  # the walking day timeline
    O("start", "026", ("076", 2), "029"),
    O("end", "027"),
    L("think", ("190", 2), "019", "036", "218", rotate_s=12.0),
    L("plan", "338", "214"),
    L("bash", "174", "178", "175", flag=BUSY),
    L("bash_test", "179", flag=BUSY),
    L("bash_merge", "181", flag=BUSY),
    L("bash_git", "182", flag=BUSY),
    L("bash_push", "180", "197", flag=BUSY),
    L("bash_prmerge", "219", flag=BUSY),
    L("bash_install", "226", flag=BUSY),
    L("bash_sudo", "224", flag=BUSY),
    L("bash_zip", "232", flag=BUSY),
    L("bash_ping", "222", flag=BUSY),
    L("bash_reboot", "229", flag=BUSY),
    L("edit", ("173", 5), "227", "183", "212", "204", flag=BUSY),
    L("read", "192", "022", "024"),
    L("search", "177", "305"),
    L("web", "207", "297", flag=BUSY),
    L("mcp", "209", flag=BUSY),
    L("team1", "321", flag=BUSY),
    L("team2", "194", flag=BUSY),
    L("team3", "271", flag=BUSY),
    L("wait", "224", "087", "339", "094"),
    O("error", "230", "101", "107", "225"),
    O("error_404", "188"),
    L("limit", "206"),
    L("server", "185"),
    O("compact", "232"),
    L("tidy", "135", "136"),
    O("done", "193", ("062", 2), "056", "228"),
    L("after", "092", "007", "020", "184", rotate_s=20.0),
    L("sleepy", "109", "023", "147", rotate_s=20.0, flag=SLEEP),
    O("model", "302"),
    L("helpers", ("018", 3), ("173", 5), "174", "192", "177", "184", flag=BUSY),
]

SEASONS: dict[str, list[str]] = {
    "xmas": ["357", "358", "359", "361", "363", "364"],
    "newyear": ["365", "366", "367", "368"],
    "spring": ["369", "370", "371", "372", "373"],
    "halloween": [f"{n:03d}" for n in range(349, 357)],
    "midautumn": ["374"],
}
SEASONAL_BASES = ("start", "done", "after")


def _seasonal(base_pools: list[Pool]) -> list[Pool]:
    by_name = {p.name: p for p in base_pools}
    out = []
    for base in SEASONAL_BASES:
        p = by_name[base]
        for season, clips in SEASONS.items():
            out.append(Pool(f"{base}@{season}", p.kind, p.members + _m(*clips), p.rotate_s, p.flag))
    return out


POOLS: list[Pool] = BASE_POOLS + _seasonal(BASE_POOLS)


def pool_index(name: str) -> int:
    for i, p in enumerate(POOLS):
        if p.name == name:
            return i
    raise KeyError(name)
