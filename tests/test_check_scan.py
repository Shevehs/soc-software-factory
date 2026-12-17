"""check_scan.py: thresholds and exceptions for the dependency and code scans (ADR 0014)."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import check_scan  # noqa: E402

TODAY = "2027-01-15"


def osv(*packages):
    """OSV-Scanner JSON with one lock file; each package is (name, [(ids, aliases, severity)])."""
    return {
        "results": [
            {
                "source": {"path": "/src/requirements.txt", "type": "lockfile"},
                "packages": [
                    {
                        "package": {"name": name, "version": "1.0", "ecosystem": "PyPI"},
                        "groups": [
                            {"ids": ids, "aliases": aliases, "max_severity": sev}
                            for ids, aliases, sev in vulns
                        ],
                    }
                    for name, vulns in packages
                ],
            }
        ]
    }


def bandit(*results, errors=()):
    """Bandit JSON; each result is (test_id, filename, severity, confidence)."""
    return {
        "errors": [{"filename": name, "reason": "syntax error"} for name in errors],
        "results": [
            {
                "test_id": test_id,
                "filename": filename,
                "line_number": 3,
                "issue_severity": severity,
                "issue_confidence": confidence,
                "issue_text": "text",
            }
            for test_id, filename, severity, confidence in results
        ],
    }


def entry(scanner="deps", id="GHSA-1", expires="2027-03-01", **extra):
    found = {"scanner": scanner, "id": id, "reason": "why", "owner": "@alice", "expires": expires}
    found.update(extra)
    return found


class CheckScanTests(unittest.TestCase):
    def run_check(self, scanner, results, exceptions=None, raw_exceptions=None, root=None):
        """(exit code, printed lines, summary) of one run in a temporary folder."""
        with tempfile.TemporaryDirectory() as tmp:
            results_path = os.path.join(tmp, "results.json")
            with open(results_path, "w", encoding="utf-8") as handle:
                handle.write(results if isinstance(results, str) else json.dumps(results))
            exceptions_path = os.path.join(tmp, "scan-exceptions.json")
            if exceptions is not None:
                raw_exceptions = json.dumps({"version": 1, "exceptions": exceptions})
            if raw_exceptions is not None:
                with open(exceptions_path, "w", encoding="utf-8") as handle:
                    handle.write(raw_exceptions)
            summary = os.path.join(tmp, "summary.md")
            argv = ["--scanner", scanner, "--results", results_path, "--exceptions", exceptions_path]
            argv += ["--root", root] if root else []
            out = io.StringIO()
            with (
                contextlib.redirect_stdout(out),
                unittest.mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": summary}),
            ):
                rc = check_scan.main(argv + ["--today", TODAY])
            text = Path(summary).read_text(encoding="utf-8") if os.path.exists(summary) else ""
        return rc, out.getvalue().splitlines(), text

    # deps

    def test_a_clean_dependency_scan_passes(self):
        rc, lines, summary = self.run_check("deps", {"results": []})
        self.assertEqual(rc, 0)
        self.assertEqual(lines[-1], "deps: 0 failing, 0 accepted, 0 listed")
        self.assertIn("### deps: 0 failing", summary)

    def test_every_vulnerability_fails_whatever_its_severity(self):
        results = osv(("requests", [(["PYSEC-1"], ["GHSA-1"], "7.5"), (["PYSEC-2"], [], "")]))
        rc, lines, summary = self.run_check("deps", results)
        self.assertEqual(rc, 1)
        self.assertIn("FAIL PYSEC-1 requests 1.0 in src/requirements.txt (7.5)", lines)
        self.assertIn("FAIL PYSEC-2 requests 1.0 in src/requirements.txt (no score)", lines)
        self.assertIn("| fails | PYSEC-1 |", summary)

    def test_an_exception_by_any_name_of_the_advisory_accepts_it(self):
        results = osv(("requests", [(["PYSEC-1"], ["GHSA-1", "CVE-2018-1"], "7.5")]))
        for name in ("PYSEC-1", "ghsa-1", "CVE-2018-1"):
            with self.subTest(name=name):
                rc, lines, _ = self.run_check("deps", results, [entry(id=name)])
                self.assertEqual(rc, 0)
                self.assertTrue(lines[0].startswith("accepted PYSEC-1 requests 1.0"), lines)
                self.assertIn("(@alice, until 2027-03-01)", lines[0])

    def test_osv_results_without_groups_count_each_vulnerability(self):
        results = {
            "results": [
                {
                    "source": {"path": "/src/sub/poetry.lock"},
                    "packages": [
                        {
                            "package": {"name": "jinja2", "version": "2.10"},
                            "vulnerabilities": [{"id": "GHSA-2", "aliases": ["CVE-2"]}, {"id": "GHSA-3"}],
                        }
                    ],
                }
            ]
        }
        rc, lines, _ = self.run_check("deps", results, [entry(id="CVE-2")], root="/src")
        self.assertEqual(rc, 1)
        self.assertIn("FAIL GHSA-3 jinja2 2.10 in sub/poetry.lock (no score)", lines)
        self.assertTrue(lines[1].startswith("accepted GHSA-2 jinja2 2.10 in sub/poetry.lock"), lines)

    def test_results_that_are_not_osv_json_fail(self):
        for results in ("not json", "{}", "[]"):
            with self.subTest(results=results):
                rc, lines, _ = self.run_check("deps", results)
                self.assertEqual(rc, 1)
                self.assertTrue(lines[0].startswith("FAIL deps:"), lines)

    def test_missing_results_fail(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = check_scan.main(
                ["--scanner", "deps", "--results", "/nonexistent/osv.json", "--exceptions", ""]
            )
        self.assertEqual(rc, 1)
        self.assertIn("cannot read the deps results", out.getvalue())

    # sast

    def test_medium_or_high_findings_fail_and_low_ones_are_listed(self):
        results = bandit(
            ("B602", "./src/a.py", "HIGH", "HIGH"),
            ("B608", "src/b.py", "MEDIUM", "MEDIUM"),
            ("B101", "src/c.py", "LOW", "HIGH"),
            ("B311", "src/d.py", "HIGH", "LOW"),
        )
        rc, lines, _ = self.run_check("sast", results)
        self.assertEqual(rc, 1)
        self.assertEqual(sum(line.startswith("FAIL") for line in lines), 2)
        self.assertEqual(sum(line.startswith("listed") for line in lines), 2)
        self.assertIn("FAIL B602 src/a.py:3 text (high severity, high confidence)", lines)
        self.assertEqual(lines[-1], "sast: 2 failing, 0 accepted, 2 listed")

    def test_low_findings_alone_pass(self):
        rc, _, _ = self.run_check("sast", bandit(("B101", "src/c.py", "LOW", "HIGH")))
        self.assertEqual(rc, 0)

    def test_a_sast_exception_covers_its_file_only(self):
        results = bandit(("B602", "./src/a.py", "HIGH", "HIGH"), ("B602", "src/b.py", "HIGH", "HIGH"))
        rc, lines, _ = self.run_check("sast", results, [entry("sast", "B602", path="src/a.py")])
        self.assertEqual(rc, 1)
        self.assertIn("FAIL B602 src/b.py:3 text (high severity, high confidence)", lines)
        self.assertTrue(any(line.startswith("accepted B602 src/a.py:3") for line in lines))

    def test_paths_are_compared_from_the_root_of_the_repository(self):
        results = bandit(("B602", "/home/runner/work/r/r/src/a.py", "HIGH", "HIGH"))
        for path in ("src/a.py", "./src/a.py", "src\\a.py"):
            with self.subTest(path=path):
                rc, _, _ = self.run_check(
                    "sast", results, [entry("sast", "B602", path=path)], root="/home/runner/work/r/r"
                )
                self.assertEqual(rc, 0)

    def test_a_sast_exception_without_a_path_is_refused(self):
        rc, lines, _ = self.run_check("sast", bandit(), [entry("sast", "B602")])
        self.assertEqual(rc, 1)
        self.assertIn("names the file it covers", lines[0])

    def test_a_file_bandit_could_not_read_fails(self):
        rc, lines, _ = self.run_check("sast", bandit(errors=["src/broken.py"]))
        self.assertEqual(rc, 1)
        self.assertIn("Bandit could not read: src/broken.py", lines[0])

    # exceptions file

    def test_no_exceptions_file_is_allowed(self):
        rc, _, _ = self.run_check("deps", {"results": []})
        self.assertEqual(rc, 0)

    def test_an_expired_exception_no_longer_applies(self):
        results = osv(("requests", [(["PYSEC-1"], ["GHSA-1"], "7.5")]))
        rc, lines, _ = self.run_check("deps", results, [entry(expires="2027-01-14")])
        self.assertEqual(rc, 1)
        self.assertIn("expired on 2027-01-14: it no longer applies", "\n".join(lines))

    def test_an_exception_applies_up_to_its_expiry_day(self):
        results = osv(("requests", [(["PYSEC-1"], ["GHSA-1"], "7.5")]))
        rc, _, _ = self.run_check("deps", results, [entry(expires=TODAY)])
        self.assertEqual(rc, 0)

    def test_an_exception_more_than_a_year_ahead_does_not_apply(self):
        results = osv(("requests", [(["PYSEC-1"], ["GHSA-1"], "7.5")]))
        rc, lines, _ = self.run_check("deps", results, [entry(expires="2028-01-17")])
        self.assertEqual(rc, 1)
        self.assertIn("more than a year ahead", "\n".join(lines))
        rc, _, _ = self.run_check("deps", results, [entry(expires="2028-01-16")])  # 366 days
        self.assertEqual(rc, 0)

    def test_an_entry_missing_a_field_fails(self):
        for field in ("scanner", "id", "reason", "owner", "expires"):
            with self.subTest(field=field):
                incomplete = entry()
                incomplete[field] = " "
                rc, lines, _ = self.run_check("deps", {"results": []}, [incomplete])
                self.assertEqual(rc, 1)
                self.assertIn("misses %s" % field, lines[0])

    def test_an_invalid_exceptions_file_fails(self):
        for raw in (
            "{",
            '{"version": 2, "exceptions": []}',
            '{"version": 1}',
            '{"version": 1, "exceptions": [1]}',
        ):
            with self.subTest(raw=raw):
                rc, lines, _ = self.run_check("deps", {"results": []}, raw_exceptions=raw)
                self.assertEqual(rc, 1)
                self.assertTrue(lines[0].startswith("FAIL deps:"), lines)

    def test_a_file_that_cannot_be_read_is_in_the_summary(self):
        rc, _, summary = self.run_check("sast", "not json")
        self.assertEqual(rc, 1)
        self.assertIn("### sast: FAIL", summary)

    def test_a_cell_keeps_the_table_whole(self):
        results = bandit(("B602", "src/a.py", "HIGH", "HIGH"))
        results["results"][0]["issue_text"] = "two\nlines | and a bar"
        _, _, summary = self.run_check("sast", results)
        self.assertIn("src/a.py:3 two lines \\| and a bar", summary)

    def test_a_bad_date_or_scanner_fails(self):
        for bad in (entry(expires="next year"), entry(expires="20270301"), entry(scanner="secrets")):
            with self.subTest(bad=bad):
                rc, _, _ = self.run_check("deps", {"results": []}, [bad])
                self.assertEqual(rc, 1)

    def test_an_unused_exception_is_reported_without_failing(self):
        rc, lines, summary = self.run_check(
            "deps", {"results": []}, [entry(), entry("sast", "B602", path="a.py")]
        )
        self.assertEqual(rc, 0)
        self.assertIn("note: exception deps GHSA-1 matches no finding: remove it", lines)
        self.assertNotIn("B602", "\n".join(lines))  # another scanner's entry is that scan's business
        self.assertIn("- note: exception deps GHSA-1", summary)


if __name__ == "__main__":
    unittest.main()
