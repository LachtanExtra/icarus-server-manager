import json
import sys
import tempfile
import unittest
from unittest import mock
import zipfile
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]

import samples  # noqa: E402
from icarus_manager import a2s, backups, console, mods, notify, fileio, players, prospects, server, steam  # noqa: E402
from icarus_manager.serverini import BY_NAME, ServerIni, format_value  # noqa: E402
from icarus_manager.settings import Settings  # noqa: E402


class TempCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ism test ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.s = Settings(path=self.root / "settings.json", server_dir=str(self.root / "srv"), config_dir="")


class Files(TempCase):
    def test_encoding_follows_unreal(self):
        p = self.root / "a.txt"
        fileio.write_text(p, "plain\n")
        self.assertEqual(p.read_bytes(), b"plain\r\n")
        fileio.write_text(p, "NOVÁK\r\n")
        self.assertEqual(p.read_bytes()[:2], b"\xff\xfe")
        self.assertEqual(fileio.read_text(p), "NOVÁK\r\n")
        self.assertEqual(list(self.root.glob(".ism-*")), [])


class SettingsFile(TempCase):
    def test_round_trip_and_bad_types(self):
        self.s.server_name, self.s.port = "Tést", 7000
        self.s.save()
        self.assertEqual(Settings.load(self.s.path).server_name, "Tést")
        data = json.loads(self.s.path.read_text("utf-8"))
        data.update(port="oops", auto_backup=1, gone=True)
        self.s.path.write_text(json.dumps(data), "utf-8")
        again = Settings.load(self.s.path)
        self.assertEqual((again.port, again.auto_backup), (17777, True))

    def test_default_paths_match_the_request(self):
        s = Settings(path=self.s.path)
        self.assertEqual(str(s.ini_file), r"D:\Icarus\Icarus\Saved\Config\WindowsServer\ServerSettings.ini")
        self.assertEqual(str(s.prospects), r"D:\Icarus\Icarus\Saved\PlayerData\DedicatedServer\Prospects")
        s.user_dir, s.saved_dir_suffix = r"E:\Data", "two"
        self.assertEqual(str(s.saved), r"E:\Data\Saved_two")


class Ini(TempCase):
    TEXT = ("; mine\n[Other]\nMaxPlayers=99\n\n[/Script/Icarus.DedicatedServerSettings]\nSessionName=\nMaxPlayers=4\n"
            "Mystery=keep me\nAdminPassword=\n\n[Last]\na=b\n")

    def test_only_the_wanted_line_changes(self):
        ini = ServerIni(self.TEXT)
        ini.set("MaxPlayers", "8")
        self.assertEqual("\n".join(ini.lines), self.TEXT.replace("MaxPlayers=4", "MaxPlayers=8"))
        ini.set("GameSaveFrequency", "5.000000")
        text = "\n".join(ini.lines)
        self.assertLess(text.index("GameSaveFrequency"), text.index("[Last]"))
        self.assertEqual(ini.get("GameSaveFrequency"), "5.000000")

    def test_new_file_has_section(self):
        ini = ServerIni.load(self.root / "none.ini")
        ini.set("MaxPlayers", "8")
        ini.save(self.root / "new.ini")
        self.assertEqual((self.root / "new.ini").read_bytes(),
                         b"[/Script/Icarus.DedicatedServerSettings]\r\nMaxPlayers=8\r\n")

    def test_value_checks(self):
        self.assertEqual(format_value(BY_NAME["shutdownifemptyfor"], "-1"), "-1.000000")
        self.assertEqual(format_value(BY_NAME["resumeprospect"], False), "False")
        for key, bad in (("maxplayers", "0"), ("maxplayers", "x"), ("joinpassword", 'a"b'), ("adminpassword", "a//b"),
                         ("gamesavefrequency", "0"), ("shutdownifemptyfor", "nan")):
            with self.assertRaises(ValueError, msg=f"{key}={bad}"):
                format_value(BY_NAME[key], bad)

    def test_warnings(self):
        self.assertTrue(any("admin password is empty" in w for w in ServerIni(self.TEXT).warnings()))


