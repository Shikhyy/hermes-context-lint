"""Discovery, the lint orchestration, and the plugin surface (tool JSON, slash command, settings)."""

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PLUGIN_INIT = Path(__file__).resolve().parent.parent / "__init__.py"
sys.path.insert(0, str(PLUGIN_INIT.parent))

from context_lint import discover as discover_mod
from context_lint import secrets, tool
from context_lint.discover import discover, project_root
from context_lint.tool import lint_target

PKG = "context_lint_plugin_pkg"


def fake_key():
    return "sk-" + "proj-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"


def load_plugin():
    """Load the plugin the way Hermes does: as a package, so its relative imports resolve."""
    spec = importlib.util.spec_from_file_location(PKG, PLUGIN_INIT, submodule_search_locations=[str(PLUGIN_INIT.parent)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[PKG] = module
    spec.loader.exec_module(module)
    return module


class FakeCtx:
    def __init__(self, cwd="", settings=None):
        self.cwd, self.settings = cwd, settings or {}
        self.tool = self.command = None

    def get_config(self, key, default=None):
        return self.settings.get(key, default)

    def session_cwd(self):
        return self.cwd

    def register_tool(self, name, toolset, schema, handler, **kw):
        self.tool = (name, toolset, schema, handler)

    def register_command(self, name, handler, description="", args_hint="", **kw):
        self.command = (name, handler, description, args_hint)


class ProjectCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.root = self.base / "proj"
        # An empty HERMES_HOME for every test. The plugin loaded by load_plugin() is a second package instance that the
        # patches below do not reach, so without this it would read the developer's real SOUL.md.
        (self.base / "empty_home").mkdir()
        env = mock.patch.dict(os.environ, {"HERMES_HOME": str(self.base / "empty_home")})
        env.start()
        self.addCleanup(env.stop)
        (self.root / ".git").mkdir(parents=True)
        (self.root / "src").mkdir()
        (self.root / "src" / "app.py").write_text("x = 1\n")
        for patched in (secrets, ):
            p = mock.patch.object(patched, "_core_redact", None)
            p.start()
            self.addCleanup(p.stop)
        for module in (discover_mod, tool):
            p = mock.patch.object(module, "hermes_home", return_value=None)
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class TestDiscovery(ProjectCase):
    def test_finds_the_chain_from_the_project_root_down_to_the_working_directory(self):
        self.write("AGENTS.md", "root")
        self.write("pkg/AGENTS.md", "pkg")
        self.write("pkg/CLAUDE.md", "claude")
        self.write("pkg/.cursor/rules/style.mdc", "rule")
        self.write("other/AGENTS.md", "elsewhere")
        found = sorted(p.relative_to(self.root.resolve()).as_posix() for p in discover(self.root / "pkg", include_soul=False))
        self.assertEqual(found, ["AGENTS.md", "pkg/.cursor/rules/style.mdc", "pkg/AGENTS.md", "pkg/CLAUDE.md"])

    def test_one_file_with_two_case_spellings_is_listed_once(self):
        self.write("AGENTS.md", "x")  # on a case-insensitive filesystem `agents.md` is the same file
        names = [p.name for p in discover(self.root, include_soul=False)]
        self.assertEqual(len(names), 1)

    def test_project_root_is_the_nearest_git_ancestor(self):
        (self.root / "a" / "b").mkdir(parents=True)
        self.assertEqual(project_root(self.root / "a" / "b"), self.root.resolve())

    def test_soul_md_comes_from_hermes_home(self):
        home = self.base / "home"
        home.mkdir()
        (home / "SOUL.md").write_text("identity")
        self.write("AGENTS.md", "x")
        with mock.patch.object(discover_mod, "hermes_home", return_value=home):
            names = [p.name for p in discover(self.root)]
            self.assertIn("SOUL.md", names)
            self.assertNotIn("SOUL.md", [p.name for p in discover(self.root, include_soul=False)])


class TestProjectIndex(ProjectCase):
    def test_matches_the_tail_of_a_real_file_and_skips_generated_folders(self):
        self.write("apps/desktop/src/store/session.ts", "x")
        self.write("node_modules/pkg/index.ts", "x")
        index = tool.ProjectIndex(self.root.resolve())
        self.assertTrue(index.has_tail("store/session.ts"))
        self.assertTrue(index.has_tail("apps/desktop/src/store/session.ts"))
        self.assertTrue(index.has_tail("session.ts"))
        self.assertFalse(index.has_tail("other/session.ts"))
        self.assertFalse(index.has_tail("pkg/index.ts"))  # inside node_modules: not indexed

    def test_a_partial_path_into_a_real_file_is_not_a_finding_but_a_nonexistent_name_is(self):
        self.write("apps/desktop/src/store/session.ts", "x")
        self.write("AGENTS.md", "See `store/session.ts` and `store/removed.ts`.\n")
        report = lint_target(None, str(self.root))
        self.assertEqual([f.message.split("`")[1] for f in report.findings], ["store/removed.ts"])


class TestLintTarget(ProjectCase):
    def test_a_credential_is_an_error_with_a_line_number_and_the_value_is_never_repeated(self):
        self.write("AGENTS.md", "# Rules\n\nUse tests.\n\nOPENAI_API_KEY=" + fake_key() + "\n")
        report = lint_target(None, str(self.root))
        found = [f for f in report.findings if f.rule == "CL010"]
        self.assertEqual([(f.file, f.line, f.severity) for f in found], [("AGENTS.md", 5, "error")])
        self.assertNotIn(fake_key(), json.dumps(report.to_dict()))
        self.assertNotIn("A1b2C3d4", json.dumps(report.to_dict()))

    def test_a_dead_reference_is_a_warning(self):
        self.write("AGENTS.md", "See `src/app.py` and `src/removed.py`.\n")
        report = lint_target(None, str(self.root))
        self.assertEqual([(f.rule, f.severity, f.line) for f in report.findings], [("CL020", "warning", 1)])

    def test_a_clean_project_has_no_findings(self):
        self.write("AGENTS.md", "Use `src/app.py`. Set `OPENAI_API_KEY` in your environment.\n")
        report = lint_target(None, str(self.root))
        self.assertEqual((report.files_checked, report.findings), (1, []))

    def test_severity_filter_and_limit_keep_counts_for_everything(self):
        self.write("AGENTS.md", "`src/a.py` `src/b.py` `src/c.py`\n\nOPENAI_API_KEY=" + fake_key() + "\n")
        report = lint_target(None, str(self.root), min_severity="warning", max_findings=2)
        self.assertEqual(len(report.findings), 2)
        self.assertTrue(report.truncated)
        self.assertEqual((report.total_findings, report.counts["error"], report.counts["warning"]), (4, 1, 3))
        self.assertEqual(report.findings[0].severity, "error")  # most severe first
        only_errors = lint_target(None, str(self.root), min_severity="error")
        self.assertEqual([f.rule for f in only_errors.findings], ["CL010"])

    def test_one_file_and_one_folder_can_be_named(self):
        agents = self.write("AGENTS.md", "`src/gone.py`\n")
        self.write("pkg/CLAUDE.md", "`src/gone2.py`\n")
        self.assertEqual(lint_target(str(agents), None).files_checked, 1)
        self.assertEqual(lint_target(str(self.root / "pkg"), None).files_checked, 2)  # CLAUDE.md + the root AGENTS.md
        self.assertIn("is not a file or a folder", lint_target(str(self.root / "missing"), None).error)

    def test_no_working_directory_and_no_path_is_an_error(self):
        self.assertIn("Could not determine", lint_target(None, None).error)

    def test_the_read_denylist_is_honoured(self):
        agents = self.write("AGENTS.md", "OPENAI_API_KEY=" + fake_key())
        with mock.patch.object(tool, "read_block_error", return_value="Read denied"):
            self.assertEqual(lint_target(str(agents), None).error, "Read denied")
            report = lint_target(None, str(self.root))
        self.assertEqual([f.rule for f in report.findings], [])  # CL001 info is hidden by default
        self.assertEqual(report.counts["info"], 1)

    def test_a_symlink_that_leaves_the_project_is_not_read(self):
        outside = self.base / "outside.md"
        outside.write_text("OPENAI_API_KEY=" + fake_key())
        os.symlink(outside, self.root / "AGENTS.md")
        report = lint_target(None, str(self.root), min_severity="info")
        self.assertEqual([f.rule for f in report.findings], ["CL001"])

    def test_oversized_files_are_skipped(self):
        self.write("AGENTS.md", "OPENAI_API_KEY=" + fake_key())
        with mock.patch.object(tool, "MAX_BYTES", 10):
            report = lint_target(None, str(self.root), min_severity="info")
        self.assertEqual([f.rule for f in report.findings], ["CL001"])

    def test_linting_changes_nothing_on_disk(self):
        path = self.write("AGENTS.md", "`src/gone.py` OPENAI_API_KEY=" + fake_key())
        before = (path.read_bytes(), path.stat().st_mtime_ns, sorted(p.name for p in self.root.rglob("*")))
        lint_target(None, str(self.root), min_severity="info")
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns, sorted(p.name for p in self.root.rglob("*"))), before)


