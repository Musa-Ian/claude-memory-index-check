"""Tests for check_memory_index.py: python3 -m unittest discover tests"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "cmi", Path(__file__).resolve().parent.parent / "memory-index-check" / "scripts" / "check_memory_index.py")
cmi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cmi)


class Folder:
    """A memory folder with MEMORY.md linking a.md and b.md, and both files."""

    def __init__(self, tmp: Path):
        self.mem = tmp / "memory"
        self.mem.mkdir()
        (self.mem / "MEMORY.md").write_text("# Index\n- [a](a.md)\n- [b](b.md)\n")
        (self.mem / "a.md").write_text("a\n")
        (self.mem / "b.md").write_text("b\n")

    def plain(self) -> int:
        with redirect_stdout(io.StringIO()):
            return cmi.main([str(self.mem)])


class Plain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.f = Folder(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_clean_folder_passes(self):
        self.assertEqual(self.f.plain(), 0)

    def test_unlinked_memory_fails(self):
        (self.f.mem / "c.md").write_text("c\n")
        self.assertEqual(self.f.plain(), 1)

    def test_over_200_lines_fails(self):
        with (self.f.mem / "MEMORY.md").open("a") as fh:
            fh.write("- x\n" * 198)
        self.assertEqual(self.f.plain(), 1)

    def test_200_lines_passes(self):
        with (self.f.mem / "MEMORY.md").open("a") as fh:
            fh.write("- x\n" * 197)
        self.assertEqual(self.f.plain(), 0)

    def test_over_25000_bytes_fails(self):
        with (self.f.mem / "MEMORY.md").open("a") as fh:
            fh.write("- " + "x" * 25_000 + "\n")
        self.assertEqual(self.f.plain(), 1)

    def test_broken_link_fails(self):
        with (self.f.mem / "MEMORY.md").open("a") as fh:
            fh.write("- [gone](gone.md)\n")
        self.assertEqual(self.f.plain(), 1)

    def test_link_in_an_index_file_counts(self):
        (self.f.mem / "c.md").write_text("c\n")
        (self.f.mem / "INDEX-DETAIL.md").write_text("- [c](c.md)\n")
        self.assertEqual(self.f.plain(), 0)

    def test_other_markdown_link_forms_count(self):
        for name, link in [("c.md", "[c](./c.md)"), ("d.md", "[d](<d.md>)"), ("e.md", '[e](e.md "title")'), ("g.md", "[g](g.md#part)")]:
            (self.f.mem / name).write_text("x\n")
            with (self.f.mem / "MEMORY.md").open("a") as fh:
                fh.write(f"- {link}\n")
        self.assertEqual(self.f.plain(), 0)

    def test_empty_or_missing_folder_fails(self):
        for name in ("a.md", "b.md"):
            (self.f.mem / name).unlink()
        (self.f.mem / "MEMORY.md").write_text("# Index\n")
        self.assertEqual(self.f.plain(), 1)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cmi.main([str(self.f.mem / "nope")]), 1)


class AfterEdit(unittest.TestCase):
    """The PostToolUse hook judges only the one edit it is called for."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.f = Folder(Path(self.tmp.name))
        self.m = str(self.f.mem)

    def tearDown(self):
        self.tmp.cleanup()

    def edit(self, tool: str, response=None, **args) -> tuple[int, str]:
        event = {"tool_name": tool, "tool_input": args, "tool_response": {} if response is None else response}
        sys.stdin = io.StringIO(json.dumps(event))
        err = io.StringIO()
        try:
            with redirect_stderr(err):
                rc = cmi.main(["--after-edit", self.m])
        finally:
            sys.stdin = sys.__stdin__
        return rc, err.getvalue()

    def grow(self, n: int):
        with (self.f.mem / "MEMORY.md").open("a") as fh:
            fh.write("- x\n" * n)

    def test_typing_a_link_to_a_missing_file_is_flagged(self):
        rc, err = self.edit("Edit", file_path=f"{self.m}/MEMORY.md", old_string="- [b](b.md)", new_string="- [b](b.md)\n- [n](new_note.md)")
        self.assertEqual(rc, 2)
        self.assertIn("new_note.md", err)

    def test_a_link_in_an_index_file_and_a_multiedit_count(self):
        rc, _ = self.edit("MultiEdit", file_path=f"{self.m}/INDEX-TOPICS.md", edits=[{"old_string": "x", "new_string": "[n](./n.md)"}])
        self.assertEqual(rc, 2)

    def test_a_failed_edit_is_not_judged(self):
        rc, _ = self.edit("Edit", response="Error: String to replace not found in file.", file_path=f"{self.m}/MEMORY.md",
                          old_string="- [b](b.md)", new_string="- [n](new_note.md)")
        self.assertEqual(rc, 0)

    def test_a_link_to_a_file_that_exists_passes(self):
        self.assertEqual(self.edit("Edit", file_path=f"{self.m}/MEMORY.md", old_string="# Index", new_string="# Index\n- [a](a.md)")[0], 0)

    def test_an_old_broken_link_the_edit_did_not_add_passes(self):
        (self.f.mem / "a.md").unlink()  # another session's broken link
        self.assertEqual(self.edit("Edit", file_path=f"{self.m}/MEMORY.md", old_string="- [a](a.md)", new_string="- [a](a.md) reworded")[0], 0)

    def test_a_whole_file_write_with_a_missing_target_is_flagged(self):
        rc, _ = self.edit("Write", file_path=f"{self.m}/MEMORY.md", content="# Index\n- [gone](gone.md)\n")
        self.assertEqual(rc, 2)

    def test_an_edit_that_adds_the_201st_line_is_flagged(self):
        self.grow(198)  # 201 lines, the last of them this edit's
        rc, err = self.edit("Edit", file_path=f"{self.m}/MEMORY.md", old_string="- x\n", new_string="- x\n- x\n")
        self.assertEqual(rc, 2)
        self.assertIn("201 lines", err)

    def test_an_edit_that_adds_the_byte_past_the_limit_is_flagged(self):
        (self.f.mem / "MEMORY.md").write_text("# Index\n- [a](a.md)\n- [b](b.md)\n" + "y" * 24_968 + "\n")
        rc, err = self.edit("Edit", file_path=f"{self.m}/MEMORY.md", old_string="yy\n", new_string="yyy\n")  # 25,000 before
        self.assertEqual(rc, 2)
        self.assertIn("bytes", err)

    def test_an_edit_to_a_file_another_session_put_over_passes(self):
        self.grow(199)  # over before this edit
        self.assertEqual(self.edit("Edit", file_path=f"{self.m}/MEMORY.md", old_string="# Index", new_string="# Index.")[0], 0)
        self.assertEqual(self.edit("Edit", file_path=f"{self.m}/MEMORY.md", old_string="- x\n- x\n", new_string="- x and x, joined\n")[0], 0)
        self.assertEqual(self.edit("Edit", file_path=f"{self.m}/MEMORY.md", old_string="- x\n", new_string="- x\n- y\n")[0], 0)

    def test_an_edit_to_a_file_another_session_put_over_the_bytes_passes(self):
        (self.f.mem / "MEMORY.md").write_text("# Index.\n- [a](a.md)\n- [b](b.md)\n" + "y" * 24_968 + "\n")
        # 25,002 bytes now, 25,001 before this edit's one byte: already over
        self.assertEqual(self.edit("Edit", file_path=f"{self.m}/MEMORY.md", old_string="# Index", new_string="# Index.")[0], 0)

    def test_moving_a_broken_link_within_one_multiedit_passes(self):
        (self.f.mem / "a.md").unlink()
        self.assertEqual(self.edit("MultiEdit", file_path=f"{self.m}/MEMORY.md", edits=[
            {"old_string": "- [a](a.md)\n", "new_string": ""},
            {"old_string": "- [b](b.md)\n", "new_string": "- [b](b.md)\n- [a](a.md)\n"}])[0], 0)

    def test_a_folder_given_with_a_tilde_is_found(self):
        event = {"tool_name": "Edit", "tool_input": {"file_path": f"{self.m}/MEMORY.md", "old_string": "x", "new_string": "[g](gone.md)"}}
        sys.stdin = io.StringIO(json.dumps(event))
        try:
            with mock.patch.dict(os.environ, {"HOME": str(self.f.mem.parent)}), redirect_stderr(io.StringIO()):
                self.assertEqual(cmi.main(["--after-edit", "~/memory"]), 2)
        finally:
            sys.stdin = sys.__stdin__

    def test_an_edit_that_shrinks_an_over_limit_file_passes(self):
        self.grow(199)  # another session's lines; this edit is the one taking lines out
        self.assertEqual(self.edit("Edit", file_path=f"{self.m}/MEMORY.md", old_string="- x\n- x\n", new_string="")[0], 0)

    def test_an_edit_under_the_limits_passes(self):
        self.grow(197)
        self.assertEqual(self.edit("Edit", file_path=f"{self.m}/MEMORY.md", old_string="# Index", new_string="# Index")[0], 0)

    def test_memory_files_and_other_folders_are_not_judged(self):
        self.grow(199)
        self.assertEqual(self.edit("Write", file_path=f"{self.m}/c.md", content="see [g](gone.md)")[0], 0)
        self.assertEqual(self.edit("Edit", file_path=f"{self.m}/../MEMORY.md", old_string="a", new_string="[g](gone.md)")[0], 0)
        self.assertEqual(self.edit("Read", file_path=f"{self.m}/MEMORY.md")[0], 0)

    def test_a_link_outside_the_folder_is_not_judged(self):
        self.assertEqual(self.edit("Edit", file_path=f"{self.m}/MEMORY.md", old_string="# Index", new_string="# Index [d](../docs/d.md)")[0], 0)

    def test_steps_aside_when_it_cannot_run(self):
        for stdin in ("not json", '{"tool_name": "Edit", "tool_input": ["odd"]}'):
            sys.stdin = io.StringIO(stdin)
            try:
                with redirect_stderr(io.StringIO()):
                    self.assertEqual(cmi.main(["--after-edit", self.m]), 0)
            finally:
                sys.stdin = sys.__stdin__


