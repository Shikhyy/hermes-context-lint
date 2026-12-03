"""References to files that do not exist: found when stale, never guessed from prose, code blocks or placeholders."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from context_lint.references import reference_findings


class RefCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "src").mkdir()
        (self.root / "src" / "app.py").write_text("x = 1\n")
        (self.root / "docs").mkdir()
        (self.root / "docs" / "ARCH.md").write_text("# Arch\n")

    def tearDown(self):
        self._tmp.cleanup()

    def paths(self, text, file_dir=None):
        found = reference_findings(text, file_dir or self.root, self.root, "AGENTS.md")
        return [f.message.split("`")[1] for f in found]


class TestReferences(RefCase):
    def test_an_existing_path_is_fine_and_a_missing_one_is_reported_with_its_line(self):
        text = "Intro.\n\nSee `src/app.py` and `src/old_module.py`.\n"
        found = reference_findings(text, self.root, self.root, "AGENTS.md")
        self.assertEqual([f.message.split("`")[1] for f in found], ["src/old_module.py"])
        self.assertEqual((found[0].rule, found[0].severity, found[0].line), ("CL020", "warning", 3))

    def test_markdown_link_targets_are_checked_including_bare_file_names(self):
        text = "Read [the architecture](docs/ARCH.md), [the guide](GUIDE.md) and [gone](docs/GONE.md)."
        self.assertEqual(self.paths(text), ["GUIDE.md", "docs/GONE.md"])

    def test_a_path_is_found_next_to_the_file_or_under_the_project_root(self):
        (self.root / "sub").mkdir()
        (self.root / "sub" / "local.md").write_text("x")
        text = "See `sub/local.md` and `docs/ARCH.md`."
        self.assertEqual(self.paths(text, file_dir=self.root), [])
        self.assertEqual(self.paths("See `local.md`.", file_dir=self.root / "sub"), [])  # bare in prose: not checked
        self.assertEqual(self.paths("See [local](local.md) and `docs/ARCH.md`.", file_dir=self.root / "sub"), [])

    def test_line_suffixes_are_stripped(self):
        self.assertEqual(self.paths("See `src/app.py:42` and `src/app.py:10-20` and `src/gone.py:7`."), ["src/gone.py"])

    def test_each_path_is_reported_once(self):
        self.assertEqual(self.paths("`src/gone.py` then `src/gone.py` again."), ["src/gone.py"])


class TestPartialPaths(RefCase):
    def test_a_path_relative_to_a_parent_folder_is_found(self):
        lib = self.root / "apps" / "web" / "src" / "lib"
        lib.mkdir(parents=True)
        (lib / "util.ts").write_text("x")
        # an AGENTS.md in apps/web/src that says `src/lib/util.ts` means apps/web/src/lib/util.ts
        self.assertEqual(self.paths("See `src/lib/util.ts`.", file_dir=self.root / "apps" / "web" / "src"), [])
        self.assertEqual(self.paths("See `src/lib/gone.ts`.", file_dir=self.root / "apps" / "web" / "src"),
                         ["src/lib/gone.ts"])

    def test_the_tail_of_a_real_project_file_is_accepted_through_locate(self):
        real = {"store/session.ts"}
        text = "See `store/session.ts` and `store/other.ts`."
        found = reference_findings(text, self.root, self.root, "AGENTS.md", locate=lambda p: p in real)
        self.assertEqual([f.message.split("`")[1] for f in found], ["store/other.ts"])

    def test_template_names_are_ignored(self):
        self.assertEqual(self.paths("`tools/your_tool.py` `examples/foo.py` `src/my-module.ts` `src/my_module.py`"), [])


class TestNotGuessed(RefCase):
    def test_fenced_code_blocks_are_never_checked(self):
        text = "```bash\ncat src/gone.py\n```\n\n~~~\nsrc/also_gone.py\n~~~\n"
        self.assertEqual(self.paths(text), [])

    def test_bare_file_names_in_prose_are_too_ambiguous(self):
        self.assertEqual(self.paths("Edit `config.yaml` or `Makefile` or `README.md`."), [])

    def test_placeholders_globs_urls_and_absolute_paths_are_ignored(self):
        text = ("`src/<name>.py` `src/*.py` `src/{a,b}.py` `$HOME/x.py` `https://x.y/z.md` `/etc/hosts.conf` "
                "`~/notes.md` `src/...` [site](https://x.y/z.md) [anchor](#top) [mail](mailto:a@b.c)")
        self.assertEqual(self.paths(text), [])

    def test_generated_folders_and_unknown_extensions_are_ignored(self):
        text = "`dist/bundle.js` `node_modules/x/index.js` `build/out.html` `src/data.bin` `src/archive.zip`"
        self.assertEqual(self.paths(text), [])

    def test_a_file_inside_a_named_skill_is_not_a_project_file(self):
        text = "The checklist is `references/salvage.md` in the `foo-dev` skill.\n\nSee also `references/gone.md`."
        self.assertEqual(self.paths(text), ["references/gone.md"])  # only the line that does not mention a skill

    def test_commands_and_text_with_spaces_are_ignored(self):
        self.assertEqual(self.paths("Run `python src/gone.py --flag` then `cat docs/GONE.md`."), [])


if __name__ == "__main__":
    unittest.main()