class TestPlugin(ProjectCase):
    def register(self, cwd=None, settings=None):
        ctx = FakeCtx(cwd if cwd is not None else str(self.root), settings)
        load_plugin().register(ctx)
        return ctx

    def test_registers_one_tool_and_one_command(self):
        ctx = self.register()
        self.assertEqual((ctx.tool[0], ctx.command[0]), ("context_lint", "context-lint"))
        self.assertNotIn("required", ctx.tool[2]["parameters"])

    def test_the_tool_uses_the_sessions_working_directory_each_call(self):
        self.write("AGENTS.md", "`src/gone.py`\n")
        ctx = self.register()
        first = json.loads(ctx.tool[3]({}))
        self.assertEqual(first["files_checked"], 1)
        ctx.cwd = str(self.base)  # a folder with no context files
        second = json.loads(ctx.tool[3]({}))
        self.assertEqual(second["files_checked"], 0)

    def test_settings_and_arguments(self):
        self.write("AGENTS.md", "`src/a.py` `src/b.py`\n")
        ctx = self.register(settings={"min_severity": "error"})
        self.assertEqual(json.loads(ctx.tool[3]({}))["findings"], [])
        self.assertEqual(len(json.loads(ctx.tool[3]({"min_severity": "warning"}))["findings"]), 2)
        self.assertEqual(len(json.loads(ctx.tool[3]({"min_severity": "warning", "limit": 1}))["findings"]), 1)

    def test_bad_arguments_return_an_error_not_an_exception(self):
        ctx = self.register()
        self.assertIn("error", json.loads(ctx.tool[3]({"path": 5})))
        self.assertIn("error", json.loads(self.register(cwd="").tool[3]({})))

    def test_the_command_prints_a_summary_and_never_the_secret(self):
        self.write("AGENTS.md", "`src/gone.py`\nOPENAI_API_KEY=" + fake_key() + "\n")
        text = self.register().command[1]("")
        self.assertIn("1 file(s) checked: 1 error(s), 1 warning(s)", text)
        self.assertIn("CL010", text)
        self.assertNotIn(fake_key(), text)

    def test_plugin_does_not_touch_sys_path(self):
        before = list(sys.path)
        load_plugin()
        self.assertEqual(sys.path, before)


if __name__ == "__main__":
    unittest.main()
