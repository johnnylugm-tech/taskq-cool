"""Unit and static NFR tests (TEST_SPEC, "Deferred to Downstream Phases")."""

import ast
import asyncio
import configparser
import hashlib
import hmac
import importlib.metadata
import json
import logging
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from radon.complexity import cc_visit
from radon.metrics import mi_visit
from radon.raw import analyze

from taskq_api import logging_setup
from taskq_api.__main__ import main
from taskq_api.models.domain import Scope
from taskq_api.repository import schema_state
from taskq_api.repository.session import make_session_factory, session_scope
from taskq_api.service import auth
from taskq_api.service.runner import run_command

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "03-development" / "tests"
SRC = ROOT / "03-development" / "src"
PACKAGE = SRC / "taskq_api"
ALLOWED_LICENSES = {
    "MIT",
    "MIT-0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "Apache-2.0",
    "PSF-2.0",
}
SPDX_ID = {"BSD 3-Clause License": "BSD-3-Clause"}  # pg8000 has no SPDX id


def _trees(root=SRC):
    return {p: ast.parse(p.read_text()) for p in sorted(root.rglob("*.py"))}


def _calls(tree):
    return (node for node in ast.walk(tree) if isinstance(node, ast.Call))


def _importlinter():
    parser = configparser.ConfigParser()
    parser.read(ROOT / ".importlinter")
    return parser


def _lint_imports(source_dir):
    return subprocess.run(
        [
            str(Path(sys.executable).parent / "lint-imports"),
            "--config",
            str(ROOT / ".importlinter"),
            "--no-cache",
        ],
        cwd=source_dir,
        env={"PYTHONPATH": str(source_dir)},
        capture_output=True,
        text=True,
    )


def _pins(name):
    lines = (ROOT / name).read_text().splitlines()
    return [line.strip() for line in lines if line.strip() and line[0] != "#"]


def _runtime_closure():
    """Every distribution the runtime requirements pull in."""
    pending = [Requirement(line) for line in _pins("requirements.txt")]
    seen = set()
    while pending:
        name = canonicalize_name(pending.pop().name)
        if name in seen:
            continue
        seen.add(name)
        for line in importlib.metadata.requires(name) or []:
            requirement = Requirement(line)
            if not requirement.marker or requirement.marker.evaluate({"extra": ""}):
                pending.append(requirement)
    return seen


def _sbom():
    return json.loads((ROOT / "08-config" / "SBOM.json").read_text())["dependencies"]


def _harness_features():
    path = ROOT / ".methodology" / "harness_config.json"
    return json.loads(path.read_text())["features"]


def _recipe():
    text = (ROOT / "Makefile").read_text().replace("$(PYTHON)", "python")
    return text.split("\nverify-system:\n", 1)[1]


def _env_example():
    return (ROOT / ".env.example").read_text().splitlines()


def test_nfr02_no_shell_true_eval_exec_in_source():
    shell_true_hits, eval_hits, builtin_exec_hits = "0", "0", "0"
    calls = [call for tree in _trees().values() for call in _calls(tree)]

    def builtin(name):
        return sum(isinstance(c.func, ast.Name) and c.func.id == name for c in calls)

    result_shell_true = sum(
        k.arg == "shell" and getattr(k.value, "value", None) is True
        for c in calls
        for k in c.keywords
    )

    assert result_shell_true == int(shell_true_hits)
    assert builtin("eval") == int(eval_hits)
    assert builtin("exec") == int(builtin_exec_hits)


def test_nfr02_no_sql_string_concatenation():
    sql_concat_hits = "0"
    sql = re.compile(r"\b(SELECT .* FROM|INSERT INTO|UPDATE \w+ SET|DELETE FROM)\b", re.S)

    def assembled(node):
        if isinstance(node, (ast.JoinedStr, ast.BinOp)):
            return node
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "format":
            return node.func
        return None

    result_hits = [
        f"{path.name}:{node.lineno}"
        for path, tree in _trees().items()
        for node in ast.walk(tree)
        if assembled(node)
        and any(
            isinstance(part, ast.Constant)
            and isinstance(part.value, str)
            and sql.search(part.value)
            for part in ast.walk(assembled(node))
        )
    ]

    assert len(result_hits) == int(sql_concat_hits), result_hits