class Prospects(TempCase):
    def setUp(self):
        super().setUp()
        self.dir = self.s.prospects
        self.path = samples.write_prospect(self.dir, "Homestead")

    def test_read(self):
        p = prospects.read_prospect(self.path)
        self.assertEqual((p.name, p.type_name, p.difficulty, p.elapsed, p.error),
                         ("Homestead", "OLYMPUS: Open World", "Medium", 5810, ""))
        self.assertEqual(p.members[1].character, "JANA NOVÁK")

    def test_edit_equals_an_independent_build(self):
        """The patched world must equal one built from scratch with the new values."""
        prospects.edit_prospect(self.path, difficulty="Extreme", hardcore=True, drop_point=3)
        doc = prospects.load_document(self.path)
        self.assertEqual(prospects.unpack_blob(doc), samples.blob("Homestead", "Extreme", True, 3))
        info = doc["ProspectInfo"]
        self.assertEqual((info["Difficulty"], info["NoRespawns"], info["SelectedDropPoint"]), ("Extreme", True, 3))
        self.assertEqual(self.path.read_bytes()[:2], b"\xff\xfe")

    def test_rename_ascii_to_unicode_and_back(self):
        new = prospects.rename_prospect(self.path, "Ledová pláň")
        self.assertFalse(self.path.exists())
        self.assertEqual(prospects.unpack_blob(prospects.load_document(new)), samples.blob("Ledová pláň"))
        back = prospects.rename_prospect(new, "Homestead")
        self.assertEqual(prospects.unpack_blob(prospects.load_document(back)), samples.blob("Homestead"))
        self.assertEqual(prospects.read_prospect(back).error, "")

    def test_rename_case_only(self):
        new = prospects.rename_prospect(self.path, "HOMESTEAD")
        self.assertEqual([p.name for p in self.dir.iterdir()], ["HOMESTEAD.json"])
        self.assertEqual(prospects.read_prospect(new).error, "")

    def test_privacy_is_outside_the_header(self):
        prospects.edit_prospect(self.path, privacy="Private")
        doc = prospects.load_document(self.path)
        self.assertEqual(prospects.blob_values(prospects.unpack_blob(doc))["LobbyPrivacy"], "Private")
        self.assertNotIn("LobbyPrivacy", doc["ProspectInfo"])

    def test_duplicate_keeps_original(self):
        before = self.path.read_bytes()
        copy = prospects.duplicate_prospect(self.path, "Copy")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(prospects.read_prospect(copy).error, "")
        with self.assertRaises(prospects.ProspectError):
            prospects.duplicate_prospect(self.path, "Copy")

    def test_damaged_files_are_refused_and_untouched(self):
        doc = samples.document("Bad")
        doc["ProspectBlob"]["Hash"] = "0" * 40
        bad = self.dir / "Bad.json"
        bad.write_text(json.dumps(doc), "utf-8")
        before = bad.read_bytes()
        with self.assertRaises(prospects.ProspectError):
            prospects.edit_prospect(bad, difficulty="Hard")
        self.assertEqual(bad.read_bytes(), before)
        (self.dir / "Junk.json").write_text("{nope", "utf-8")
        listed = {p.name: p for p in prospects.list_prospects(self.dir)}
        self.assertTrue(listed["Junk"].error)
        with self.assertRaises(prospects.ProspectError):
            prospects.import_prospect(self.dir / "Junk.json", self.dir)

    def test_mismatched_file_name_is_flagged(self):
        moved = self.path.with_name("Other.json")
        self.path.rename(moved)
        self.assertIn("Homestead", prospects.read_prospect(moved).error)
        target = prospects.import_prospect(moved, self.root / "dest")
        self.assertEqual(target.name, "Homestead.json")
        with self.assertRaises(FileExistsError):
            prospects.import_prospect(moved, self.root / "dest")

    def test_names(self):
        for bad in ("", "a/b", "con", "end.", "Homestead"):
            with self.assertRaises(prospects.ProspectError):
                prospects.check_name(bad, self.dir)
        with self.assertRaises(prospects.ProspectError):
            prospects.check_name("two words", new_world=True)


