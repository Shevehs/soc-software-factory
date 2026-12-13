"""The asset registry: written by scripts/registry.py from the skill folders and their review records."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import registry  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HEADER = (
    "# Asset registry\n\nText above the table.\n\n"
    "| Asset | Type | Status | Evidence | Teams |\n| --- | --- | --- | --- | --- |\n"
)


class RegistryCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "assets/skills").mkdir(parents=True)
        self.status = self.root / "assets/STATUS.md"
        self.status.write_text(HEADER + "\nText below the table.\n")

    def skill(self, name="demo", text="do the thing\n"):
        folder = self.root / "assets/skills" / name
        folder.mkdir(exist_ok=True)
        (folder / "SKILL.md").write_text(text)
        return folder

    def row(self, name="demo"):
        rows = [r for r in self.status.read_text().split("\n") if r.startswith("| `%s` |" % name)]
        self.assertEqual(len(rows), 1, self.status.read_text())
        return [cell.strip() for cell in rows[0].strip("|").split("|")]

    def record(self, folder):
        return json.loads((folder / "review.json").read_text())

    def reviewed(self, folder):
        data = self.record(folder)
        data.update(
            status="Experimental", reviewer="@someone", date="2026-01-01", evidence="seen", teams="one"
        )
        (folder / "review.json").write_text(json.dumps(data))
        registry.update(self.root)


class ScriptTests(RegistryCase):
    def test_1_a_new_skill_gets_a_candidate_row(self):
        folder = self.skill()
        registry.update(self.root)
        self.assertEqual(self.row()[1:3], ["skill", "Candidate"])
        self.assertEqual(self.record(folder)["status"], "Candidate")
        text = self.status.read_text()
        self.assertIn("Text above the table.", text)
        self.assertIn("Text below the table.", text)

    def test_2_a_changed_skill_drops_back_to_candidate(self):
        folder = self.skill()
        registry.update(self.root)
        self.reviewed(folder)
        self.assertEqual(self.row()[2], "Experimental")
        self.skill(text="do another thing\n")
        registry.update(self.root)
        self.assertEqual(self.row()[2], "Candidate")
        data = self.record(folder)
        self.assertEqual((data["reviewer"], data["date"]), ("", ""))  # they reviewed the previous text

    def test_3_a_removed_skill_becomes_retired(self):
        folder = self.skill()
        registry.update(self.root)
        self.reviewed(folder)
        (folder / "SKILL.md").unlink()
        (folder / "review.json").unlink()
        folder.rmdir()
        registry.update(self.root)
        self.assertEqual(self.row()[2:], ["Retired", "seen", "one"])
        self.assertEqual(registry.problems(self.root), [])

    def test_4_a_registry_out_of_date_is_a_problem(self):
        folder = self.skill()
        self.assertIn("registry.py", "\n".join(registry.problems(self.root)))  # no row yet
        registry.update(self.root)
        self.assertEqual(registry.problems(self.root), [])
        self.skill(text="changed\n")
        self.assertIn("registry.py", "\n".join(registry.problems(self.root)))
        registry.update(self.root)
        self.status.write_text(self.status.read_text().replace("Candidate", "Standard"))  # edited by hand
        self.assertIn("registry.py", "\n".join(registry.problems(self.root)))
        self.assertEqual(self.record(folder)["status"], "Candidate")

    def test_5_a_status_is_never_raised_and_what_people_wrote_is_kept(self):
        folder = self.skill()
        registry.update(self.root)
        registry.update(self.root)
        self.assertEqual(self.row()[2], "Candidate")
        self.reviewed(folder)
        self.skill(text="changed\n")
        registry.update(self.root)
        self.assertEqual(self.row()[2:], ["Candidate", "seen", "one"])
        other = "| `helper` | sub-agent | Candidate | by hand | none |"
        self.status.write_text(
            self.status.read_text().replace("\n\nText below", "\n%s\n\nText below" % other)
        )
        registry.update(self.root)
        self.assertIn(other, self.status.read_text())

    def test_6_a_file_the_installer_would_not_ship_is_a_problem(self):
        folder = self.skill()
        (folder / "TRIAL.md").write_text("trial\n")
        (folder / ".DS_Store").write_text("")
        registry.update(self.root)
        self.assertEqual(registry.problems(self.root), [])
        (folder / "references.md").write_text("more\n")
        self.assertIn("references.md", "\n".join(registry.problems(self.root)))


class RobustnessTests(RegistryCase):
    def snapshot(self):
        return {
            p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*") if p.is_file()
        }

    def run_main(self, *args):
        out = io.StringIO()
        with mock.patch.object(registry, "ROOT", self.root), contextlib.redirect_stdout(out):
            code = registry.main(list(args))
        return code, out.getvalue()

    def refused(self, needle):
        before = self.snapshot()
        code, out = self.run_main()
        self.assertEqual(code, 1, out)
        self.assertEqual(len(out.strip().split("\n")), 1, out)
        self.assertIn(needle, out)
        self.assertEqual(self.snapshot(), before)

    def test_7_an_invalid_value_is_refused_and_nothing_is_written(self):
        folder = self.skill()
        registry.update(self.root)
        good = self.record(folder)
        for field, value in (
            ("status", "Aproved"),
            ("evidence", "a | b"),
            ("evidence", "line\nline"),
            ("teams", ["a", "b"]),
            ("reviewer", "x\ry"),
        ):
            (folder / "review.json").write_text(json.dumps(dict(good, **{field: value})))
            self.refused("demo/review.json")

    def test_8_an_unreadable_record_or_registry_names_the_file(self):
        folder = self.skill()
        registry.update(self.root)
        good = (folder / "review.json").read_text()
        data = json.loads(good)
        del data["teams"]
        for text in ("{not json", "[]", json.dumps(data)):
            (folder / "review.json").write_text(text)
            self.refused("demo/review.json")
        (folder / "review.json").write_text(good)
        self.status.write_text("# Asset registry\n\nno table here\n")
        self.refused("assets/STATUS.md")

    def test_9_replaced_rows_are_shown_and_other_rows_are_kept(self):
        self.skill()
        registry.update(self.root)
        strange = ["| a note |", "| `tool` | | Candidate | x | y |"]
        text = self.status.read_text().replace("| Candidate | none yet", "| Standard | none yet")
        self.status.write_text(text.replace("\n\nText below", "\n%s\n\nText below" % "\n".join(strange)))
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertIn("replaced: | `demo` | skill | Standard |", out)
        for row in strange:
            self.assertIn(row, self.status.read_text())
        self.assertNotIn("replaced:", self.run_main()[1])
        good = self.status.read_text()
        for row in ("| `demo` | skill | Standard | x |", "| `demo` | Skill | Standard | x | y |"):
            self.status.write_text(good.replace("\n\nText below", "\n%s\n\nText below" % row))
            self.refused("assets/STATUS.md")  # a second row would show another status

    def test_10_check_writes_nothing_and_fails_when_out_of_date(self):
        self.skill()
        before = self.snapshot()
        code, out = self.run_main("--check")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.run_main()[0], 0)
        self.assertEqual(self.run_main("--check"), (0, ""))


class RepositoryTests(unittest.TestCase):
    def test_4_the_registry_of_this_repository_is_up_to_date(self):
        self.assertEqual(registry.problems(ROOT), [])


if __name__ == "__main__":
    unittest.main()