def test_nfr02_api_key_hashed_and_compared_in_constant_time(tmp_path, monkeypatch):
    hash_hex_length, min_compare_digest_calls = "64", "1"
    url = f"sqlite:///{tmp_path / 'keys.db'}"
    monkeypatch.setenv("TASKQ_DB_URL", url)
    schema_state.upgrade_head()
    factory = make_session_factory(url, 1)
    compared = []
    real_compare = hmac.compare_digest
    monkeypatch.setattr(
        hmac, "compare_digest", lambda a, b: compared.append(1) or real_compare(a, b)
    )

    with session_scope(factory) as uow:
        plaintext = auth.create_key(uow, Scope.READ)
    with session_scope(factory) as uow:
        key = auth.authenticate(uow, plaintext)
    factory.kw["bind"].dispose()

    assert len(key.key_hash) == int(hash_hex_length)
    assert key.key_hash == hashlib.sha256(plaintext.encode()).hexdigest()
    assert len(compared) >= int(min_compare_digest_calls)


def test_nfr02_bandit_reports_no_high_or_medium():
    bandit_high, bandit_medium = "0", "0"
    completed = subprocess.run(
        [sys.executable, "-m", "bandit", "-r", str(SRC), "-f", "json", "-q"],
        capture_output=True,
        text=True,
    )
    totals = json.loads(completed.stdout)["metrics"]["_totals"]

    assert totals["SEVERITY.HIGH"] == int(bandit_high)
    assert totals["SEVERITY.MEDIUM"] == int(bandit_medium)


def test_nfr03_no_bare_except_or_except_exception_pass():
    bare_except_hits, except_pass_hits = "0", "0"
    handlers = [
        node
        for tree in _trees().values()
        for node in ast.walk(tree)
        if isinstance(node, ast.ExceptHandler)
    ]

    result_bare = sum(h.type is None for h in handlers)
    result_pass = sum(
        getattr(h.type, "id", "") in {"Exception", "BaseException"}
        and all(isinstance(s, ast.Pass) for s in h.body)
        for h in handlers
    )

    assert result_bare == int(bare_except_hits)
    assert result_pass == int(except_pass_hits)


def test_nfr03_cancelled_error_is_reraised():
    swallowed_cancellations = "0"

    async def cancel_a_run():
        run = asyncio.create_task(run_command("sleep 30", 60))
        await asyncio.sleep(0.2)
        run.cancel()
        await asyncio.wait([run])
        return run

    run = asyncio.run(cancel_a_run())

    result_swallowed = int(not run.cancelled())
    assert result_swallowed == int(swallowed_cancellations)


def test_nfr04_secret_lines_redacted_in_output_tails():
    unredacted_lines, secret_shapes, password_hits = "0", "4", "0"
    sk_line, token_line = "key sk-abcdefgh12345678", "token=abc123secret"
    bearer_line = "Bearer abc.def.ghi"
    postgres_line = "postgres://user:pgpw@db.example/taskq"
    stderr_line = "token=errsecret123"
    driver_url_line = "postgresql+pg8000://user:s3cretpw@db.example/taskq"
    tail_fields = "stdout_tail,stderr_tail"
    shapes = [sk_line, token_line, bearer_line, postgres_line]
    script = (
        "import sys\n"
        f"print({chr(10).join([*shapes, driver_url_line])!r})\n"
        f"print({stderr_line!r}, file=sys.stderr)"
    )

    result = asyncio.run(
        run_command(shlex.join([sys.executable, "-c", script]), 10)
    )

    tails = [getattr(result, field) for field in tail_fields.split(",")]
    lines = [line for tail in tails for line in tail.splitlines()]
    assert len(shapes) == int(secret_shapes)
    assert sum(line != "[REDACTED]" for line in lines) == int(unredacted_lines)
    assert len(lines) == len(shapes) + 2
    assert sum(tail.count("s3cretpw") for tail in tails) == int(password_hits)


def test_nfr04_db_url_password_absent_from_logs_and_errors(
    tmp_path, monkeypatch, capsys, caplog
):
    password_hits = "0"
    password = "s3cretpw"
    url = f"sqlite:///{tmp_path / password / 'missing.db'}"
    monkeypatch.setenv("TASKQ_DB_URL", url)
    logging_setup.configure()
    caplog.set_level(logging.DEBUG)

    exit_code = main(["healthcheck"])

    captured = capsys.readouterr()
    result_text = captured.out + captured.err + caplog.text
    assert exit_code == 1
    assert captured.err
    assert result_text.count(password) == int(password_hits)


def test_nfr05_public_symbols_have_docstrings_with_requirement_refs():
    docstring_coverage_pct = "100"
    reference = re.compile(r"N?FR-\d+|Citations:")
    public = []

    def collect(path, body):
        for node in body:
            if isinstance(
                node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
            ) and (not node.name.startswith("_") or node.name == "__init__"):
                documented = bool(reference.search(ast.get_docstring(node) or ""))
                public.append((f"{path.name}:{node.name}", documented))
                if isinstance(node, ast.ClassDef):
                    collect(path, node.body)

    for path, tree in _trees(PACKAGE).items():
        collect(path, tree.body)

    missing = [name for name, documented in public if not documented]
    result_pct = 100 * (len(public) - len(missing)) / len(public)
    assert result_pct == int(docstring_coverage_pct), missing