class Backups(TempCase):
    def test_restore_and_prune(self):
        self.assertIsNone(backups.create(self.s))
        path = samples.write_prospect(self.s.prospects, "World")
        original = path.read_bytes()
        archive = backups.create(self.s)
        path.write_bytes(b"ruined")
        backups.restore_prospect(self.s, archive, "World")
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual({a.reason for a in backups.list_archives(self.s)}, {"manual", "pre-restore"})
        self.s.auto_backup_keep = 2
        for _ in range(4):
            backups.create(self.s, "auto")
        kinds = [a.reason for a in backups.list_archives(self.s)]
        self.assertEqual((kinds.count("auto"), kinds.count("manual")), (2, 1))
        with zipfile.ZipFile(archive) as z:
            self.assertEqual(z.namelist(), ["prospects/World.json"])


class Players(TempCase):
    def test_roster(self):
        samples.write_prospect(self.s.prospects, "World")
        worlds = prospects.list_prospects(self.s.prospects)
        people = players.roster(worlds, [samples.ME], [f"{samples.FRIEND} - griefing"], ["ranger", "Newcomer"])
        by = {p.label: p for p in people}
        self.assertTrue(by["RANGER"].online and by["RANGER"].banned and by["pilot"].admin)
        self.assertEqual(by["Newcomer"].steam_id, "")
        self.assertFalse(by["pilot"].online)

    def test_lists(self):
        f = self.s.admin_file
        players.set_admin(f, samples.ME, True)
        players.set_admin(f, samples.FRIEND, True)
        players.set_admin(f, samples.ME, True)
        self.assertEqual(players.read_list(f), [samples.FRIEND, samples.ME])
        players.set_admin(f, samples.ME, False)
        self.assertEqual(players.read_list(f), [samples.FRIEND])
        with self.assertRaises(ValueError):
            players.set_admin(f, "123", True)

    def test_character_files(self):
        folder = self.root / samples.ME
        folder.mkdir()
        chars = [{"CharacterName": "JANA NOVÁK", "ChrSlot": 1, "XP": 5, "XP_Debt": 2, "IsDead": True, "Extra": [1]}]
        (folder / "Characters.json").write_bytes(
            json.dumps({"Characters.json": [json.dumps(c) for c in chars]}).encode("utf-16"))
        (folder / "Profile.json").write_text(json.dumps({"MetaResources": [{"MetaRow": "Refund", "Count": 40}], "X": 1}))
        c = players.CharacterFile(folder)
        c.characters[0].update(XP=99, IsDead=False)
        c.set_currency("Credits", 500)
        kept = c.save()
        again = players.CharacterFile(folder)
        self.assertEqual(again.characters[0], {**chars[0], "XP": 99, "IsDead": False})
        self.assertEqual((again.currencies()["Credits"], again.currencies()["Refund"], again.profile["X"]), (500, 40, 1))
        self.assertEqual(players.CharacterFile(kept).characters, chars)


class Commands(unittest.TestCase):
    def test_build(self):
        self.assertEqual(console.build("KickPlayer", {"player": samples.ME, "reason": "a \n b"}),
                         f"/KickPlayer {samples.ME} a b")
        self.assertEqual(console.build("AdminLogin", {}), "/AdminLogin")
        with self.assertRaises(ValueError):
            console.build("AdminSay", {"message": " "})
        self.assertNotIn("secret", console.mask("/AdminLogin secret"))


