[Proton Prefix Manager](../README.md) · [Install](install.md) · [Using it](usage.md) · **Before you delete** · [Similar tools](similar-tools.md) · [Development](development.md)

# Before you delete anything

## A prefix can hold save files

A prefix is the game's fake `C:` drive, and some games keep saves and
settings there without syncing them through Steam Cloud. If you delete the
prefix of a game you still play, those files are gone too. Back them up
first ([Ludusavi](https://github.com/mtkennerly/ludusavi) is good at this),
or use the trash and keep it until you've checked.

## What "orphaned" means

**Orphaned** means that the Steam library holding the prefix has no
installed game with that AppID, and no non-Steam shortcut uses it either.
Steam normally keeps a game's prefix in the same library as the game, so
this is usually right. If you see a game you know is installed marked as
orphaned, don't delete it, and please open an issue.

## Shader caches are safe to delete

The game rebuilds its cache on the next launch. The cost is a slower first
start and maybe some stutter.

## Proton builds that ship with Steam can't be deleted from here

Only custom tools in `compatibilitytools.d` can. A tool marked unused might
still be Steam's default for games without an override, so check
Steam > Settings > Compatibility before you remove the one it points to.

## What the app checks before deleting

Before it removes a prefix, the folder has to sit directly under a known
library's `compatdata`, its name has to be the prefix's AppID, and it can't
be a symlink. These checks run again right before the delete. Tools and
shader caches get the same treatment inside their own folders. Steam's own
runtime prefixes (Proton, Steam Linux Runtime) are listed, but the "select
all" checkbox skips them.
