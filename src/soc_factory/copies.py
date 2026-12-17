"""What the factory copies into a repository: the actions, the scripts, and the workflow's path."""

from soc_factory import paths

WORKFLOW_PATH = ".github/workflows/guardrails.yml"
STARTER_ACTIONS = ("secrets", "unicode", "trailers")  # what the starter level runs
VENDOR_ACTIONS = "./.github/factory/actions"  # actions copied into the target with --vendor
VENDOR_SCRIPTS = ".github/scripts"  # where the copied actions find ../../../scripts/<name>
STARTER_SCRIPTS = (
    "check_unicode.py",
    "check_trailers.py",
    "policy.json",
)  # policy.json: read by check_trailers


ALL_SCRIPTS = (*STARTER_SCRIPTS, "check_protected_tests.py", "check_cases.py")
TEST_SCRIPT = "run_tests.py"  # copied only when CI runs the project's tests


def action_ref(params, name):
    """`uses:` value of a factory action: the copy in the target, or the pinned factory repository."""
    if params.get("vendor"):
        return "%s/%s" % (VENDOR_ACTIONS, name)
    return "%s/.github/actions/%s@%s" % (params["factory_repo"], name, params["sha"])


def vendor_files(params):
    """Copies of the CI actions and of the scripts they call, for --vendor."""
    starter = params.get("level") == "starter"
    names = STARTER_ACTIONS if starter else sorted(p.name for p in (paths.ROOT / ".github/actions").iterdir())
    names = [name for name in names if name != "tests"] + (["tests"] if params.get("tests") else [])
    files = {}
    for name in names:
        files["%s/%s/action.yml" % (VENDOR_ACTIONS[2:], name)] = paths.read_source(
            ".github/actions/%s/action.yml" % name
        )
    scripts = STARTER_SCRIPTS if starter else ALL_SCRIPTS
    scripts += (TEST_SCRIPT,) if params.get("tests") else ()
    for script in scripts:
        files["%s/%s" % (VENDOR_SCRIPTS, script)] = paths.read_source("scripts/%s" % script)
    return files
