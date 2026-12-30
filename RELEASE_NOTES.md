A Windows app that runs an Icarus dedicated server: launch, safe shutdown, updates, prospects, prospectors, admin
commands, settings and backups.

**New in 1.2.1**

- Fixed: the Prospectors page showed the character name as the Steam name. It now asks Steam for the real one.

**New in 1.2.0**

- Daily restart, once nobody is online and the world is saved. It can install server updates on the way.
- Mods page: add, turn off and remove `.pak` mods, and see which ones the server loaded.
- Windows notifications for the server, players and problems, including high memory use.

**Install:** download `IcarusServerManager.exe` below, put it in its own folder on the server machine and start it. It does
not need Python. To update, replace the exe; settings stay in the file next to it.

**Good to know**

- The exe is not signed, so Windows may warn about an unknown publisher. It is built from this repository by GitHub.
- World editing and SteamCMD updates have been tested with sample files and a stand-in server, not widely on real ones.
  Make a backup before your first world edit.
- Icarus servers cannot create a prospect by themselves. Open the lobby, join in game, and create it there.

This is an unofficial tool. It is not made or endorsed by RocketWerkz.
