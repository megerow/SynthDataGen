from synthgen.engine import Dataset
from synthgen.safety import SafetySettings, safety_for
from synthgen.validators.base import Finding, ValidationReport
from synthgen.validators.cross import validate_cross_table
from synthgen.validators.distribution import validate_distributions
from synthgen.validators.integrity import validate_integrity
from synthgen.validators.leak import validate_leaks
from synthgen.validators.pools import validate_pools
from synthgen.validators.rules import validate_rules


def run_validators(dataset: Dataset, safety: SafetySettings | None = None) -> ValidationReport:
    """Run every validator. A leak-check hit or any error means the dataset must not be used."""
    report = ValidationReport()
    report.extend("integrity", validate_integrity(dataset))
    report.extend("rules", validate_rules(dataset))
    report.extend("cross-table", validate_cross_table(dataset))
    report.extend("distribution", validate_distributions(dataset))
    safety = safety or safety_for(dataset.config)
    report.extend("leak", validate_leaks(dataset, safety))
    report.extend("pools", validate_pools(dataset, safety))
    return report


__all__ = [
    "Finding",
    "ValidationReport",
    "run_validators",
    "safety_for",
    "validate_cross_table",
    "validate_distributions",
    "validate_integrity",
    "validate_leaks",
    "validate_pools",
    "validate_rules",
]