class Options(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.f = Folder(Path(self.tmp.name))
        self.m = str(self.f.mem)

    def tearDown(self):
        self.tmp.cleanup()

    def hook(self, argv, event) -> int:
        sys.stdin = io.StringIO(json.dumps(event))
        try:
            with redirect_stderr(io.StringIO()):
                return cmi.main(argv)
        finally:
            sys.stdin = sys.__stdin__

    def test_a_custom_index_glob_counts_its_links(self):
        (self.f.mem / "c.md").write_text("c\n")
        (self.f.mem / "TOPICS.md").write_text("- [c](c.md)\n")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cmi.main([self.m]), 1)  # TOPICS.md is a memory by default, c.md unlinked
            self.assertEqual(cmi.main(["--index", "TOPICS.md", self.m]), 0)

    def test_hook_without_a_folder_finds_it_from_the_edited_file(self):
        event = {"tool_name": "Edit", "tool_input": {"file_path": f"{self.m}/MEMORY.md", "old_string": "# Index", "new_string": "# Index [g](gone.md)"}}
        self.assertEqual(self.hook(["--after-edit"], event), 2)

    def test_hook_without_a_folder_ignores_a_memory_md_elsewhere(self):
        other = Path(self.tmp.name) / "notes"
        other.mkdir()
        (other / "MEMORY.md").write_text("# x\n")
        event = {"tool_name": "Edit", "tool_input": {"file_path": f"{other}/MEMORY.md", "old_string": "# x", "new_string": "[g](gone.md)"}}
        self.assertEqual(self.hook(["--after-edit"], event), 0)

    def test_plain_check_without_a_folder_is_a_usage_error(self):
        with redirect_stderr(io.StringIO()):
            self.assertEqual(cmi.main([]), 2)

    def test_hook_with_bad_arguments_steps_aside(self):
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            self.assertEqual(cmi.main(["--after-edit", "--bogus"]), 0)


if __name__ == "__main__":
    unittest.main()
