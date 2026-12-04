"""Tests for the policy loader and check registry."""

from pathlib import Path

import pytest
import yaml

from callguard.checks.base import all_check_names
from callguard.policy.loader import PolicyError, check_label_coverage, load_policy_pack

PACK = Path(__file__).parents[2] / "policies" / "rbi_recovery_v1.yaml"


def _write(tmp_path: Path, mutate) -> Path:  # type: ignore[no-untyped-def]
    data = yaml.safe_load(PACK.read_text(encoding="utf-8"))
    mutate(data)
    p = tmp_path / "p.yaml"
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return p


def test_shipped_pack_loads_with_21_policies() -> None:
    """The shipped pack has P01..P21 and all checks resolve."""
    pack = load_policy_pack(PACK)
    assert [p.id for p in pack.policies] == [f"P{i:02d}" for i in range(1, 22)]
    assert pack.version == "1.2.0"


def test_registry_has_all_check_types() -> None:
    """Every layout check is registered."""
    names = all_check_names()
    assert len(names) == 19
    assert "semantic.llm_policy" in names and "detector.lexicon" in names


def test_unknown_check_fails(tmp_path: Path) -> None:
    """An unknown check name fails with a clear message."""
    p = _write(tmp_path, lambda d: d["policies"][0]["checks"].append({"check": "deterministic.nope"}))
    with pytest.raises(PolicyError, match="unknown check 'deterministic.nope'"):
        load_policy_pack(p)


def test_missing_param_fails(tmp_path: Path) -> None:
    """A missing required param fails."""
    p = _write(tmp_path, lambda d: d["policies"][0]["checks"][0]["params"].pop("start"))
    with pytest.raises(PolicyError, match="missing params"):
        load_policy_pack(p)


def test_duplicate_id_fails(tmp_path: Path) -> None:
    """Duplicate policy IDs fail."""
    p = _write(tmp_path, lambda d: d["policies"].append(dict(d["policies"][0])))
    with pytest.raises(PolicyError, match="duplicate policy id P01"):
        load_policy_pack(p)


def test_enabled_policy_without_checks_fails(tmp_path: Path) -> None:
    """Coverage: an enabled policy needs at least one check."""
    p = _write(tmp_path, lambda d: d["policies"][0].update(checks=[]))
    with pytest.raises(PolicyError, match="coverage gap"):
        load_policy_pack(p)


def test_invalid_yaml_and_schema(tmp_path: Path) -> None:
    """Broken YAML and schema errors are PolicyErrors."""
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: [", encoding="utf-8")
    with pytest.raises(PolicyError):
        load_policy_pack(bad)
    p = _write(tmp_path, lambda d: d["policies"][0].update(severity="bogus"))
    with pytest.raises(PolicyError, match="schema validation"):
        load_policy_pack(p)


def test_label_coverage() -> None:
    """Labels naming a policy outside the pack are rejected."""
    pack = load_policy_pack(PACK)
    check_label_coverage(pack, ["P01", "P21"])
    with pytest.raises(PolicyError):
        check_label_coverage(pack, ["P99"])
