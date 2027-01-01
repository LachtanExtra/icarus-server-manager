# Icarus Server Manager

A Windows app that runs an Icarus dedicated server: launch, safe shutdown, updates, worlds, players, admin commands,
settings and backups. It uses only Python's standard library.

This is an unofficial tool. It is not made or endorsed by RocketWerkz.

## Install

Download `IcarusServerManager.exe` from [Releases](https://github.com/LachtanExtra/icarus-server-manager/releases/latest)
and start it on the server machine.

## Build it yourself

On any Windows PC with Python 3.10 or newer, double-click `build_exe.bat`, or run:

    python build_exe.py

This makes `dist\IcarusServerManager.exe`. Copy that one file to the server machine and start it there. The server
machine does not need Python. Add `--admin` if your server folder needs administrator rights.

To run without building: `python -m icarus_manager`

## First start on the server machine

1. The server folder is set to `D:\Icarus`, and the config folder follows it. Change them under **Settings**.
2. Under **Settings**, set the path to `steamcmd.exe`. If you do not have it, use **Install SteamCMD** under **Update**.
3. Under **Configuration**, set an admin password.
4. Under **Overview**, give the server a name, choose what to open, and select **Launch server**.

The app keeps its settings in `icarus_manager_settings.json` next to the exe.

## What it asks the internet

- **Latest build:** api.steamcmd.net, a public mirror of Steam's app data, every hour and when the Update page opens. Only
  the app id is sent. The mirror can be days behind, so SteamCMD confirms its answer unless it already shows a newer build.
- **Check listing:** ipify.org for your public address, then Steam for the servers listed there. Only after you confirm.
- **Steam names:** the public Steam profile of each SteamID on the Prospectors page, because Icarus records only
  character names. Turn off **Look up Steam names** under **Settings** to stop this.
- **Updates:** SteamCMD, from Valve.

## Starting a new prospect

Icarus servers cannot create a prospect by themselves: `CreateProspect` leaves the server in its lobby. Choose **Open the
lobby**, launch, then in the game go to Join Session, switch the list to dedicated servers, join, and create it there.

If you cannot find the server, use **Check listing** on the Overview page. It shows the name Steam lists it under.

## Closing without losing progress

Icarus saves a world every 10 minutes and when the prospect closes. Stopping the program does not save. So:

- **Safe shutdown** waits until the prospect has closed, then stops the server. To close it straight away, an admin types
  `/ReturnToLobby` in the game chat. Otherwise it closes by itself a while after the last player leaves.
- **Stop now** ends the server at once. Anything since the last save is lost.

## New server versions

The app looks for a new server version every hour and shows it on **Overview**, with a button that installs it. If the
server is running, the button waits for a safe shutdown, updates and starts it again. Turn on **Check for updates
before launch** to have every launch and safe restart install a new version first. Both can be changed under **Settings**.

## Daily restart

Turn on **Restart every day** under **Settings**. At the set time the app waits until nobody is online and the world has
been saved, then restarts the server and opens the last world again. By default it also installs a new server version if
there is one. If players stay online for longer than the time you allow, that day is skipped. The app must be open.

## Mods

The **Mods** page installs `.pak` files, or a `.zip` that holds them, into `Icarus\Content\Paks\mods`. The server loads
mods only when it starts, and the page shows which ones it really loaded. Players usually need the same mods in their own
game. Files for Icarus Mod Manager (`.EXMOD`, `.EXMODZ`) must be turned into a `.pak` with that tool first.

## Notifications

Windows notifications tell you when the server is ready, when players join or leave, and when something goes wrong. Pick
which ones under **Settings**. The app shows a tray icon while they are on; click it to bring the window back.

## RCON

Icarus has no RCON network port. What its docs call RCON commands are typed into the in-game chat. The **RCON** page
builds them for you, then:

- **Copy command** puts it on the clipboard to paste into chat.
- **Send to game** types it into Icarus, if the game is running on the same PC as this app.

You can run a second copy of the app on your gaming PC for this. Set **Query address** under **Settings** to the
server's IP and it also shows who is online.

Players you mark with **Make admin** are logged in as admin when they join, with no password.

## Worlds and players

- Changes to a world need the server to be stopped, and a backup is made first. Renaming or editing also updates the
  copy of those values inside the world data and its checksum. Changing the file by hand does not, and can ruin it.
- Characters are stored on each player's own PC, not on the server. **Prospectors > Character files** edits a player's
  folder on the PC where they play.

## Making a release

Change `__version__` in `icarus_manager/__init__.py`, update `RELEASE_NOTES.md`, commit, then push a tag with the same
version, such as `v1.2.0`. GitHub tests the app, builds the exe and publishes it.

## Tests

    python -m unittest discover tests

`test_live.py` compiles a small stand-in server and runs the real launch, shutdown and crash-restart code against it.

## License

[MIT](LICENSE)
