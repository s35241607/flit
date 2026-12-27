"""The Python packages Flit installs: exact versions with hashes, in step with
requirements.txt, and used by both install scripts."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

APP = Path(__file__).resolve().parents[1]
ROOT = APP.parent


def _pins(name: str) -> dict[str, tuple[str, int]]:
    """Package -> (version, number of hashes) of a lock file."""
    text = (APP / name).read_text(encoding="utf-8").replace("\\\n", " ")
    pins = {}
    for line in text.splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            found = re.match(r"([A-Za-z0-9._-]+)==(\S+)\s", line + " ")
            assert found, f"not an exact version: {line[:80]}"
            pins[canonicalize_name(found[1])] = (found[2], len(re.findall(r"--hash=sha256:[0-9a-f]{64}\b", line)))
    return pins


def test_every_locked_package_has_a_hash() -> None:
    for name in ("requirements-lock.txt", "requirements-build.txt"):
        pins = _pins(name)
        assert pins and [p for p, (_version, hashes) in pins.items() if not hashes] == []


def test_the_lock_is_in_step_with_the_ranges() -> None:
    pins = _pins("requirements-lock.txt")
    lines = (APP / "requirements.txt").read_text(encoding="utf-8").splitlines()
    wanted = [Requirement(line) for line in lines if line.strip() and not line.startswith("#")]
    assert wanted
    for need in wanted:
        version, _hashes = pins[canonicalize_name(need.name)]
        assert need.specifier.contains(version), f"{need} but the lock has {version}: write the lock again"


@pytest.mark.parametrize("script", ["install.ps1", "scripts/deploy-local.ps1"])
def test_the_install_scripts_use_the_lock(script: str) -> None:
    path = ROOT / script
    if not path.exists():
        pytest.skip("an installed copy has no scripts")
    source = path.read_text(encoding="utf-8-sig").replace("`\n", " ")
    installs = re.findall(r"^\s*uv pip install .+$", source, re.M)
    assert len(installs) == 1
    for part in ("--require-hashes", "requirements-lock.txt", "--build-constraints", "requirements-build.txt"):
        assert part in installs[0]