class Launch(TempCase):
    def test_arguments_use_unreal_quoting(self):
        self.s.server_name, self.s.multihome, self.s.user_dir = "My Icarus Server", "10.0.0.5", r"E:\My Data"
        args = server.launch_arguments(self.s)
        self.assertEqual(args, '-SteamServerName="My Icarus Server" -PORT=17777 -QueryPort=27015 -MULTIHOME=10.0.0.5 '
                               '-UserDir="E:\\My Data" -log')

    def test_bad_arguments(self):
        for change in ({"server_name": 'a"b'}, {"server_name": "x" * 65}, {"port": 0},
                       {"boot_mode": "load"}):
            s = Settings(path=self.s.path, server_dir=self.s.server_dir, config_dir="", **change)
            with self.assertRaises((server.ServerError, prospects.ProspectError), msg=str(change)):
                server.launch_arguments(s)

    def test_console_window_is_optional(self):
        self.assertIn("-log", server.launch_arguments(self.s).split())
        self.s.log_window = False
        self.assertNotIn("-log", server.launch_arguments(self.s).split())

    def test_old_create_mode_becomes_the_lobby(self):
        self.s.path.write_text('{"boot_mode": "create", "create_name": "New_World"}', "utf-8")
        self.s.boot_mode = Settings.load(self.s.path).boot_mode
        self.assertEqual(self.s.boot_mode, "lobby")
        server.apply_boot_mode(self.s)
        self.assertEqual(ServerIni.load(self.s.ini_file).get("ResumeProspect"), "False")

    def test_network_path_never_launches(self):
        self.s.server_dir = r"\\box\Icarus"
        with self.assertRaisesRegex(server.ServerError, "network path"):
            server.ServerManager(self.s, lambda *_: None)._launch()


class Schedule(unittest.TestCase):
    def test_slot(self):
        from datetime import datetime
        at = lambda *a: datetime(2026, 12, *a).timestamp()
        s = Settings(daily_restart=True, daily_restart_time="23:30", daily_restart_hours=4)
        self.assertEqual(server.restart_slot(s, at(30, 23, 29)), 0)
        self.assertEqual(server.restart_slot(s, at(30, 23, 30)), at(30, 23, 30))
        self.assertEqual(server.restart_slot(s, at(31, 3, 29)), at(30, 23, 30), "still trying after midnight")
        self.assertEqual(server.restart_slot(s, at(31, 3, 31)), 0)
        s.daily_restart = False
        self.assertEqual(server.restart_slot(s, at(30, 23, 30)), 0)

    def test_time(self):
        self.assertEqual([server.parse_time(x) for x in ("5:00", " 23:59 ")], [(5, 0), (23, 59)])
        for bad in ("", "24:00", "5", "05:60", "five"):
            self.assertIsNone(server.parse_time(bad), bad)

    def test_players_by_name_and_by_count(self):
        events = []
        m = server.ServerManager(Settings(), lambda *e: events.append(e))
        info = lambda *names, n=None: a2s.ServerInfo(players=len(names) if n is None else n, player_names=list(names))
        m._track_players(info("A"), False)  # already there when the app starts
        m._track_players(info("A", "B"), False)
        m._track_players(info("B"), False)
        m._track_players(info("A", "B"), False)  # a short answer, not a departure
        self.assertEqual(events, [("join", "B")])
        for _ in range(3):
            m._track_players(info("B"), False)
        self.assertEqual(events[1:], [("leave", "A")])
        m, events[:] = server.ServerManager(Settings(), lambda *e: events.append(e)), []
        for n in (2, 1, 1):
            m._track_players(info("", n=n), True)
        self.assertEqual(events, [("leave", "")])

    def test_memory_warning_comes_once(self):
        events = []
        m = server.ServerManager(Settings(memory_alert_gb=2), lambda *e: events.append(e[0]))
        for gb in (1, 3, 1.9, 3, 1, 3):
            m._announce(server.Snapshot(pid=1, memory=int(gb * 2**30)))
        self.assertEqual(events, ["warn", "warn"])

    def test_notification_text_fits(self):
        self.assertEqual(notify.fit("abc", 3), "abc")
        self.assertEqual(notify.fit("abcd", 3), "ab\u2026")
        self.assertEqual(notify.fit("a\U0001F680bc", 3), "a\u2026")


