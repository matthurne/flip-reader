# flip

Read every text file in a directory, one at a time, in a sensible order, in your terminal.

`flip` is built for tiny terminals (like a phone over SSH) but sizes itself dynamically, so it works just as well on a big desktop screen. Every action is a single key, with no modifiers needed.

## Features

- **Sensible order:** README and project manifests first, then entry points, then other files by name, then subdirectories (source, then others, then tests, docs and vendored code). Lockfiles and minified files go last.
- **Respects `.gitignore`:** inside a git repo it reads files from `git ls-files`, so ignored files are skipped. Outside one it walks the directory and skips common junk (`node_modules`, `.venv`, `__pycache__`, ...).
- **Skips binaries:** images, archives, fonts and other binary types are left out.
- **Syntax highlighting** via [Pygments](https://pygments.org/), using your terminal's own colors.
- **Touch friendly:** mouse wheel scrolling, plus a tappable button bar if your terminal reports taps as mouse clicks.

## Install

Requires Python 3.9+ and a Unix-like system (it uses `curses`).

```sh
git clone https://github.com/matthurne/flip-reader.git
cd flip-reader
uv tool install .        # or: pipx install .
```

The package is named `flip-reader`, but the command it installs is `flip`.

For development, use `uv tool install --editable .`.

## Usage

```sh
flip [DIR] [--list]
```

- `DIR` is the directory to read (default: the current directory).
- `--list` prints the files in reading order and exits.

## Keys

| Key | Action |
|---|---|
| `n` / `p` | next / previous file |
| `f` / `space` | page down |
| `b` | page up |
| `j` / `k` | scroll down / up one line |
| `g` / `G` | top / bottom of the current file |
| `#` | toggle line numbers |
| `?` | help |
| `q` | quit |

Arrow keys, PageUp/PageDown and the mouse wheel also scroll. Scrolling and paging never change files. Only `n` / `p` (or the file buttons) do.

## Development

```sh
uv sync
uv run pytest
```

## License

[MIT](LICENSE)
