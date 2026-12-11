"""Observe plugin-added markers, import errors, and the cost of filtered reruns."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def run(root, *options):
    log = root / "bodies.txt"
    log.write_text("")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=no", *options],
        cwd=root,
        env=dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1"),
        text=True,
        capture_output=True,
        check=False,
    )
    return {
        "exit": result.returncode,
        "bodies": log.read_text().splitlines(),
        "output": (result.stdout + result.stderr).strip(),
    }


def observe(scenario):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "pytest.ini").write_text("[pytest]\nmarkers =\n    old\n    chosen\n")
        (root / "test_a.py").write_text(
            "from pathlib import Path\n"
            "import pytest\n"
            "@pytest.mark.old\n"
            "def test_old():\n"
            "    with Path('bodies.txt').open('a') as f: f.write('old\\n')\n"
            "    assert False\n"
        )
        (root / "test_b.py").write_text(
            "from pathlib import Path\n"
            "if Path('import_error').exists(): raise RuntimeError('collection check')\n"
            "def test_peer():\n"
            "    with Path('bodies.txt').open('a') as f: f.write('peer\\n')\n"
            "    assert not Path('break_peer').exists()\n"
        )
        if scenario == "late_marker":
            (root / "conftest.py").write_text(
                "import pytest\n"
                "@pytest.hookimpl(tryfirst=True)\n"
                "def pytest_collection_modifyitems(items):\n"
                "    for item in items:\n"
                "        if item.name == 'test_peer': item.add_marker(pytest.mark.chosen)\n"
            )
        seed = run(root)
        assert seed["exit"] == 1 and sorted(seed["bodies"]) == ["old", "peer"], seed
        if scenario == "late_marker":
            (root / "break_peer").touch()
            return run(root, "--lf", "-m", "chosen")
        (root / "import_error").touch()
        if scenario == "import_error_plain":
            return run(root, "--lf")
        return run(root, "--lf", "-m", "old")


def count_imports(options):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "pytest.ini").write_text("[pytest]\nmarkers = old\n")
        for i in range(24):
            body = "import pytest\n@pytest.mark.old\ndef test_old(): assert False\n" if i == 0 else "def test_ok(): pass\n"
            (root / f"test_{i:02}.py").write_text(
                "from pathlib import Path\n"
                "with Path('imports.txt').open('a') as f: f.write(__name__ + '\\n')\n" + body
            )
        assert run(root)["exit"] == 1
        (root / "imports.txt").write_text("")
        assert run(root, *options)["exit"] == 1
        return len(set((root / "imports.txt").read_text().splitlines()))


if __name__ == "__main__":
    variant = sys.argv[1]
    if variant not in {"original", "patch"}:
        raise SystemExit("Expected original or patch")
    results = {name: observe(name) for name in ("late_marker", "import_error_filtered", "import_error_plain")}
    results["module_counts"] = {"plain": count_imports(["--lf"]), "filtered": count_imports(["--lf", "-m", "old"])}
    print(json.dumps(results, indent=2), flush=True)
    original = variant == "original"
    expected = {
        "late_marker": (5, []) if original else (1, ["peer"]),
        "import_error_filtered": (1, ["old"]) if original else (2, []),
        "import_error_plain": (1, ["old"]),
    }
    for name, (status, bodies) in expected.items():
        assert (results[name]["exit"], results[name]["bodies"]) == (status, bodies), name
    assert results["module_counts"] == {"plain": 1, "filtered": 1 if original else 24}
    if not original:
        assert "RuntimeError: collection check" in results["import_error_filtered"]["output"]
