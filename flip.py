#!/usr/bin/env python3
"""flip: read every text file in a directory, one at a time, in a sensible order.

Built for tiny terminals (a phone over SSH) but sized dynamically, so it works
on a big desktop screen too.

Keys (all single keys, no modifiers needed):
    n / p        next / previous file
    f / space    page down        b   page up
    j / k        scroll down / up one line
    g / G        top / bottom of the current file
    #            toggle line numbers
    ?            help            q   quit
Arrow keys, PageUp/PageDown and the mouse wheel also scroll. If your terminal
reports taps as mouse clicks, the bottom button bar is tappable.

Scrolling and paging never change files; only n / p (or the file buttons) do.

Usage: flip.py [DIR] [--list]
"""
import curses
import functools
import locale
import os
import re
import subprocess
import sys

from pygments.lexers import get_lexer_for_filename, guess_lexer
from pygments.token import Token
from pygments.util import ClassNotFound

MAX_FILE_BYTES = 5 * 1024 * 1024
TAB = 4

# ---------------------------------------------------------------- discovery

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".tox",
             ".mypy_cache", ".pytest_cache", ".idea", ".gradle"}

BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".icns", ".tiff",
    ".pdf", ".zip", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".jar", ".war",
    ".class", ".o", ".a", ".so", ".dylib", ".dll", ".exe", ".pyc", ".pyo",
    ".woff", ".woff2", ".ttf", ".otf", ".eot", ".mp3", ".mp4", ".mov", ".avi",
    ".wav", ".ogg", ".flac", ".webm", ".sqlite", ".db", ".bin", ".wasm",
    ".psd", ".ai", ".DS_Store",
}


def list_files(root):
    """Relative paths ('/'-separated) of candidate files under root.

    Uses git so that ignored files are excluded; falls back to a plain walk
    when root is not inside a git work tree. Only paths are collected here;
    contents are read lazily, one file at a time.
    """
    paths = None
    try:
        out = subprocess.run(
            ["git", "-C", root, "ls-files", "-z", "--cached", "--others",
             "--exclude-standard"],
            capture_output=True, check=True).stdout
        paths = [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        pass
    if paths is None:
        paths = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            rel = os.path.relpath(dirpath, root)
            for f in filenames:
                paths.append(f if rel == "." else rel.replace(os.sep, "/") + "/" + f)
    seen = set()
    result = []
    for p in paths:
        if p in seen or os.path.splitext(p)[1].lower() in BINARY_EXTS:
            continue
        seen.add(p)
        if os.path.isfile(os.path.join(root, p)):  # drops deleted files, submodules
            result.append(p)
    result.sort(key=order_key)
    return result


# ------------------------------------------------------------------ ordering

# Within any directory, files with these names come first, in this order.
FRONT_DOOR = [
    "readme", "package.json", "pyproject.toml", "setup.py", "setup.cfg",
    "cargo.toml", "go.mod", "gemfile", "pom.xml", "build.gradle",
    "build.gradle.kts", "settings.gradle", "composer.json", "mix.exs",
    "package.swift", "deno.json", "cmakelists.txt", "meson.build", "makefile",
    "justfile", "dockerfile", "docker-compose.yml", "tsconfig.json",
]
ENTRY_STEMS = {"main", "index", "app", "__main__", "cli", "server", "lib", "mod"}
LATE_FILES = {"license", "licence", "copying", "changelog", "changes", "history",
              "contributing", "authors", "notice", "code_of_conduct"}
LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "cargo.lock",
             "poetry.lock", "uv.lock", "gemfile.lock", "go.sum", "composer.lock",
             "bun.lockb", "pipfile.lock"}
SOURCE_DIRS = {"src", "lib", "app", "pkg", "cmd", "internal", "source", "sources"}
TEST_DIRS = {"test", "tests", "spec", "specs", "__tests__", "e2e"}
DOC_DIRS = {"docs", "doc", "examples", "example", "samples", "scripts", "tools"}
VENDOR_DIRS = {"vendor", "third_party", "third-party", "external", "deps", "dist",
               "build"}


