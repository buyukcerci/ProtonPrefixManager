# Proton Prefix Manager

A small Linux desktop app that shows how much disk space Steam's Proton
prefixes, Proton versions and shader caches are using, and lets you move the
ones you don't need to the trash.

## Why

Every Windows game you run through Proton gets its own Wine prefix in
`steamapps/compatdata/<AppID>`. Uninstalling the game doesn't always remove
it, Steam doesn't show how big these folders are, and the folder names are
just numbers. Shader caches and old Proton builds pile up the same way. I
wanted one window that puts names and sizes on all of it, so I could see
what was safe to clear without looking up AppIDs by hand.

## What it does

- Finds native, Flatpak and Snap installs of Steam and every library folder
  they use. You can add folders by hand if yours is somewhere else.
- Lists each prefix with the game's name, size and last-modified date, and
  marks it as a Steam game, a non-Steam shortcut, or orphaned.
- **Overview** tab: totals per type, a treemap of where the space went, and
  the biggest items. Clicking the orphaned card takes you to those prefixes.
- **Tools** tab: Proton builds from Steam, custom tools such as GE-Proton in
  `compatibilitytools.d`, and whether any game is set to use them.
- **Shaders** tab: shader caches in `steamapps/shadercache`, including ones
  left behind by games you no longer have.
- Moves your selection to the trash. Permanent deletion is available, but
  you have to pick it in the confirmation dialog every time.

## Before you delete anything

**A prefix can hold save files.** It's the game's fake `C:` drive, and some
games keep saves and settings there without syncing them through Steam
Cloud. If you delete the prefix of a game you still play, those files are
gone too. Back them up first ([Ludusavi](https://github.com/mtkennerly/ludusavi)
is good at this), or use the trash and keep it until you've checked.

**Orphaned** means that the Steam library holding the prefix has no
installed game with that AppID, and no non-Steam shortcut uses it either.
Steam normally keeps a game's prefix in the same library as the game, so
this is usually right. If you see a game you know is installed marked as
orphaned, don't delete it, and please open an issue.

**Shader caches are safe to delete.** The game rebuilds its cache on the
next launch. The cost is a slower first start and maybe some stutter.

**Proton builds that ship with Steam can't be deleted from here.** Only
custom tools in `compatibilitytools.d` can. A tool marked unused might still
be Steam's default for games without an override, so check
Steam > Settings > Compatibility before you remove the one it points to.

What the app checks before it removes a prefix: the folder has to sit
directly under a known library's `compatdata`, its name has to be the
prefix's AppID, and it can't be a symlink. These checks run again right
before the delete. Tools and shader caches get the same treatment inside
their own folders. Steam's own runtime prefixes (Proton, Steam Linux
Runtime) are listed, but the "select all" checkbox skips them.

## Install

You need Linux and Python 3.11 or newer.

The easiest way is [pipx](https://pipx.pypa.io/), which keeps the app and
its Qt libraries out of your system Python:

```sh
pipx install git+https://github.com/buyukcerci/ProtonPrefixManager
proton-prefix-manager
```

To get pipx itself: `sudo pacman -S python-pipx` on Arch,
`sudo apt install pipx` on Debian and Ubuntu, `sudo dnf install pipx` on
Fedora. Then run `pipx ensurepath` once and open a new terminal.

To get a menu entry, copy `data/proton-prefix-manager.desktop` from this
repository to `~/.local/share/applications/`.

A plain `pip install` into your system Python isn't recommended. Most
distributions block it now, and PySide6 is a large download you don't want
mixed with system packages.

### Steam Deck

I haven't tested it on a Deck yet. In Desktop Mode the "From source" steps
below should work, since SteamOS ships a recent Python. If you try it, I'd
like to hear how it went.

### From source

```sh
git clone https://github.com/buyukcerci/ProtonPrefixManager
cd ProtonPrefixManager
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/proton-prefix-manager
```

## Using it

1. Start the app. It looks for Steam in `~/.local/share/Steam`,
   `~/.steam/steam`, the Flatpak folder under `~/.var/app` and the Snap
   folder under `~/snap`. If it can't find yours, click **Locate Steam
   Folder** or add it in **Settings > Steam Locations**.
2. Sizes fill in while the scan runs. They're cached between runs, and a
   prefix is measured again once its game has been played since.
3. Open **Filters** and leave only **Orphaned** ticked to see the leftovers.
   Click the folder icon on a row to open it in your file manager.
4. Tick what you want gone and press **Delete Prefixes**. The app shows the
   names and the total size, then asks whether to use the trash or delete
   permanently.

The Tools and Shaders tabs work the same way.

Settings and the size cache are stored in
`~/.config/proton-prefix-manager/config.json` (or under `$XDG_CONFIG_HOME`).

## Similar tools

- [protontricks](https://github.com/Matoking/protontricks) runs winetricks
  inside a prefix. Use it to fix a prefix, not to find out which ones you
  can delete.
- [ProtonUp-Qt](https://github.com/DavidoTek/ProtonUp-Qt) installs and
  removes GE-Proton and other builds. It overlaps with the Tools tab only,
  and does more there.
- `du -sh ~/.local/share/Steam/steamapps/compatdata/* | sort -h` gives you
  the sizes too. You'd still have to look up each AppID yourself.

## Development

Requires Python 3.11+.

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

.venv/bin/python main.py                      # run the app
.venv/bin/pytest                              # run the test suite

.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy core/ ui/ main.py
```

The `core/` package must never import PySide6. `tests/test_core_no_qt.py`
enforces that.

Bug reports and pull requests are welcome. If a prefix is classified wrong,
please include the AppID and where the game is installed.

## License

MIT. See [LICENSE](LICENSE).

This project isn't affiliated with Valve. Steam and Proton are trademarks
of Valve Corporation.
