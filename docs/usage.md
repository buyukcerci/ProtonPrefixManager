[Proton Prefix Manager](../README.md) · [Install](install.md) · **Using it** · [Before you delete](safety.md) · [Similar tools](similar-tools.md) · [Development](development.md)

# Using it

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

Read [Before you delete anything](safety.md) first if you haven't.

## The tabs

- **Overview**: totals per type, a treemap of where the space went, and the
  biggest items. Clicking the orphaned card takes you to those prefixes.
- **Prefixes**: every prefix with the game's name, size and last-modified
  date, marked as a Steam game, a non-Steam shortcut, or orphaned.
- **Tools**: Proton builds from Steam, custom tools such as GE-Proton in
  `compatibilitytools.d`, and whether any game is set to use them.
- **Shaders**: shader caches in `steamapps/shadercache`, including ones left
  behind by games you no longer have.

The Tools and Shaders tabs work the same way as the Prefixes tab.

## Where settings are kept

Settings and the size cache are stored in
`~/.config/proton-prefix-manager/config.json` (or under `$XDG_CONFIG_HOME`).