def test_nfr06_importlinter_declares_layers_contract():
    layer_count = "4"
    contract = _importlinter()["importlinter:contract:layers-stack"]

    assert contract["type"] == "layers"
    assert len(contract["layers"].split()) == int(layer_count)


def test_nfr06_config_and_errors_independence_contract():
    independent_modules = "2"
    contract = _importlinter()["importlinter:contract:independence-config-errors"]

    assert contract["type"] == "independence"
    assert len(contract["modules"].split()) == int(independent_modules)


def test_nfr06_forbidden_contract_blocks_sqlalchemy_outside_repository(tmp_path):
    min_broken_contracts_on_injected_import = "1"
    copy = tmp_path / "src"
    shutil.copytree(SRC, copy, ignore=shutil.ignore_patterns("__pycache__"))
    with (copy / "taskq_api" / "config.py").open("a") as handle:
        handle.write("\nimport sqlalchemy  # injected\n")

    completed = _lint_imports(copy)

    result_broken = int(re.search(r"(\d+) broken", completed.stdout).group(1))
    assert completed.returncode != 0
    assert result_broken >= int(min_broken_contracts_on_injected_import)


def test_nfr06_lint_imports_exits_zero():
    exit_status = "0"

    completed = _lint_imports(SRC)

    assert completed.returncode == int(exit_status), completed.stdout


def test_nfr06_importlinter_has_no_wildcard_ignores_or_downgrade():
    ignore_imports_entries = "0"
    parser = _importlinter()

    result_entries = sum(
        len(parser[s].get("ignore_imports", "").split()) for s in parser.sections()
    )

    assert result_entries == int(ignore_imports_entries)
    assert "unmatched_ignore_imports_alerting" not in (ROOT / ".importlinter").read_text()


def test_nfr07_requirements_pinned_and_lock_complete():
    unpinned_count, missing_from_lock = "0", "0"
    runtime, lock = _pins("requirements.txt"), set(_pins("requirements.lock"))

    assert sum("==" not in line for line in [*runtime, *lock]) == int(unpinned_count)
    assert len(set(runtime) - lock) == int(missing_from_lock)
    locked = {canonicalize_name(line.split("==")[0]) for line in lock}
    assert len(_runtime_closure() - locked) == int(missing_from_lock)


def test_nfr07_dependency_licenses_within_allowlist():
    disallowed_licenses = "0"

    def license_of(name):
        metadata = importlib.metadata.metadata(name)
        return (
            metadata.get("License-Expression")
            or metadata.get("License")
            or " ".join(metadata.get_all("Classifier") or [])
        )

    result_disallowed = [
        name
        for name in _runtime_closure()
        if SPDX_ID.get(license_of(name), license_of(name)) not in ALLOWED_LICENSES
    ]

    assert len(result_disallowed) == int(disallowed_licenses), result_disallowed


def test_nfr07_license_scan_covers_full_dependency_tree():
    unscanned_dependencies = "0"
    scanned = {canonicalize_name(d["name"]) for d in _sbom() if d["license"]}

    result_unscanned = _runtime_closure() - scanned

    assert len(result_unscanned) == int(unscanned_dependencies), result_unscanned


def test_nfr07_sbom_lists_name_version_license_and_direct_flag():
    required_fields, incomplete_entries = "4", "0"
    fields = ("name", "version", "license", "dependency")
    direct = {line.split("==")[0] for line in _pins("requirements.txt")}
    entries = _sbom()

    result_incomplete = sum(not all(e.get(f) for f in fields) for e in entries)

    assert len(fields) == int(required_fields)
    assert entries
    assert result_incomplete == int(incomplete_entries)
    assert {e["name"] for e in entries if e["dependency"] == "direct"} == direct


def test_nfr08_mutation_testing_enabled_in_harness_config():
    mutation_flag_count = "1"

    result_count = int(_harness_features().get("mutation_testing") is True)

    assert result_count == int(mutation_flag_count)


def test_nfr08_mutation_scope_service_repository_with_reason():
    scoped_layers, min_reason_count = "2", "1"
    parser = configparser.ConfigParser()
    parser.read(ROOT / "setup.cfg")
    scope = [p.strip() for p in parser["mutmut"]["paths_to_mutate"].split(",")]
    reason = _harness_features().get("mutation_testing_scope_reason", "")

    assert len(scope) == int(scoped_layers)
    assert sorted(Path(p).name for p in scope) == ["repository", "service"]
    assert int(bool(reason)) >= int(min_reason_count)


