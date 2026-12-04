"""Load and validate a policy pack from YAML."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import yaml
from pydantic import ValidationError

from callguard.checks.base import get_check
from callguard.models import PolicyPack, Severity


class PolicyError(Exception):
    """Invalid policy pack or policy coverage gap (CLI exit code 2)."""


def validate_pack(pack: PolicyPack) -> None:
    """Validate a parsed pack: unique IDs, known checks, required params, coverage, weights.

    Raises:
        PolicyError: with every problem listed in the message.
    """
    problems: list[str] = []
    seen: set[str] = set()
    for sev in Severity:
        if sev not in pack.severity_weights:
            problems.append(f"severity_weights missing {sev.value!r}")
    for pol in pack.policies:
        if pol.id in seen:
            problems.append(f"duplicate policy id {pol.id}")
        seen.add(pol.id)
        if pol.enabled and not pol.checks:
            problems.append(f"{pol.id}: enabled policy has no checks (coverage gap)")
        for spec in pol.checks:
            try:
                cls = get_check(spec.check)
            except KeyError:
                problems.append(f"{pol.id}: unknown check {spec.check!r}")
                continue
            missing = [p for p in cls.required_params if p not in spec.params]
            if missing:
                problems.append(f"{pol.id}: check {spec.check!r} missing params {missing}")
    if problems:
        raise PolicyError("invalid policy pack:\n  - " + "\n  - ".join(problems))


def check_label_coverage(pack: PolicyPack, label_policy_ids: Iterable[str]) -> None:
    """Fail if a labels file names a policy that is not in the pack.

    Raises:
        PolicyError: listing the unknown policy IDs.
    """
    known = {p.id for p in pack.policies}
    unknown = sorted(set(label_policy_ids) - known)
    if unknown:
        raise PolicyError(f"labels reference policies not in the pack: {unknown}")


def load_policy_pack(path: str | Path) -> PolicyPack:
    """Read, parse and validate a policy pack YAML file.

    Raises:
        PolicyError: on unreadable YAML, schema errors or validation failures.
    """
    p = Path(path)
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise PolicyError(f"cannot read policy pack {p}: {exc}") from exc
    if not isinstance(raw, dict):
        raise PolicyError(f"policy pack {p} must be a YAML mapping")
    try:
        pack = PolicyPack.model_validate(raw)
    except ValidationError as exc:
        raise PolicyError(f"policy pack {p} fails schema validation:\n{exc}") from exc
    validate_pack(pack)
    return pack