class Mods(TempCase):
    PAK = b"content" + mods.MAGIC + b"\0" * 200

    def zip(self, **files):
        import zipfile
        path = self.root / "download.zip"
        with zipfile.ZipFile(path, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
        return path

    def test_install_turn_off_replace_remove(self):
        path = self.zip(**{"Big Mod/Big_P.pak": self.PAK, "Big Mod/Big_P.txt": b"v1", "readme.txt": b"no",
                           "..\\..\\Evil_P.pak": self.PAK})
        self.assertEqual(mods.install(self.s, mods.read_sources(path)), ["Big_P", "Evil_P"])
        self.assertEqual(sorted(p.name for p in self.s.mods.iterdir()), ["Big_P.pak", "Big_P.txt", "Evil_P.pak"])
        big = mods.list_mods(self.s)[0]
        mods.set_enabled(big, False)
        big = mods.list_mods(self.s)[0]
        self.assertEqual((big.name, big.enabled, big.path.name), ("Big_P", False, "Big_P.pak.disabled"))
        loose = self.root / "big_p.pak"
        loose.write_bytes(self.PAK + b"2")
        sources = mods.read_sources(loose)
        self.assertEqual(mods.existing(self.s, sources), ["big_p"])
        mods.install(self.s, sources)
        found = mods.list_mods(self.s)
        self.assertEqual([(m.name.lower(), m.enabled) for m in found], [("big_p", True), ("evil_p", True)])
        mods.remove(found[0])
        self.assertEqual([p.name for p in self.s.mods.iterdir()], ["Evil_P.pak"])

    def test_bad_files_change_nothing(self):
        path = self.zip(**{"Good_P.pak": self.PAK, "Broken_P.pak": b"<html>not found</html>"})
        with self.assertRaisesRegex(mods.ModError, "Broken_P.pak is not a working"):
            mods.install(self.s, mods.read_sources(path))
        self.assertEqual(list(self.s.mods.iterdir()), [])
        for files, text in (({"a.txt": b""}, "no .pak"), ({"v1/A.pak": b"", "v2/a.pak": b""}, "several versions")):
            with self.assertRaisesRegex(mods.ModError, text):
                mods.read_sources(self.zip(**files))
        (self.root / "fake.zip").write_bytes(b"nope")
        for name, text in (("fake.zip", "damaged"), ("x.EXMODZ", "Icarus Mod Manager"), ("x.7z", "Unpack")):
            with self.assertRaisesRegex(mods.ModError, text):
                mods.read_sources(self.root / name)

    def test_loaded_mods_from_a_real_log_line(self):
        tail = server.LogTail(self.s)
        tail._read("LogPakFile: Display: Mounting pak file ../../../Icarus/Content/Paks/pakchunk0-WindowsServer.pak.")
        self.assertEqual((tail.paks_seen, tail.mods), (True, set()))
        tail._read("LogPakFile: Display: Mounting pak file ../../../Icarus/Content/Paks/mods/"
                   "Tamed Animal EXP Multiplier - 2x_P.pak.")
        self.assertEqual(tail.mods, {"tamed animal exp multiplier - 2x_p"})


class SteamNames(TempCase):
    def test_character_name_is_not_a_steam_name(self):
        samples.write_prospect(self.s.prospects, "Real", members=[("JANA NOVÁK", "JANA NOVÁK", samples.ME, 0)])
        worlds = prospects.list_prospects(self.s.prospects)
        p = players.roster(worlds, [], [], ["jana novák"])[0]
        self.assertEqual((p.account, p.characters, p.label, p.online), ("", ["JANA NOVÁK"], "JANA NOVÁK", True))
        people = players.roster(worlds, [], [], ["pilot"], {samples.ME: "Pilot"})
        self.assertEqual([(x.account, x.online) for x in people], [("Pilot", True)], "matched by Steam name too")

    def test_look_up(self):
        import io
        page = "<profile>\n<steamID64>1</steamID64>\n<steamID><![CDATA[Žába <3 & co]]></steamID></profile>"
        self.assertEqual(players.parse_profile(page), "Žába <3 & co")
        self.assertEqual(players.parse_profile("<response><error><![CDATA[not found]]></error></response>"), "")
        with mock.patch.dict(players._names, clear=True), \
                mock.patch.object(players.urllib.request, "urlopen") as web:
            web.side_effect = lambda url, timeout: io.BytesIO(page.encode())
            self.assertTrue(players.look_up_names([samples.ME, samples.ME, "not an id"]))
            self.assertEqual(players.known_names(), {samples.ME: "Žába <3 & co"})
            self.assertFalse(players.look_up_names([samples.ME]))
            self.assertEqual(web.call_count, 1)
            web.side_effect = OSError
            self.assertFalse(players.look_up_names([samples.ME, samples.FRIEND]), "offline changes nothing")


class Listing(unittest.TestCase):
    # The tail of a real 3.1.2 server's reply (Steam ID replaced), after the version text.
    TAIL = (b"\xb1\x71\x45" + b"\1" * 8 + b"BUILDID:0,OWNINGID:90300000000000001,SESSIONFLAGS:683,P_s:Lobby,"
            b"G_s:3.1.2.161811-x-x\0" + b"\x14\x8a\x11\0\0\0\0\0")

    def test_session(self):
        info = a2s.ServerInfo(name="90300000000000001", keywords=a2s._keywords(self.TAIL, 0))
        self.assertEqual((info.session, info.unnamed), ("Lobby", True))
        self.assertEqual(a2s.ServerInfo(keywords="G_s:1,P_s:_My World").session, "_My World")
        self.assertEqual((a2s._keywords(b"", 0), a2s.ServerInfo(name="Frontier").unnamed), ("", False))

    def test_words(self):
        row = {"appid": 1149460, "gameport": 17777, "name": "90300000000000001", "players": 0, "max": 8,
               "gamedata": "P_s:Lobby,G_s:3.1.2.161811-x-x"}
        reply = {"response": {"success": True, "servers": [{"appid": 1, "gameport": 17777}, row]}}
        text = steam.describe_listing(reply, 17777)
        self.assertIn("version 3.1.2.161811", text)
        self.assertIn("has no name", text)
        self.assertNotIn("has no name", steam.describe_listing(
            {"response": {"servers": [{**row, "name": "Frontier"}]}}, 17777))
        self.assertIn("1 other", steam.describe_listing(reply, 18000))
        self.assertIn("does not list", steam.describe_listing({"response": {}}, 17777))


class Steam(TempCase):
    def test_command(self):
        self.s.server_dir, self.s.steamcmd_path = "D:\\Icarus\\", "steamcmd.exe"
        self.assertEqual(steam.update_command(self.s), ["steamcmd.exe", "+force_install_dir", r"D:\Icarus", "+login",
                         "anonymous", "+app_update", "2089300", "validate", "+quit"])

    def test_builds(self):
        text = '''noise
"2089300"
{
  "common" { "name" "Icarus Dedicated Server" "buildid" "1" }
  "depots"
  {
    "2089301" { "manifests" { "public" { "gid" "77" } } }
    "branches"
    {
      "beta" { "buildid" "555" }
      "public" { "buildid" "19283746" "timeupdated" "1" }
    }
  }
}'''
        self.assertEqual(steam.parse_latest(text, 2089300), "19283746")
        self.assertEqual(steam.parse_latest(text, 2089300, "beta"), "555")
        self.assertEqual(steam.parse_latest(text, 2089300, "none"), "")
        m = self.s.root / "steamapps" / "appmanifest_2089300.acf"
        m.parent.mkdir(parents=True)
        m.write_text('"AppState" { "appid" "2089300" "buildid"\t\t"42" }')
        self.assertEqual(steam.installed_build(self.s), "42")

    def test_latest_build_web_then_steamcmd(self):
        reply = {"data": {"2089300": {"depots": {"branches": {"public": {"buildid": "27490109"}, "locked": {}}}}}}
        self.assertEqual(steam.parse_web(reply, 2089300), "27490109")
        self.assertEqual((steam.parse_web(reply, 2089300, "locked"), steam.parse_web({}, 2089300)), ("", ""))
        with mock.patch.object(steam.urllib.request, "urlopen", side_effect=OSError):
            self.s.steamcmd_path = str(self.root / "missing.exe")
            with self.assertRaisesRegex(steam.SteamError, "not installed"):
                steam.latest_build(self.s)
            # Nothing the first time, as SteamCMD does with an empty cache.
            (self.root / "info.txt").write_text('"2089300"\n{ "depots" { "branches" { "public" { "buildid" "88" } } } }')
            self.fake_steamcmd('cd /d "%~dp0"\r\nif exist asked (type info.txt) else (echo x>asked)\r\n')
            self.assertEqual(steam.latest_build(self.s), "88")

    def test_web_that_is_days_behind(self):
        import io
        m = self.s.root / "steamapps" / "appmanifest_2089300.acf"
        m.parent.mkdir(parents=True)

        def latest(here, web, steamcmd, beta=""):
            m.write_text(f'"AppState" {{ "buildid" "{here}" "UserConfig" {{ "BetaKey" "{beta}" }} }}')
            reply = {"data": {"2089300": {"depots": {"branches": {"public": {"buildid": web}}}}}}
            with mock.patch.object(steam.urllib.request, "urlopen", return_value=io.BytesIO(json.dumps(reply).encode())), \
                    mock.patch.object(steam, "ask_steamcmd", return_value=steamcmd) as ask:
                return steam.latest_build(self.s), ask.called
        self.s.steamcmd_path = str(self.root / "missing.exe")
        self.assertEqual(latest("27496413", "27490109", ""), ("27496413", False), "older is not an update")
        self.fake_steamcmd("")
        self.assertEqual(latest("27496413", "27490109", "27496413"), ("27496413", True))
        self.assertEqual(latest("27490109", "27490109", "27496413"), ("27496413", True), "an update the web missed")
        self.assertEqual(latest("27490109", "27496413", ""), ("27496413", False), "no need to ask twice")
        self.assertEqual(latest("27496413", "27490109", ""), ("27496413", True), "SteamCMD without an answer")
        self.assertEqual(latest("27496413", "27490109", "27490109", "experimental"), ("27490109", True),
                         "another branch is no measure for this one")

    def fake_steamcmd(self, body):
        # .bat files run through CreateProcess, which is enough to stand in here.
        path = self.root / "steamcmd.bat"
        path.write_text("@echo off\r\n" + body)
        self.s.steamcmd_path = str(path)

    def test_verdict_comes_from_output(self):
        self.fake_steamcmd("echo Update state (0x61) downloading, progress: 50.00\r\n"
                           "echo Success! App '2089300' fully installed.\r\nexit /b 7\r\n")
        lines = []
        self.assertEqual(steam.update(self.s, lines.append), "unknown")
        self.assertIn("progress: 50.00", lines[0])
        self.fake_steamcmd("echo ERROR^! Failed to install app '2089300' (No subscription)\r\nexit /b 0\r\n")
        with self.assertRaisesRegex(steam.SteamError, "No subscription"):
            steam.update(self.s, lines.append)


if __name__ == "__main__":
    unittest.main()
