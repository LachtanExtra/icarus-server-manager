"""Runs the real launch, watch and close code against a stand-in server exe."""

import shutil
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]

import samples  # noqa: E402
from icarus_manager import a2s, server, steam, winproc  # noqa: E402
from icarus_manager.serverini import ServerIni  # noqa: E402
from icarus_manager.settings import Settings  # noqa: E402


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@unittest.skipUnless(samples.CSC.exists(), "needs the .NET Framework C# compiler")
class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp(prefix="ism-build-"))
        cls.exe = samples.build_fake_server(cls.build)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="ism live ")).resolve()
        shutil.copytree(self.build, self.root, dirs_exist_ok=True)
        self.s = Settings(path=self.root / "s.json", server_dir=str(self.root), config_dir="",
                          server_exe=r"Icarus\Binaries\Win64\IcarusServer-Win64-Shipping.exe",
                          query_port=free_port(), poll_seconds=1, close_grace_seconds=1, server_name="Two Words")
        self.world = samples.write_prospect(self.s.prospects, "World")
        ini = ServerIni()
        ini.set("LastProspectName", "World")
        ini.set("ResumeProspect", "True")
        ini.save(self.s.ini_file)
        self.events = []
        self.m = server.ServerManager(self.s, lambda kind, text: self.events.append((kind, text)))
        self.m.start_watching()

    def tearDown(self):
        self.m.shutdown_watching()
        for p in winproc.find({"IcarusServer-Win64-Shipping.exe"}, self.root):
            winproc.stop(p.pid, True)
        for _ in range(20):
            shutil.rmtree(self.root, ignore_errors=True)
            if not self.root.exists():
                break
            time.sleep(0.2)

    def wait(self, check, seconds=15):
        end = time.time() + seconds
        while time.time() < end:
            if check():
                return
            time.sleep(0.1)
        self.fail(f"Timed out in state {self.m.snapshot.state}; events {self.events}")

    def state(self, wanted):
        self.wait(lambda: self.m.snapshot.state == wanted)

    def tell(self, word):
        (self.root / "control.txt").write_text(word)

    def test_launch_watch_and_safe_close(self):
        self.m.launch()
        self.state(server.PROSPECT)
        self.assertIn('-SteamServerName="Two Words"', (self.root / "commandline.txt").read_text())
        self.wait(lambda: self.m.snapshot.names == ["RANGER"])
        self.assertEqual((self.m.snapshot.info.name, self.m.snapshot.info.session), ("Two Words", "_World"))
        self.assertEqual((self.m.snapshot.map, self.m.snapshot.prospect), ("Terrain_016", "World"))
        self.assertGreater(self.m.snapshot.memory, 0)
        self.assertIn(("join", "RANGER"), self.events)
        self.assertTrue(list(self.s.backups.glob("*_launch.zip")))
        with self.assertRaises(server.ServerError):
            self.m.launch()
        with self.assertRaisesRegex(server.ServerError, "Close the server first"):
            self.m.require_stopped("Editing")
        with self.assertRaises(server.ServerError):
            self.m.update()

        saved_before = self.world.stat().st_mtime
        self.assertEqual(self.m.request_close(), "waiting")
        self.state(server.CLOSING)
        time.sleep(3)
        self.assertTrue(self.m.is_running(), "must not stop while the prospect is open")
        self.tell("lobby")
        self.wait(lambda: not self.m.is_running(), 20)
        self.state(server.OFFLINE)
        self.assertGreater(self.world.stat().st_mtime, saved_before)
        self.assertFalse([e for e in self.events if e[0] == "error"], self.events)

    def test_cancel_and_restart(self):
        self.m.launch()
        self.state(server.PROSPECT)
        first = self.m.snapshot.pid
        self.m.request_close()
        self.state(server.CLOSING)
        self.m.cancel_close()
        self.state(server.PROSPECT)
        self.m.request_close(then_launch=True)
        self.tell("lobby")
        self.wait(lambda: self.m.snapshot.state == server.PROSPECT and self.m.snapshot.pid != first, 25)

    def test_crash_restart_resumes_the_open_world(self):
        self.s.auto_restart, self.s.auto_restart_limit = True, 1
        self.s.boot_mode, self.s.boot_prospect = "load", "World"
        self.m.launch()
        self.state(server.PROSPECT)
        self.assertIn("-LoadProspect=World", (self.root / "commandline.txt").read_text())
        first = self.m.snapshot.pid
        self.tell("crash")
        self.wait(lambda: self.m.snapshot.state == server.PROSPECT and self.m.snapshot.pid != first)
        self.assertNotIn("-LoadProspect=", (self.root / "commandline.txt").read_text())
        self.tell("crash")
        self.wait(lambda: any("Not restarting" in t for _, t in self.events))
        self.assertFalse(self.m.is_running())

    def test_stop_now_and_other_servers_are_left_alone(self):
        self.m.launch()
        self.state(server.PROSPECT)
        elsewhere = Settings(path=self.root / "x.json", server_dir=str(self.root / "nothing"), config_dir="")
        self.assertFalse(server.ServerManager(elsewhere, lambda *_: None).is_running())
        self.m.stop_now()
        self.assertFalse(self.m.is_running())
        self.state(server.OFFLINE)
        self.assertFalse([e for e in self.events if e[0] == "error"], self.events)

    def test_lobby_start_and_missing_name(self):
        self.s.boot_mode, self.s.server_name = "lobby", ""
        with self.assertRaisesRegex(server.ServerError, "Give the server a name"):
            self.m.launch()
        self.assertFalse(self.m.is_running())
        self.s.extra_args, self.s.server_name = "", "Named"
        self.m.launch()
        self.state(server.LOBBY)
        self.assertEqual(ServerIni.load(self.s.ini_file).get("ResumeProspect"), "False")
        self.wait(lambda: self.m.snapshot.info and self.m.snapshot.info.session == "Lobby")
        self.assertFalse(self.m.snapshot.info.unnamed)
        # A second copy of the app on another PC sees the same through queries only.
        away = Settings(path=self.root / "x.json", server_dir=r"\\box\Icarus", query_port=self.s.query_port)
        other = server.ServerManager(away, lambda *_: None)
        self.assertEqual(other.poll().state, server.LOBBY)
        self.tell("open")
        self.wait(lambda: other.poll().state == server.PROSPECT)
        self.assertEqual(other.snapshot.prospect, "World")
        with self.assertRaisesRegex(server.ServerError, "Close the server first"):
            other.require_stopped("Editing")  # no process to see from there, but it is up

    def daily(self):
        """Pretend the restart time has just passed, without waiting for the clock."""
        self.m.EMPTY_SECONDS = 1
        slot = time.time()
        self.m._plan_since = 0
        self.m._plan = (True, self.s.daily_restart_time)
        self.s.daily_restart = True
        patch = mock.patch.object(server, "restart_slot", lambda s, now: slot)
        patch.start()
        self.addCleanup(patch.stop)

    def test_daily_restart_waits_for_players_and_the_save(self):
        self.s.daily_restart_update = False
        self.m.launch()
        self.state(server.PROSPECT)
        self.wait(lambda: self.m.snapshot.names == ["RANGER"])
        first = self.m.snapshot.pid
        self.daily()
        self.wait(lambda: self.m.restart_waiting)
        time.sleep(2.5)
        self.assertEqual(self.m.snapshot.pid, first, "somebody is online")
        self.tell("leave")
        self.wait(lambda: ("leave", "RANGER") in self.events)
        time.sleep(2.5)
        self.assertEqual(self.m.snapshot.pid, first, "the world is not saved yet")
        self.tell("lobby")
        self.wait(lambda: self.m.snapshot.state == server.PROSPECT and self.m.snapshot.pid not in (0, first), 25)
        second = self.m.snapshot.pid
        self.assertEqual(sum(k == "ready" for k, _ in self.events), 2 if self.m._ready_pid == second else 1)
        time.sleep(3)
        self.assertEqual(self.m.snapshot.pid, second, "once a day is enough")
        self.assertFalse(self.m.restart_waiting)
        self.assertFalse([e for e in self.events if e[0] == "error"], self.events)

    def builds(self, here, latest, **update):
        for name, kw in (("installed_build", {"return_value": here}), ("latest_build", latest), ("update", update)):
            patch = mock.patch.object(steam, name, **kw)
            self.updater = patch.start()
            self.addCleanup(patch.stop)

    def test_update_at_launch_only_when_newer(self):
        self.s.boot_mode, self.s.update_before_launch = "lobby", True
        self.builds("1", {"side_effect": ["1", steam.SteamError("offline"), "2", "2"]}, side_effect=["2", steam.SteamError("full")])
        for updates in (0, 0, 1):  # nothing new, no answer, a new version
            self.m.launch()
            self.state(server.LOBBY)
            self.assertEqual(self.updater.call_count, updates)
            self.m.stop_now()
        self.assertIn(("updated", "2"), self.events)
        with self.assertRaisesRegex(steam.SteamError, "full"):
            self.m.launch()
        self.assertFalse(self.m.is_running() or self.m.busy)

    def test_update_and_restart(self):
        self.s.boot_mode = "lobby"
        self.builds("1", {"return_value": "2"}, side_effect=["2", steam.SteamError("full")])
        self.m.launch()
        self.state(server.LOBBY)
        for n, kind in ((1, "updated"), (2, "error")):
            before = self.m.snapshot.pid
            self.m.request_close(True, update=True)
            self.wait(lambda: self.m.snapshot.pid not in (0, before) and not self.m.busy, 25)
            self.assertEqual(self.updater.call_count, n)
            self.assertIn(kind, [k for k, _ in self.events], "a failed update must not leave the server down")

    def test_daily_restart_survives_a_failed_update(self):
        self.s.boot_mode = "lobby"
        self.m.launch()
        self.state(server.LOBBY)
        first = self.m.snapshot.pid
        with mock.patch.object(steam, "installed_build", return_value="1"), \
                mock.patch.object(steam, "latest_build", return_value="2"), \
                mock.patch.object(steam, "update", side_effect=steam.SteamError("disk full")) as update:
            self.daily()
            self.wait(lambda: self.m.snapshot.pid not in (0, first) and not self.m.busy, 25)
        update.assert_called_once()
        self.assertTrue([t for k, t in self.events if k == "error" and "disk full" in t])

    def test_old_joins_are_not_announced_again(self):
        self.m.launch()
        self.wait(lambda: ("join", "RANGER") in self.events and self.m.snapshot.pid)
        late = []
        other = server.ServerManager(self.s, lambda *e: late.append(e))
        with mock.patch.object(server.time, "time", lambda now=time.time: now() + 300):
            other.poll()
            other.poll()
        self.assertEqual(late, [])
        self.assertEqual((other.tail.paks_seen, other.snapshot.names), (True, ["RANGER"]))

    def test_query_without_server(self):
        self.assertIsNone(a2s.query("127.0.0.1", free_port(), 0.3))


if __name__ == "__main__":
    unittest.main()
