"""Required Linux integration gates must fail, while optional runs may skip."""
from pathlib import Path

import pytest
import yaml

import conftest


@pytest.mark.parametrize("flag,exception", [("1", pytest.fail.Exception),
                                             (None, pytest.skip.Exception),
                                             ("0", pytest.skip.Exception)])
def test_missing_poppler_obeys_explicit_gate(monkeypatch, flag, exception):
    monkeypatch.setenv("CI", "true")  # CI alone must not require optional tools.
    if flag is None:
        monkeypatch.delenv("PDFREAD_REQUIRE_POPPLER", raising=False)
    else:
        monkeypatch.setenv("PDFREAD_REQUIRE_POPPLER", flag)
    monkeypatch.setattr(conftest.shutil, "which", lambda name: None)
    with pytest.raises(exception, match="pdftotext unavailable"):
        conftest.require_installed_poppler()


@pytest.mark.parametrize("module", ["reportlab", "pdf_inspector", "pypdfium2"])
@pytest.mark.parametrize("required", [False, True])
def test_missing_python_dependency_obeys_gate(monkeypatch, module, required):
    monkeypatch.setenv("PDFREAD_REQUIRE_POPPLER", "1" if required else "0")

    def missing(name):
        raise ModuleNotFoundError(name)

    monkeypatch.setattr(conftest.importlib, "import_module", missing)
    with pytest.raises(pytest.fail.Exception if required else pytest.skip.Exception,
                       match=module):
        conftest.integration_import(module)


def test_installed_dependencies_are_returned(monkeypatch):
    monkeypatch.setenv("PDFREAD_REQUIRE_POPPLER", "1")
    module = object()
    monkeypatch.setattr(conftest.importlib, "import_module", lambda name: module)
    monkeypatch.setattr(conftest.shutil, "which", lambda name: "/usr/bin/pdftotext")
    assert conftest.integration_import("pdf_inspector") is module
    conftest.require_installed_poppler()


@pytest.mark.parametrize("filename,job_name", [("ci.yml", "test"),
                                               ("matrix.yml", "matrix")])
def test_workflows_require_real_cid_gate_only_where_supported(filename, job_name):
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load((root / ".github" / "workflows" / filename).read_text())
    job = workflow["jobs"][job_name]
    steps = job["steps"]
    assert "PDFREAD_REQUIRE_POPPLER" not in workflow.get("env", {})
    assert "PDFREAD_REQUIRE_POPPLER" not in job.get("env", {})
    gates = [s for s in steps if s.get("env", {}).get("PDFREAD_REQUIRE_POPPLER") == "1"]
    assert len(gates) == 1
    gate = gates[0]
    assert "pdftotext -v" in gate["run"]
    assert "python -m pytest tests/test_reliability_integration.py::test_real_cid_chinese_is_recovered -ra" in gate["run"]
    assert any("poppler-utils poppler-data" in s.get("run", "") for s in steps)
    assert all("&&" not in s.get("run", "") for s in steps)
    if filename == "ci.yml":
        assert gate["if"] == "runner.os == 'Linux' && matrix.python == '3.12'"
        assert {"os": "ubuntu-latest", "python": "3.9"} in job["strategy"]["matrix"]["include"]
        assert any("python -m pip install -r requirements-dev.txt" in s.get("run", "") for s in steps)
    else:
        assert job["runs-on"] == "ubuntu-latest"
        assert next(s for s in steps if s.get("uses", "").startswith("actions/setup-python"))["with"]["python-version"] == "3.11"