def _file_rank(name):
    low = name.lower()
    stem = low.split(".")[0]
    if stem == "readme":
        return 0
    if low in FRONT_DOOR:
        return 1 + FRONT_DOOR.index(low)
    base = len(FRONT_DOOR) + 2
    if stem in ENTRY_STEMS:
        return base
    if low.startswith("."):
        return base + 60  # dotfiles / config
    if stem in LATE_FILES:
        return base + 90
    return base + 30


def _dir_rank(name):
    low = name.lower()
    if low in SOURCE_DIRS:
        return 0
    if low in TEST_DIRS:
        return 30
    if low in DOC_DIRS:
        return 40
    if low in VENDOR_DIRS:
        return 60
    if low.startswith("."):
        return 50
    return 20


def _is_noise(name):
    low = name.lower()
    return low in LOCKFILES or low.endswith((".min.js", ".min.css", ".map"))


def order_key(path):
    """Deterministic reading order.

    Per directory: front-door files (README, manifests), then entry points,
    then other files by name, then subdirectories (source dirs first, then
    others, then tests, docs, vendored). Lockfiles/minified files go last.
    """
    parts = path.split("/")
    comps = []
    for i, part in enumerate(parts):
        if i == len(parts) - 1:
            comps.append((0, _file_rank(part), part.lower(), part))
        else:
            comps.append((1, _dir_rank(part), part.lower(), part))
    return (1 if _is_noise(parts[-1]) else 0, comps)


# ------------------------------------------------------------------- loading

_CTRL = {i: "\u00b7" for i in range(32) if i not in (9, 10)}
_CTRL[127] = "\u00b7"


# Style categories (index into Viewer.attrs).
DEFAULT, COMMENT, STRING, NUMBER, KEYWORD, BUILTIN, DEFNAME, DECORATOR, CONSTANT = range(9)
MAX_HIGHLIGHT_BYTES = 1024 * 1024


def _category(ttype):
    if ttype in Token.Comment:
        return COMMENT
    if ttype in Token.Literal.String:
        return STRING
    if ttype in Token.Literal.Number:
        return NUMBER
    if ttype in Token.Keyword.Constant or ttype in Token.Name.Constant:
        return CONSTANT
    if ttype in Token.Keyword or ttype in Token.Operator.Word or ttype in Token.Name.Tag:
        return KEYWORD
    if ttype in Token.Name.Decorator:
        return DECORATOR
    if ttype in Token.Name.Builtin or ttype in Token.Name.Attribute:
        return BUILTIN
    if ttype in Token.Name.Function or ttype in Token.Name.Class:
        return DEFNAME
    return DEFAULT


_category = functools.lru_cache(maxsize=None)(_category)


def find_lexer(path, first_line):
    try:
        return get_lexer_for_filename(path, stripnl=False)
    except ClassNotFound:
        pass
    if first_line.startswith("#!"):
        try:
            return guess_lexer(first_line + "\n", stripnl=False)
        except ClassNotFound:
            pass
    return None


def highlight(lexer, lines):
    """Per-line bytearrays of style categories, one byte per character.
    A lexer that fails leaves the remainder uncoloured."""
    styles = [bytearray(len(ln)) for ln in lines]
    row = col = 0
    try:
        for ttype, value in lexer.get_tokens("\n".join(lines)):
            cat = _category(ttype)
            for k, piece in enumerate(value.split("\n")):
                if k:
                    row += 1
                    col = 0
                if cat and piece and row < len(styles):
                    styles[row][col:col + len(piece)] = bytes([cat]) * len(piece)
                col += len(piece)
    except Exception:
        pass
    return styles


