import os, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import phonereader as pr


def make_repo(files, gitignore=None):
    d = tempfile.mkdtemp()
    for p in files:
        full = os.path.join(d, p)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write("x\n")
    if gitignore is not None:
        with open(os.path.join(d, ".gitignore"), "w") as f:
            f.write(gitignore)
        subprocess.run(["git", "init", "-q"], cwd=d, check=True)
    return d


class Order(unittest.TestCase):
    def test_node_project(self):
        d = make_repo(["src/b.js", "src/a.js", "tests/t.js", "README.md", "package.json",
                       "package-lock.json", "index.js", "docs/x.md", "z.js", "lib/util/u.js"])
        self.assertEqual(pr.list_files(d), [
            "README.md", "package.json", "index.js", "z.js",
            "lib/util/u.js", "src/a.js", "src/b.js",
            "tests/t.js", "docs/x.md", "package-lock.json"])

    def test_deterministic(self):
        d = make_repo(["b.txt", "A.txt", "a.txt", "c/d.txt"])
        self.assertEqual(pr.list_files(d), pr.list_files(d))


class Git(unittest.TestCase):
    def test_ignored_skipped(self):
        d = make_repo(["keep.py", "out/gen.py", "node_modules/x.js"], gitignore="out/\nnode_modules/\n")
        self.assertEqual(pr.list_files(d), ["keep.py", ".gitignore"])


class Load(unittest.TestCase):
    def test_binary_skipped(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "f")
        open(p, "wb").write(b"ab\0cd")
        self.assertIsNone(pr.load_file(p))

    def test_wrap(self):
        rows = pr.wrap_lines(["abcdef", "", "xy"], 4)
        self.assertEqual(rows, [(0, True, "abcd", b"\0" * 4), (0, False, "ef", b"\0" * 2), (1, True, "", b""), (2, True, "xy", b"\0" * 2)])


class Highlight(unittest.TestCase):
    def hl(self, name, lines):
        return pr.highlight(pr.find_lexer(name, lines[0]), lines)

    def test_python(self):
        lines = ["@dec", "def foo(x):  # hi", "    return len(x) + 1 if x else None", "s = 'a'"]
        st = self.hl("a.py", lines)
        K, F, C, S, N, B, D, CO = pr.KEYWORD, pr.DEFNAME, pr.COMMENT, pr.STRING, pr.NUMBER, pr.BUILTIN, pr.DECORATOR, pr.CONSTANT
        self.assertEqual(set(st[0]), {D})
        self.assertEqual(st[1][:3], bytes([K] * 3))
        self.assertEqual(st[1][4:7], bytes([F] * 3))
        self.assertEqual(st[1][-4:], bytes([C] * 4))
        self.assertEqual(st[2][4:10], bytes([K] * 6))
        self.assertEqual(st[2][11:14], bytes([B] * 3))
        self.assertEqual(st[2][20], N)
        self.assertEqual(st[2][-4:], bytes([CO] * 4))
        self.assertEqual(st[3][4:7], bytes([S] * 3))

    def test_other_languages_and_multiline(self):
        st = self.hl("a.js", ["const x = 'hi';"])
        self.assertEqual(st[0][0], pr.KEYWORD)
        st = self.hl("a.py", ['x = """a', 'b"""'])
        self.assertEqual(set(st[1]), {pr.STRING})

    def test_lengths_match(self):
        lines = ["x = 'é日本'", "", "  y"]
        st = self.hl("a.py", lines)
        self.assertEqual([len(s) for s in st], [len(l) for l in lines])

    def test_unknown_and_shebang(self):
        self.assertIsNone(pr.find_lexer("LICENSE", "MIT"))
        self.assertIsNotNone(pr.find_lexer("tool", "#!/usr/bin/env python3"))

    def test_tabs_keep_styles_aligned(self):
        text, sty = pr._expand("\tx", bytes([0, pr.KEYWORD]))
        self.assertEqual((text, len(sty), sty[-1]), ("    x", 5, pr.KEYWORD))


if __name__ == "__main__":
    unittest.main()
