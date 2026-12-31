# Proton Prefix Manager

[Install](https://github.com/buyukcerci/ProtonPrefixManager/blob/development/docs/install.md) · [Using it](https://github.com/buyukcerci/ProtonPrefixManager/blob/development/docs/usage.md) · [Before you delete](https://github.com/buyukcerci/ProtonPrefixManager/blob/development/docs/safety.md) · [Similar tools](https://github.com/buyukcerci/ProtonPrefixManager/blob/development/docs/similar-tools.md) · [Development](https://github.com/buyukcerci/ProtonPrefixManager/blob/development/docs/development.md)

A small Linux desktop app that shows how much disk space Steam's Proton
prefixes, Proton versions and shader caches are using, and lets you move the
ones you don't need to the trash.

Every Windows game you run through Proton gets its own Wine prefix in
`steamapps/compatdata/<AppID>`. Uninstalling the game doesn't always remove
it, Steam doesn't show how big these folders are, and the folder names are
just numbers. Shader caches and old Proton builds pile up the same way.
This app puts names and sizes on all of it.

> **A prefix can hold save files.** Some games keep saves and settings in
> their prefix without syncing them through Steam Cloud. Back them up before
> you delete the prefix of a game you still play. See
> [Before you delete anything](https://github.com/buyukcerci/ProtonPrefixManager/blob/development/docs/safety.md).

## What it does

- Finds native, Flatpak and Snap installs of Steam and all their libraries.
  You can add folders by hand if yours is somewhere else.
- Lists each prefix with the game's name, size and last-modified date, and
  marks it as a Steam game, a non-Steam shortcut, or orphaned.
- Shows Proton builds, custom tools such as GE-Proton, and shader caches on
  their own tabs, with an overview of where the space went.
- Moves your selection to the trash. Permanent deletion is available, but
  you have to pick it in the confirmation dialog every time.

## Install

You need Linux and Python 3.11 or newer.

```sh
pipx install git+https://github.com/buyukcerci/ProtonPrefixManager
proton-prefix-manager
```

How to get pipx, the Steam Deck and installing from source are covered in
the [install guide](https://github.com/buyukcerci/ProtonPrefixManager/blob/development/docs/install.md).

## Documentation

- [Install](https://github.com/buyukcerci/ProtonPrefixManager/blob/development/docs/install.md): pipx, Steam Deck, running from source
- [Using it](https://github.com/buyukcerci/ProtonPrefixManager/blob/development/docs/usage.md): the tabs, filters, deleting, where settings live
- [Before you delete anything](https://github.com/buyukcerci/ProtonPrefixManager/blob/development/docs/safety.md): save files, what
  "orphaned" means, what the app checks before deleting
- [Similar tools](https://github.com/buyukcerci/ProtonPrefixManager/blob/development/docs/similar-tools.md): protontricks, ProtonUp-Qt, `du`
- [Development](https://github.com/buyukcerci/ProtonPrefixManager/blob/development/docs/development.md): tests, linting, reporting bugs

## License

MIT. See [LICENSE](https://github.com/buyukcerci/ProtonPrefixManager/blob/development/LICENSE).

This project isn't affiliated with Valve. Steam and Proton are trademarks
of Valve Corporation.