def _expand(line, style):
    """expandtabs + control-char replacement, keeping style bytes aligned."""
    if "\t" not in line:
        return line.translate(_CTRL), style
    text, sty = [], bytearray()
    col = 0
    for ch, st in zip(line, style):
        n = TAB - col % TAB if ch == "\t" else 1
        text.append(" " * n if ch == "\t" else ch)
        sty.extend(bytes([st]) * n)
        col += n
    return "".join(text).translate(_CTRL), sty


def load_file(path):
    """Return (lines, styles) for display, or None if the file should be
    skipped (binary, too large, unreadable). styles[i] is a bytes-like of
    style categories, one per character of lines[i]."""
    try:
        size = os.path.getsize(path)
        if size > MAX_FILE_BYTES:
            return None
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    text = data.decode("utf-8", "replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    raw = text.split("\n")
    if raw and raw[-1] == "":
        raw.pop()
    lexer = find_lexer(path, raw[0] if raw else "") if size <= MAX_HIGHLIGHT_BYTES else None
    styles = highlight(lexer, raw) if lexer else [bytes(len(ln)) for ln in raw]
    lines, out_styles = [], []
    for ln, st in zip(raw, styles):
        a, b = _expand(ln, st)
        lines.append(a)
        out_styles.append(b)
    return lines, out_styles


def wrap_lines(lines, width, styles=None):
    """Soft-wrap to `width` columns.
    Returns rows of (line_index, is_first, text, style_bytes)."""
    width = max(1, width)
    rows = []
    for i, ln in enumerate(lines):
        st = styles[i] if styles else bytes(len(ln))
        if not ln:
            rows.append((i, True, "", b""))
            continue
        for start in range(0, len(ln), width):
            rows.append((i, start == 0, ln[start:start + width], st[start:start + width]))
    return rows


# -------------------------------------------------------------------- viewer

BUTTONS = [("\u25c0 file", "prev_file"), ("\u25b2 pg", "page_up"), ("\u25b2", "up"),
           ("\u25bc", "down"), ("\u25bc pg", "page_down"), ("file \u25b6", "next_file")]

HELP = [
    "n / p     next / previous file",
    "f / space page down",
    "b         page up",
    "j / k     scroll down / up",
    "g / G     top / bottom of file",
    "#         line numbers on/off",
    "q         quit",
    "",
    "Scrolling never changes files.",
    "",
    "any key to close",
]


# Old ncurses mouse ABIs (e.g. macOS system ncurses 6.0) have no BUTTON5; there
# the wheel-down event is reported as REPORT_MOUSE_POSITION.
WHEEL_UP = getattr(curses, "BUTTON4_PRESSED", 0)
WHEEL_DOWN = getattr(curses, "BUTTON5_PRESSED", 0) or getattr(curses, "REPORT_MOUSE_POSITION", 0)


class Viewer:
    def __init__(self, stdscr, root, files):
        self.scr = stdscr
        self.root = root
        self.files = files
        self.idx = -1
        self.lines = []
        self.styles = []
        self.attrs = [0] * 9
        self.rows = []
        self.top = 0
        self.numbers = False
        self.msg = ""
        self.size = (0, 0)
        self.rows_key = None
        self.content_h = 1

    def setup_colors(self):
        """Follow the terminal's theme: default fg/bg plus the 16 ANSI colours,
        which the terminal remaps to its own palette."""
        if not curses.has_colors():
            self.attrs = [0, curses.A_DIM, 0, 0, curses.A_BOLD, 0, curses.A_BOLD, 0, 0]
            return
        curses.start_color()
        try:
            curses.use_default_colors()
            bg = -1
        except curses.error:
            bg = curses.COLOR_BLACK
        c = curses
        # DEFAULT, COMMENT, STRING, NUMBER, KEYWORD, BUILTIN, DEFNAME, DECORATOR, CONSTANT
        fgs = [-1 if bg == -1 else c.COLOR_WHITE, -1 if bg == -1 else c.COLOR_WHITE,
               c.COLOR_GREEN, c.COLOR_YELLOW, c.COLOR_MAGENTA, c.COLOR_CYAN,
               c.COLOR_BLUE, c.COLOR_YELLOW, c.COLOR_YELLOW]
        for i, fg in enumerate(fgs):
            curses.init_pair(i + 1, fg, bg)
        self.attrs = [curses.color_pair(i + 1) for i in range(len(fgs))]
        self.attrs[COMMENT] |= curses.A_DIM
        self.attrs[KEYWORD] |= curses.A_BOLD
        self.attrs[DEFNAME] |= curses.A_BOLD
        self.scr.bkgd(" ", self.attrs[DEFAULT])

    # --- file navigation
    def open_first(self):
        self.idx = -1
        return self.step(1)

    def step(self, direction):
        """Move to the next/previous viewable file; unviewable ones are dropped."""
        j = self.idx + direction
        while 0 <= j < len(self.files):
            loaded = load_file(os.path.join(self.root, self.files[j]))
            if loaded is not None:
                self.idx = j
                self.lines, self.styles = loaded
                self.top = 0
                self.rows_key = None
                return True
            del self.files[j]
            if direction < 0:
                self.idx -= 1
                j -= 1
        return False

    # --- layout
    def layout(self):
        h, w = self.scr.getmaxyx()
        self.bar = h >= 7
        self.content_h = max(1, h - 1 - (2 if self.bar else 1))
        gutter = len(str(len(self.lines))) + 1 if self.numbers else 0
        key = (w, gutter, self.numbers)
        if key != self.rows_key:
            anchor = self.rows[self.top][0] if self.rows and self.rows_key else 0
            self.rows = wrap_lines(self.lines, w - gutter - 1, self.styles)
            self.rows_key = key
            self.gutter = gutter
            self.top = next((r for r, row in enumerate(self.rows) if row[0] >= anchor),
                            0)
        self.top = max(0, min(self.top, self.max_top()))
        return h, w

    def max_top(self):
        return max(0, len(self.rows) - self.content_h)

    # --- drawing
    def put(self, y, x, s, w, attr=0):
        try:
            self.scr.addnstr(y, x, s, max(0, w - x), attr)
        except curses.error:
            pass

    def put_styled(self, y, x, text, sty, w):
        i = 0
        while i < len(text):
            j = i + 1
            while j < len(text) and sty[j] == sty[i]:
                j += 1
            self.put(y, x + i, text[i:j], w, self.attrs[sty[i]])
            i = j

    def draw(self):
        h, w = self.layout()
        self.scr.erase()
        if h < 4 or w < 12:
            self.put(0, 0, "too small", w)
            self.scr.refresh()
            return
        path = self.files[self.idx]
        head = f" [{self.idx + 1}/{len(self.files)}] "
        room = w - len(head) - 1
        shown = path if len(path) <= room else "\u2026" + path[-(room - 1):]
        self.put(0, 0, (head + shown).ljust(w - 1), w, self.attrs[DEFAULT] | curses.A_REVERSE)

        if not self.rows:
            self.put(1, 0, "(empty file)", w, self.attrs[COMMENT])
        for r in range(self.content_h):
            ri = self.top + r
            if ri >= len(self.rows):
                break
            lineno, first, text, sty = self.rows[ri]
            if self.gutter:
                label = str(lineno + 1).rjust(self.gutter - 1) if first else ""
                self.put(1 + r, 0, label, w, self.attrs[COMMENT])
            self.put_styled(1 + r, self.gutter, text, sty, w)

        n = len(self.rows)
        if self.top == 0 and n <= self.content_h:
            pos = "ALL"
        elif self.top == 0:
            pos = "TOP"
        elif self.top >= self.max_top():
            pos = "END"
        else:
            pos = f"{min(100, (self.top + self.content_h) * 100 // max(1, n))}%"
        first_line = self.rows[self.top][0] + 1 if self.rows else 0
        status = f" L{first_line}/{len(self.lines)} {pos}"
        if self.msg:
            status += f"  {self.msg}"
        self.put(h - (2 if self.bar else 1), 0, status, w, self.attrs[COMMENT])
        self.msg = ""

        if self.bar:
            self.cells = []
            cw = w // len(BUTTONS)
            for i, (label, action) in enumerate(BUTTONS):
                x = i * cw
                self.put(h - 1, x, label.center(cw - 1)[:cw - 1], x + cw, self.attrs[DEFAULT] | curses.A_REVERSE)
                self.cells.append((x, x + cw, action))
        self.scr.refresh()

    def show_help(self):
        self.scr.erase()
        h, w = self.scr.getmaxyx()
        for i, line in enumerate(HELP[:h - 1]):
            self.put(i, 1, line, w)
        self.scr.refresh()
        self.scr.getch()

    # --- actions
    def do(self, action):
        if action == "next_file" or action == "prev_file":
            if not self.step(1 if action == "next_file" else -1):
                self.msg = "last file" if action == "next_file" else "first file"
        elif action == "page_down":
            self.top = min(self.max_top(), self.top + max(1, self.content_h - 1))
        elif action == "page_up":
            self.top = max(0, self.top - max(1, self.content_h - 1))
        elif action == "down":
            self.top = min(self.max_top(), self.top + 1)
        elif action == "up":
            self.top = max(0, self.top - 1)
        elif action == "top":
            self.top = 0
        elif action == "bottom":
            self.top = self.max_top()
        elif action == "numbers":
            self.numbers = not self.numbers
        elif action == "help":
            self.show_help()

    KEYS = {
        ord("n"): "next_file", ord("p"): "prev_file",
        ord("f"): "page_down", ord(" "): "page_down", curses.KEY_NPAGE: "page_down",
        ord("b"): "page_up", curses.KEY_PPAGE: "page_up",
        ord("j"): "down", curses.KEY_DOWN: "down",
        ord("k"): "up", curses.KEY_UP: "up",
        ord("g"): "top", curses.KEY_HOME: "top",
        ord("G"): "bottom", curses.KEY_END: "bottom",
        ord("#"): "numbers", ord("?"): "help",
    }

    def handle_mouse(self):
        try:
            _, x, y, _, bstate = curses.getmouse()
        except curses.error:
            return
        wheel_up = WHEEL_UP
        wheel_down = WHEEL_DOWN
        if bstate & wheel_up:
            self.top = max(0, self.top - 3)
        elif bstate & wheel_down:
            self.top = min(self.max_top(), self.top + 3)
        elif self.bar and y == self.scr.getmaxyx()[0] - 1:
            for x0, x1, action in self.cells:
                if x0 <= x < x1:
                    self.do(action)
                    break

    def run(self):
        self.setup_colors()
        if not self.open_first():
            return False
        while True:
            self.draw()
            ch = self.scr.getch()
            if ch == ord("q"):
                return True
            if ch == curses.KEY_MOUSE:
                self.handle_mouse()
            elif ch in self.KEYS:
                self.do(self.KEYS[ch])


def main(argv=None):
    argv = sys.argv if argv is None else argv
    args = [a for a in argv[1:] if not a.startswith("--")]
    root = os.path.abspath(args[0] if args else ".")
    if not os.path.isdir(root):
        sys.exit(f"not a directory: {root}")
    files = list_files(root)
    if "--list" in argv:
        print("\n".join(files))
        return
    if not files:
        sys.exit("no files found")

    locale.setlocale(locale.LC_ALL, "")
    os.environ.setdefault("ESCDELAY", "25")

    def wrapped(stdscr):
        curses.curs_set(0)
        stdscr.keypad(True)
        mask = curses.BUTTON1_PRESSED
        mask |= WHEEL_UP | WHEEL_DOWN
        curses.mousemask(mask)
        curses.mouseinterval(0)
        return Viewer(stdscr, root, files).run()

    ok = curses.wrapper(wrapped)
    if not ok:
        sys.exit("no readable text files found")


if __name__ == "__main__":
    main()
