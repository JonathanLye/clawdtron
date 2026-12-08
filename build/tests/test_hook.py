"""hooks/clawd-state.sh against a real tmux server on a private socket.

  1. every main moment lands its scene pool in @clawd_scene: each event class, Bash commands
     through the classifier, a seasonal variant in season; unknown / bad input writes nothing
  2. the @clawd_seq guard drops an older hook that finishes last
  3. needs-you (power LED blinking) is held against subagent events and cleared by the main agent
  4. writes are pane scoped: another pane keeps the global defaults
  5. a session boundary (end / startup / resume / clear, not compact) clears the meter and effort
  6. the main Stop sets the helper count to the running background subagents and stops a walk-in
  7. concurrent SubagentStart / SubagentStop keep the count under the lock, with walk-in / walk-out
  8. hostile event text never reaches a shell or a tmux command string
  9. never blocks or fails: outside tmux, without tmux or jq -> exit 0, no output, nothing written
 10. --step plays a oneshot's frames in order, then frame 63 and the after pool; a newer event
     stops it
 11. CLAWD_TIME_SCALE (the tests' clock knob) is honoured only as a positive number
 12. hooks/claude-settings.example.json wires every handled event to the hook, async
 13. hooks/clawd-meter.sh writes the meter colour once per value; bad input is silent

Hook runs get PATH without WSL's /mnt/* dirs (a command-not-found lookup there is slow and can
hang). Stepper tests set CLAWD_TIME_SCALE so an 8 s hold takes 2 s; everything else runs at
real speed.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import REPO  # noqa: E402

import pools  # noqa: E402
import protocol as P  # noqa: E402

HOOK = REPO / "hooks" / "clawd-state.sh"
METER = REPO / "hooks" / "clawd-meter.sh"
SETTINGS = REPO / "hooks" / "claude-settings.example.json"
CONF = REPO / "tmux" / "clawdtron.tmux.conf"
TMUX = shutil.which("tmux")
JQ = shutil.which("jq")
BASH = shutil.which("bash")
OFF_SEASON = "20270601"
FAST = "0.25"   # CLAWD_TIME_SCALE for the stepper tests
STRIP = ("TMUX", "TMUX_PANE", "CLAWD_TODAY", "CLAWD_SEQ_MS", "CLAWD_TIME_SCALE",
         *"EV TOOL NTYPE SRC CMD AGENT PMODE ERR ELEVEL MODE AGENTS EFFORT_PREV PWR_PREV SW_PREV".split())


def base_env() -> dict:
    e = {k: v for k, v in os.environ.items() if k not in STRIP}
    e["PATH"] = os.pathsep.join(p for p in e.get("PATH", "").split(os.pathsep) if not p.startswith("/mnt/"))
    e["CLAWD_TODAY"] = OFF_SEASON
    return e


def fields(name: str, hexcol: str) -> dict:
    d = P.decode(tuple(int(hexcol[i:i + 2], 16) for i in (1, 3, 5)))
    assert d is not None and d[0] == P.SIG[name], (name, hexcol)
    return P._fields(name, d[1], d[2])


_tables: dict | None = None


def tables() -> dict:
    """CLAWD_NMEM and CLAWD_FRAMES from hooks/clawd-pools.sh (one bash call, cached)."""
    global _tables
    if _tables is None:
        script = ('source "$1"; for k in "${!CLAWD_NMEM[@]}"; do echo "N $k ${CLAWD_NMEM[$k]}"; done; '
                  'for k in "${!CLAWD_FRAMES[@]}"; do echo "F $k ${CLAWD_FRAMES[$k]}"; done')
        out = subprocess.run([BASH, "-c", script, "_", str(REPO / "hooks" / "clawd-pools.sh")],
                             capture_output=True, text=True, env=base_env()).stdout
        _tables = {"nmem": {}, "frames": {}}
        for kind, k, *v in (line.split() for line in out.splitlines()):
            if kind == "N":
                _tables["nmem"][k] = int(v[0])
            else:
                _tables["frames"][k] = [int(x) for x in v]
    return _tables


_counter = 0


class Server:
    """A private tmux server; close() kills the server and every stepper still running against it."""

    def __init__(self):
        global _counter
        _counter += 1
        self.name = f"clawdtest-{os.getpid()}-{_counter}"
        self.closed = False
        self.rundir = tempfile.mkdtemp(prefix="clawdrun-")   # lock files: real panes share %N ids
        self.t("-f", str(CONF), "new", "-d", "-x", "120", "-y", "30")
        out = self.t("display", "-p", "#{socket_path}|#{pid}|#{pane_id}").split("|")
        self.socket, self.pid, first = out
        self.panes = [first]

    def t(self, *args, check=True) -> str:
        r = subprocess.run([TMUX, "-L", self.name, *args], capture_output=True, text=True,
                           env=base_env(), timeout=10)
        if check and r.returncode != 0:
            raise AssertionError(f"tmux {args} failed: {r.stderr}")
        return r.stdout.rstrip("\n")

    def new_pane(self) -> str:
        p = self.t("new-window", "-d", "-P", "-F", "#{pane_id}")
        self.panes.append(p)
        return p

    def split(self, pane: str) -> str:
        p = self.t("split-window", "-t", pane, "-P", "-F", "#{pane_id}")   # new pane becomes active
        self.panes.append(p)
        return p

    def opt(self, pane: str, name: str) -> str:
        """Effective value (pane, else global) as the status line sees it."""
        return self.t("display", "-p", "-t", pane, "#{@clawd_%s}" % name)

    def pane_opt(self, pane: str, name: str) -> str:
        return self.t("show", "-p", "-t", pane, "-v", "@clawd_" + name, check=False)

    def setp(self, pane: str, name: str, value: str):
        self.t("set", "-p", "-t", pane, "@clawd_" + name, value)

    def sample(self, pane: str, names: tuple[str, ...]) -> dict:
        """Effective values of several options in one tmux call (one consistent snapshot)."""
        out = self.t("display", "-p", "-t", pane, "|".join("#{@clawd_%s}" % n for n in names))
        return dict(zip(names, out.split("|")))

    def env(self, pane: str, drop: tuple[str, ...] = (), **extra) -> dict:
        e = base_env()
        e["TMUX"] = f"{self.socket},{self.pid},0"
        e["TMUX_PANE"] = pane
        e["XDG_RUNTIME_DIR"] = self.rundir
        e.update({k: str(v) for k, v in extra.items()})
        for k in drop:
            e.pop(k, None)
        return e

    def run(self, pane: str, payload: dict | str, *args, cmd=None, cwd=None, drop=(), **extra):
        data = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run(cmd or [str(HOOK), *args], input=data, capture_output=True, text=True,
                              env=self.env(pane, drop, **extra), timeout=10, cwd=cwd)

    def spawn(self, pane: str, payload: dict, **extra) -> subprocess.Popen:
        """Start the hook without waiting for it (payload written, stdin closed)."""
        pr = subprocess.Popen([str(HOOK)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, env=self.env(pane, **extra))
        pr.stdin.write(json.dumps(payload))
        pr.stdin.close()
        return pr

    def steppers(self, mode: str = "") -> list[int]:
        """pids of hook processes (optionally one stepper mode) running against this server."""
        pids = []
        for d in Path("/proc").iterdir():
            if not d.name.isdigit():
                continue
            try:
                cmd = (d / "cmdline").read_bytes()
                if b"clawd-state.sh" not in cmd or (mode and b"\0" + mode.encode() + b"\0" not in cmd):
                    continue
                env = (d / "environ").read_bytes().split(b"\0")
            except OSError:
                continue
            if any(v.startswith(b"TMUX=" + self.socket.encode() + b",") for v in env):
                pids.append(int(d.name))
        return pids

    def kill_steppers(self):
        for pid in self.steppers():
            try:
                os.killpg(pid, signal.SIGTERM)   # setsid -f: each stepper leads its own group
            except (ProcessLookupError, PermissionError):
                pass

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.kill_steppers()
        self.t("kill-server", check=False)
        self.kill_steppers()   # one that was still starting up (setsid -f) on the first sweep
        shutil.rmtree(self.rundir, ignore_errors=True)


def pre(tool: str, **kw) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": tool, **kw}


def bash_cmd(command: str) -> dict:
    return pre("Bash", tool_input={"command": command})


def ev(name: str, **kw) -> dict:
    return {"hook_event_name": name, **kw}


def watch(s: Server, pane: str, names: tuple[str, ...], seconds: float, until=None) -> list[tuple[float, dict]]:
    """Sample the options about every 20 ms for up to `seconds`, or until until(snapshot)."""
    t0 = time.monotonic()
    out = []
    while time.monotonic() - t0 < seconds:
        now = time.monotonic()
        snap = s.sample(pane, names)
        out.append((now - t0, snap))
        if until and until(snap):
            break
        time.sleep(max(0.0, 0.02 - (time.monotonic() - now)))
    return out


@unittest.skipUnless(TMUX and JQ, "needs tmux and jq")
class HookCase(unittest.TestCase):
    def setUp(self):
        self.s = Server()
        self.addCleanup(self.s.close)

    def scene(self, pane: str) -> int:
        return fields("scene", self.s.opt(pane, "scene"))["scene"]

    def hw(self, pane: str) -> dict:
        return fields("hw", self.s.opt(pane, "hw"))

    def team(self, pane: str) -> dict:
        return fields("team", self.s.opt(pane, "team"))

    def assertQuiet(self, r):
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def assertNothingWritten(self, pane: str):
        for name in ("scene", "hw", "seq", "tok", "mode"):
            self.assertEqual(self.s.pane_opt(pane, name), "", name)


# (label, payload, preset pane options, extra env, expected pool name; None: writes nothing)
EVENTS = [
    ("start", ev("SessionStart", source="startup"), {}, {}, "start"),
    ("end", ev("SessionEnd"), {}, {}, "end"),
    ("think", ev("UserPromptSubmit"), {}, {}, "think"),
    ("plan", ev("UserPromptSubmit", permission_mode="plan"), {}, {}, "plan"),
    ("edit", pre("Edit"), {}, {}, "edit"),
    ("read", pre("Read"), {}, {}, "read"),
    ("search", pre("Grep"), {}, {}, "search"),
    ("web", pre("WebFetch"), {}, {}, "web"),
    ("mcp", pre("mcp__exa__search"), {}, {}, "mcp"),
    ("team1", pre("Agent"), {}, {}, "team1"),
    ("team3", pre("Agent"), {"agents": "3"}, {}, "team3"),
    ("helpers make thinking a team scene", ev("UserPromptSubmit"), {"agents": "2"}, {}, "team2"),
    ("wait permission", ev("PermissionRequest", tool_name="Bash"), {}, {}, "wait"),
    ("wait notification", ev("Notification", notification_type="permission_prompt"), {}, {}, "wait"),
    ("wait question", pre("AskUserQuestion"), {}, {}, "wait"),
    ("sleepy", ev("Notification", notification_type="idle_prompt"), {}, {}, "sleepy"),
    ("error", ev("PostToolUseFailure", tool_name="Bash", error="exit status 2"), {}, {}, "error"),
    ("error_404", ev("PostToolUseFailure", tool_name="Read", error="File does not exist: No such file"),
     {}, {}, "error_404"),
    ("compact", ev("PreCompact"), {}, {}, "compact"),
    ("tidy", ev("PostCompact"), {}, {}, "tidy"),
    ("done", ev("Stop"), {}, {}, "done"),
    ("limit", ev("StopFailure", error="rate_limit"), {}, {}, "limit"),
    ("server", ev("StopFailure", error="server_error"), {}, {}, "server"),
    ("model", ev("PreModelSwitch"), {}, {}, "model"),
    # the Bash classifier: one command per pool, plus the traps (first line only, env prefixes,
    # a word that only looks like a tool, a second command after ';')
    ("bash test", bash_cmd("uv run -q --with numpy python -m unittest"), {}, {}, "bash_test"),
    ("bash multiline", bash_cmd("pytest -q | tee log\ngit push"), {}, {}, "bash_test"),
    ("bash git", bash_cmd("git log --oneline"), {}, {}, "bash_git"),
    ("bash push", bash_cmd("git push origin live-chin"), {}, {}, "bash_push"),
    ("bash merge", bash_cmd("git rebase -i HEAD~3"), {}, {}, "bash_merge"),
    ("bash prmerge", bash_cmd("gh pr merge 12 --squash"), {}, {}, "bash_prmerge"),
    ("bash install", bash_cmd("npm i -D x"), {}, {}, "bash_install"),
    ("bash sudo", bash_cmd("FOO=1 sudo apt update"), {}, {}, "bash_sudo"),
    ("bash zip", bash_cmd("tar xzf a.tgz"), {}, {}, "bash_zip"),
    ("bash ping", bash_cmd("curl -s http://x | jq ."), {}, {}, "bash_ping"),
    ("bash reboot", bash_cmd("systemctl restart nginx"), {}, {}, "bash_reboot"),
    ("bash plain", bash_cmd("ls -la"), {}, {}, "bash"),
    ("bash lookalike", bash_cmd("echo pytest"), {}, {}, "bash"),
    ("bash second command", bash_cmd("cd /tmp; pytest"), {}, {}, "bash"),
    # seasons: the oneshot pools get the season's extra clips
    ("xmas done", ev("Stop"), {}, {"CLAWD_TODAY": "20271210"}, "done@xmas"),
    ("spring start", ev("SessionStart", source="startup"), {}, {"CLAWD_TODAY": "20270206"}, "start@spring"),
    # nothing to show
    ("noop event", ev("PostModelSwitch"), {}, {}, None),
    ("not json", "not json at all", {}, {}, None),
]


class TestEvents(HookCase):
    def test_event_pool_table(self):
        for label, payload, preset, extra, name in EVENTS:
            with self.subTest(label):
                pane = self.s.new_pane()
                for k, v in preset.items():
                    self.s.setp(pane, k, v)
                self.assertQuiet(self.s.run(pane, payload, **extra))
                if name is None:
                    self.assertNothingWritten(pane)
                    continue
                snap = self.s.sample(pane, ("scene", "rand"))
                self.assertEqual(fields("scene", snap["scene"])["scene"], pools.pool_index(name))
                self.assertLess(fields("rand", snap["rand"])["member"], max(1, tables()["nmem"][name]))


class TestState(HookCase):
    def test_older_hook_finishing_last_is_dropped(self):
        pane = self.s.new_pane()
        self.s.run(pane, pre("Edit"), CLAWD_SEQ_MS=2000)                       # B
        before = self.s.sample(pane, ("scene", "hw", "seq", "mode"))
        self.assertQuiet(self.s.run(pane, ev("PermissionRequest"), CLAWD_SEQ_MS=1000))   # A, older
        self.assertEqual(self.s.sample(pane, ("scene", "hw", "seq", "mode")), before)
        self.assertEqual(before["seq"], "2000")

    def test_needs_you_held_against_subagents_cleared_by_main(self):
        pane = self.s.new_pane()
        self.s.run(pane, ev("PermissionRequest", tool_name="Bash"), CLAWD_SEQ_MS=1000)
        self.assertEqual(self.hw(pane)["pwr"], 2)
        self.assertEqual(self.s.pane_opt(pane, "mode"), "needs_you")
        scene = self.s.opt(pane, "scene")
        self.s.run(pane, pre("Read", agent_id="a1"), CLAWD_SEQ_MS=2000)        # subagent tool
        hw = self.hw(pane)
        self.assertEqual((hw["pwr"], hw["act"]), (2, 1))
        self.assertEqual(self.s.opt(pane, "scene"), scene)                      # no scene change
        self.s.run(pane, ev("SubagentStop", agent_id="a1"), CLAWD_SEQ_MS=2500)
        self.assertEqual(self.hw(pane)["pwr"], 2)
        self.s.run(pane, pre("Read"), CLAWD_SEQ_MS=3000)                       # main agent tool
        hw = self.hw(pane)
        self.assertEqual((hw["pwr"], hw["act"]), (1, 1))
        self.assertEqual(self.s.pane_opt(pane, "mode"), "")
        self.assertEqual(self.scene(pane), pools.pool_index("read"))

    def test_second_pane_keeps_global_defaults(self):
        pane = self.s.panes[0]
        other = self.s.split(pane)                         # other is now the active pane
        for i, payload in enumerate([ev("SessionStart", source="startup"), pre("Edit"),
                                     ev("PermissionRequest")]):
            self.s.run(pane, payload, CLAWD_SEQ_MS=1000 + i)
        self.assertEqual(self.scene(pane), pools.pool_index("wait"))
        for name in ("scene", "rand", "play", "hw", "team", "meter"):
            self.assertEqual(self.s.pane_opt(other, name), "", name)
            self.assertEqual(self.s.opt(other, name), P.DEFAULTS[name], name)

    def test_session_boundary_clears_meter_and_effort(self):
        red = P.encode(P.SIG["meter"], 60, 0)
        for label, source, cleared in (("end", None, True), ("startup", "startup", True),
                                       ("resume", "resume", True), ("clear", "clear", True),
                                       ("compact", "compact", False)):
            with self.subTest(label):
                pane = self.s.new_pane()
                self.s.setp(pane, "meter", red)
                self.s.run(pane, ev("UserPromptSubmit", effort={"level": "high"}), CLAWD_SEQ_MS=1000)
                self.assertEqual(self.hw(pane)["effort"], 3)
                payload = ev("SessionEnd") if source is None else ev("SessionStart", source=source)
                self.assertQuiet(self.s.run(pane, payload, CLAWD_SEQ_MS=2000))
                if cleared:
                    self.assertEqual(self.s.pane_opt(pane, "meter"), "")
                    self.assertEqual(self.s.opt(pane, "meter"), P.DEFAULTS["meter"])
                    self.assertEqual(self.hw(pane)["effort"], 0)
                else:
                    self.assertEqual(self.s.pane_opt(pane, "meter"), red)
                    self.assertEqual(self.hw(pane)["effort"], 3)


class TestTeam(HookCase):
    def burst(self, pane, name, k, samples):
        procs = [self.s.spawn(pane, ev(name, agent_id=f"a{i}", agent_type="general-purpose"),
                              CLAWD_TIME_SCALE=FAST) for i in range(k)]
        while any(pr.poll() is None for pr in procs):
            samples.append(self.s.sample(pane, ("agents",)))
            time.sleep(0.01)
        for pr in procs:
            out, err = pr.communicate(timeout=10)
            self.assertEqual((pr.returncode, out, err), (0, "", ""))

    def test_concurrent_enter_leave_count(self):
        pane = self.s.new_pane()
        samples: list[dict] = []
        self.burst(pane, "SubagentStart", 5, samples)
        self.assertEqual(self.s.pane_opt(pane, "agents"), "5")
        t = self.team(pane)
        self.assertEqual((t["team"], t["leaving"]), (5, 0))
        walkin = [fields("team", s["team"]) for _, s in
                  watch(self.s, pane, ("team",), 3.0, until=lambda s: fields("team", s["team"])["teamFrame"] == 63)]
        self.assertTrue(any(x["teamFrame"] < 63 for x in walkin), "no walk-in frames")
        self.assertEqual(walkin[-1]["teamFrame"], 63)
        self.burst(pane, "SubagentStop", 5, samples)
        self.assertEqual(self.s.pane_opt(pane, "agents"), "0")
        walkout = [fields("team", s["team"]) for _, s in
                   watch(self.s, pane, ("team",), 3.0, until=lambda s: s["team"] == P.DEFAULTS["team"])]
        self.assertTrue(any(x["leaving"] == 1 and x["teamFrame"] < 63 and x["team"] == 1 for x in walkout),
                        walkout[:5])
        self.assertEqual(self.s.opt(pane, "team"), P.DEFAULTS["team"])
        for snap in samples:   # never lost or doubled an update under the lock
            if snap["agents"] != "":
                self.assertIn(int(snap["agents"]), range(6), snap)

    def test_stop_keeps_running_background_subagents(self):
        pane = self.s.new_pane()
        self.s.run(pane, ev("SubagentStart", agent_id="a1"), CLAWD_TIME_SCALE=FAST)
        self.s.run(pane, ev("SubagentStart", agent_id="a2"), CLAWD_TIME_SCALE=FAST)   # walk-in running
        tok = self.s.pane_opt(pane, "team_tok")
        tasks = [{"id": f"t{i}", "type": ty, "status": st, "description": "x"} for i, (ty, st) in enumerate(
            [("subagent", "running"), ("bash", "running"), ("subagent", "completed"), ("subagent", "running"),
             ("shell", "running"), ("subagent", "failed")])] + ["junk", 7, None, {"type": "subagent"}]
        self.assertQuiet(self.s.run(pane, ev("Stop", background_tasks=tasks)))
        self.assertEqual(self.scene(pane), pools.pool_index("done"))
        self.assertEqual(self.s.pane_opt(pane, "agents"), "2")
        self.assertNotEqual(self.s.pane_opt(pane, "team_tok"), tok)         # the walk-in stepper stops
        t = self.team(pane)
        self.assertEqual((t["team"], t["leaving"], t["teamFrame"]), (2, 0, 63))
        time.sleep(sum(tables()["frames"]["start.0"]) * float(FAST) / 1000 + 0.2)   # a stale walk-in has written by now
        t = self.team(pane)
        self.assertEqual((t["team"], t["leaving"], t["teamFrame"]), (2, 0, 63))


class TestInjection(HookCase):
    """Event text never reaches a tmux command string or a shell: hostile values decode to the
    expected pool and change nothing else."""

    def test_hostile_event_text(self):
        root = tempfile.mkdtemp(prefix="clawdinj-")
        self.addCleanup(shutil.rmtree, root, True)
        cwd = os.path.join(root, "cwd")
        os.mkdir(cwd)
        Path(cwd, "sudo").touch()      # an expanded glob would classify "* -n true" as bash_sudo
        listing = sorted(os.listdir(cwd))
        x_abs = os.path.join(root, "XABS")
        evil = (f"$(touch X) $(touch {x_abs}) `touch {x_abs}` ; touch {x_abs} #{{pane_id}} "
                f"#(touch {x_abs}) #[bg=red] 'sq' \"dq\" * ?")
        rows = [
            ("cmd subst", bash_cmd(f"git push $(touch X) `touch {x_abs}`"), "bash_push"),
            ("cmd tmux formats", bash_cmd(f"git log #{{pane_id}} #(touch {x_abs})"), "bash_git"),
            ("cmd glob decoy", bash_cmd("* -n true"), "bash"),
            ("cmd all", bash_cmd("pip install " + evil), "bash_install"),
            ("err", ev("PostToolUseFailure", tool_name="Bash", error=evil), "error"),
            ("tool name", pre(evil + "\nRead"), "think"),
            ("agent", ev("SubagentStart", agent_id=evil, agent_type=evil), None),
        ]
        glob_before = self.s.t("show", "-g")
        for label, payload, name in rows:
            with self.subTest(label):
                pane = self.s.new_pane()
                self.assertQuiet(self.s.run(pane, payload, cwd=cwd, CLAWD_TIME_SCALE="0.1"))
                if name is None:   # helper event: no scene change, the hw write still lands
                    self.assertEqual(self.s.pane_opt(pane, "scene"), "")
                    self.assertEqual(self.hw(pane)["pwr"], 1)
                else:
                    self.assertEqual(self.scene(pane), pools.pool_index(name))
        time.sleep(0.3)                # the steppers (scaled) have written by now
        self.assertEqual(sorted(os.listdir(cwd)), listing)
        self.assertFalse(os.path.exists(x_abs))
        self.assertFalse(os.path.exists(os.path.join(REPO, "X")))
        self.assertEqual(self.s.t("show", "-g"), glob_before)


class TestNeverFails(HookCase):
    def test_silent_exit_outside_tmux_or_without_tmux_or_jq(self):
        pane = self.s.new_pane()
        for drop in ("TMUX", "TMUX_PANE"):
            with self.subTest(f"no {drop}"):
                self.assertQuiet(self.s.run(pane, pre("Read"), drop=(drop,)))
        for missing, tools in (("tmux", ("jq", "setsid", "sleep")), ("jq", ("tmux", "setsid", "sleep"))):
            with self.subTest(f"no {missing}"):
                d = tempfile.mkdtemp(prefix="clawdhook-")
                self.addCleanup(shutil.rmtree, d, True)
                for tool in tools:
                    os.symlink(shutil.which(tool), os.path.join(d, tool))
                self.assertQuiet(self.s.run(pane, pre("Read"), cmd=[BASH, str(HOOK)], PATH=d))
        self.assertNothingWritten(pane)


class TestSettingsExample(unittest.TestCase):
    EVENTS = ("SessionStart SessionEnd UserPromptSubmit PreToolUse PostToolUse PostToolUseFailure "
              "PermissionRequest PermissionDenied Notification Stop StopFailure PreCompact PostCompact "
              "SubagentStart SubagentStop PreModelSwitch").split()

    def test_every_handled_event_is_wired_async(self):
        hooks = json.loads(SETTINGS.read_text())["hooks"]
        for name in self.EVENTS:
            with self.subTest(name):
                cmds = [h for group in hooks.get(name, []) for h in group["hooks"]]
                self.assertEqual([(h["command"], h.get("async")) for h in cmds],
                                 [("~/.claude/hooks/clawd-state.sh", True)])


@unittest.skipUnless(TMUX, "needs tmux")
class TestMeter(HookCase):
    def test_writes_once_per_value_and_ignores_bad_input(self):
        pane = self.s.new_pane()
        wrap = tempfile.mkdtemp(prefix="clawdwrap-")
        self.addCleanup(shutil.rmtree, wrap, True)
        log = os.path.join(wrap, "calls")
        with open(os.path.join(wrap, "tmux"), "w") as f:   # logs the sub-command, then runs the real tmux
            f.write(f'#!{BASH}\necho "$1" >>"{log}"\nexec "{TMUX}" "$@"\n')
        os.chmod(os.path.join(wrap, "tmux"), 0o755)
        path = wrap + os.pathsep + base_env()["PATH"]

        def meter(arg: str):
            return subprocess.run([BASH, str(METER), arg], capture_output=True, text=True,
                                  env=self.s.env(pane, PATH=path), timeout=10)

        def sets() -> int:
            return Path(log).read_text().split().count("set") if os.path.exists(log) else 0

        want = "#22%02x02" % (4 * round(57 * 63 / 100) + 2)
        self.assertQuiet(meter("57"))
        self.assertEqual(self.s.pane_opt(pane, "meter"), want)
        self.assertEqual(sets(), 1)
        self.assertQuiet(meter("57"))
        self.assertEqual(sets(), 1)   # same value: read, no write
        for bad in ("abc", ""):
            with self.subTest(repr(bad)):
                self.assertQuiet(meter(bad))
        self.assertEqual(sets(), 1)
        self.assertEqual(self.s.pane_opt(pane, "meter"), want)
        other = self.s.new_pane()
        self.assertEqual(self.s.pane_opt(other, "meter"), "")


class TestStep(HookCase):
    def test_oneshot_plays_in_order_then_hands_over(self):
        pane = self.s.new_pane()
        t0 = time.monotonic()
        self.assertQuiet(self.s.run(pane, ev("Stop"), CLAWD_TIME_SCALE=FAST))
        self.assertEqual(self.scene(pane), pools.pool_index("done"))
        member = fields("rand", self.s.opt(pane, "rand"))["member"]
        n = len(tables()["frames"][f"done.{member}"])
        after = pools.pool_index("after")
        samples = watch(self.s, pane, ("play", "scene"), 6.0,
                        until=lambda snap: fields("scene", snap["scene"])["scene"] == after)
        handed_over = time.monotonic() - t0
        seq = [(fields("play", snap["play"]), fields("scene", snap["scene"])["scene"]) for _, snap in samples]
        stepping = [(p["frame"], sc) for p, sc in seq if p["frame"] != 63]
        frames = [f for f, _ in stepping]
        self.assertEqual(frames, sorted(frames), frames)              # never goes back
        self.assertGreaterEqual(len(set(frames)), 3, frames)           # really stepping
        self.assertEqual(frames[-1], n - 1, frames)                    # the last frame is held
        self.assertTrue(all(sc == pools.pool_index("done") for _, sc in stepping))
        self.assertEqual(seq[-1][1], after, "never handed over to the after pool")
        self.assertEqual(seq[-1][0]["frame"], 63)
        self.assertLess(handed_over, 8 * float(FAST) + 1.5, "CLAWD_TIME_SCALE ignored")
        self.assertEqual(self.s.opt(pane, "play"), P.DEFAULTS["play"])

    def test_newer_event_stops_the_stepper(self):
        pane = self.s.new_pane()
        self.s.run(pane, ev("Stop"))
        deadline = time.monotonic() + 2           # setsid -f: the stepper shows up a moment later
        while not self.s.steppers("--step") and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(self.s.steppers("--step"), "no stepper started")
        self.s.run(pane, ev("UserPromptSubmit"))
        deadline = time.monotonic() + 3
        while self.s.steppers("--step") and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.s.steppers("--step"), [], "the stepper kept running")
        snap = self.s.sample(pane, ("play", "scene"))
        self.assertEqual(snap["play"], P.DEFAULTS["play"])
        self.assertEqual(fields("scene", snap["scene"])["scene"], pools.pool_index("think"))


class TestTimeScale(HookCase):
    def test_only_a_positive_number_scales(self):
        """--act-off waits 0.6 s; a bad CLAWD_TIME_SCALE must keep that, never make it instant."""
        values = ("", "0", "0.0", "-1", "abc", "1e-3", "0.1")
        procs = []
        for v in values:
            pane = self.s.new_pane()
            self.s.setp(pane, "hwtok", "5.5")
            procs.append((v, pane, time.monotonic(), subprocess.Popen(
                [str(HOOK), "--act-off", "5.5", "#1a0602"], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=self.s.env(pane, CLAWD_TIME_SCALE=v))))
        done: dict[str, float] = {}
        deadline = time.monotonic() + 5
        while len(done) < len(procs) and time.monotonic() < deadline:
            for v, _, t0, pr in procs:
                if v not in done and pr.poll() is not None:
                    done[v] = time.monotonic() - t0
            time.sleep(0.01)
        for v, pane, _, _ in procs:
            elapsed = done.get(v, 99.0)
            with self.subTest(scale=v):
                self.assertEqual(self.s.pane_opt(pane, "hw"), "#1a0602")
                if v == "0.1":
                    self.assertLess(elapsed, 0.45)
                else:
                    self.assertGreater(elapsed, 0.55)


if __name__ == "__main__":
    unittest.main()