def test_nfr09_test_config_excludes_no_tests():
    exclusion_hits = "0"
    configs = [ROOT / "setup.cfg", *TESTS.rglob("conftest.py")]
    pattern = re.compile(r"--ignore|--deselect|collect_ignore|(?<!\S)-k\s")

    result_hits = [p.name for p in configs if pattern.search(p.read_text())]

    assert len(result_hits) == int(exclusion_hits), result_hits


def test_nfr10_integration_tests_use_asgi_transport_not_handlers():
    direct_handler_calls = "0"
    handlers = {
        node.name
        for tree in _trees(PACKAGE / "api").values()
        for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.decorator_list
    }
    trees = _trees(TESTS / "integration")

    result_calls = [
        call.func.attr
        for tree in trees.values()
        for call in _calls(tree)
        if getattr(call.func, "attr", "") in handlers
        and getattr(call.func.value, "id", "") in {"tasks", "runs", "health", "metrics"}
    ]

    assert handlers
    assert len(result_calls) == int(direct_handler_calls)
    assert "ASGITransport" in (TESTS / "integration" / "conftest.py").read_text()


def test_nfr11_maintainability_index_lloc_weighted_at_least_80():
    mi_floor = "80"
    sources = [path.read_text() for path in SRC.rglob("*.py")]
    weighted = [(mi_visit(s, True), analyze(s).lloc) for s in sources]

    result_mi = sum(mi * n for mi, n in weighted) / sum(n for _, n in weighted)

    assert result_mi >= float(mi_floor)


def test_nfr11_function_cyclomatic_complexity_at_most_10():
    cc_max = "10"

    result_over = [
        f"{path.name}:{block.name}"
        for path in SRC.rglob("*.py")
        for block in cc_visit(path.read_text())
        if block.complexity > int(cc_max)
    ]

    assert result_over == []


def test_nfr11_file_line_and_directory_file_limits():
    max_file_lines, max_dir_files = "400", "15"
    files = list(SRC.rglob("*.py"))

    result_lines = max(len(p.read_text().splitlines()) for p in files)
    result_files = max(
        sum(p.parent == directory for p in files) for directory in {p.parent for p in files}
    )

    assert result_lines <= int(max_file_lines)
    assert result_files <= int(max_dir_files)


def test_nfr11_api_handlers_at_most_40_lines():
    handler_max_lines = "40"

    result_lengths = [
        node.end_lineno - node.lineno + 1
        for tree in _trees(PACKAGE / "api").values()
        for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.decorator_list
    ]

    assert result_lengths
    assert max(result_lengths) <= int(handler_max_lines)


def test_nfr12_verify_system_runs_alembic_upgrade_head():
    min_upgrade_head_steps = "1"

    result_steps = _recipe().count("alembic upgrade head")

    assert result_steps >= int(min_upgrade_head_steps)


def test_nfr12_verify_system_runs_full_test_suite():
    min_full_suite_steps = "1"

    result_steps = len(re.findall(r"pytest 03-development/tests(?=\s)", _recipe()))

    assert result_steps >= int(min_full_suite_steps)


def test_nfr12_verify_system_smokes_healthz_and_readyz():
    smoked_endpoints = "2"
    recipe = _recipe()

    result_endpoints = sum(path in recipe for path in ("/healthz", "/readyz"))

    assert "uvicorn taskq_api.app:app" in recipe
    assert result_endpoints == int(smoked_endpoints)


def test_nfr12_verify_system_runs_downgrade_base_then_upgrade():
    min_round_trip_steps = "1"

    result_steps = len(
        re.findall(r"alembic downgrade base;[^\n]*\n[^\n]*alembic upgrade head", _recipe())
    )

    assert result_steps >= int(min_round_trip_steps)


def test_nfr12_env_example_declares_12_taskq_vars_with_comments():
    taskq_var_count, uncommented_vars = "12", "0"
    lines = _env_example()
    declared = [i for i, line in enumerate(lines) if line.startswith("TASKQ_")]

    result_uncommented = sum(i == 0 or not lines[i - 1].startswith("#") for i in declared)

    assert len(declared) == int(taskq_var_count)
    assert result_uncommented == int(uncommented_vars)


@pytest.mark.parametrize("log_format", ["json", "text"])
def test_nfr04_configured_log_format_and_level_apply(log_format, monkeypatch, capsys):
    logging_setup.configure("WARNING", log_format)
    logger = logging.getLogger("taskq_api")
    handler = logger.handlers[0]
    record = logging.LogRecord("taskq_api.x", logging.WARNING, "f", 1, "token=abc", (), None)

    handler.filter(record)
    result_line = handler.format(record)
    logging_setup.configure()

    assert "[REDACTED]" in result_line
    assert "token=abc" not in result_line
    assert result_line.startswith("{") == (log_format == "json")
