[Proton Prefix Manager](../README.md) · **Install** · [Using it](usage.md) · [Before you delete](safety.md) · [Similar tools](similar-tools.md) · [Development](development.md)

# Install

You need Linux and Python 3.11 or newer.

## With pipx

The easiest way is [pipx](https://pipx.pypa.io/), which keeps the app and
its Qt libraries out of your system Python:

```sh
pipx install git+https://github.com/buyukcerci/ProtonPrefixManager
proton-prefix-manager
```

To get pipx itself: `sudo pacman -S python-pipx` on Arch,
`sudo apt install pipx` on Debian and Ubuntu, `sudo dnf install pipx` on
Fedora. Then run `pipx ensurepath` once and open a new terminal.

A plain `pip install` into your system Python isn't recommended. Most
distributions block it now, and PySide6 is a large download you don't want
mixed with system packages.

## Steam Deck

I haven't tested it on a Deck yet. In Desktop Mode the "From source" steps
below should work, since SteamOS ships a recent Python. If you try it, I'd
like to hear how it went.

## From source

```sh
git clone https://github.com/buyukcerci/ProtonPrefixManager
cd ProtonPrefixManager
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/proton-prefix-manager
```

Next: [Using it](usage.md)
