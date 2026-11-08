"""QA findings log and the gate that makes the pipeline fail loudly.

Every finding has
  severity: "hard"    - would put a wrong or invalid object into the model if passed through;
            "warning" - plausible but suspicious, kept and flagged for review;
            "note"    - a normalisation that changes representation, not content (e.g. ring orientation).
  action:   "quarantined" (left out of the model), "fixed" (replaced by a documented fallback),
            "normalised", or "flagged".
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field


class QAError(RuntimeError):
    """Raised when hard errors remain that the pipeline must not paper over."""


@dataclass
class Finding:
    check: str
    severity: str
    action: str
    object_id: str
    detail: str = ""


@dataclass
class QALog:
    findings: list = field(default_factory=list)

    def add(self, check, severity, action, object_id, detail=""):
        assert severity in ("hard", "warning", "note"), severity
        assert action in ("quarantined", "fixed", "normalised", "flagged"), action
        self.findings.append(Finding(check, severity, action, object_id, str(detail)))

    def count(self, severity=None, action=None, check=None) -> int:
        return sum(
            1 for f in self.findings
            if (severity is None or f.severity == severity)
            and (action is None or f.action == action)
            and (check is None or f.check == check)
        )

    def quarantined_ids(self) -> set:
        return {f.object_id for f in self.findings if f.action == "quarantined"}

    def summary(self) -> dict:
        by = defaultdict(Counter)
        for f in self.findings:
            by[(f.check, f.severity, f.action)]["n"] += 1
        rows = [{"check": c, "severity": s, "action": a, "count": v["n"]} for (c, s, a), v in by.items()]
        rows.sort(key=lambda r: ({"hard": 0, "warning": 1, "note": 2}[r["severity"]], r["check"], r["action"]))
        hard = [f for f in self.findings if f.severity == "hard"]
        return {
            "hard_found": len(hard),
            "hard_fixed": sum(1 for f in hard if f.action == "fixed"),
            "hard_quarantined": sum(1 for f in hard if f.action == "quarantined"),
            "warnings": self.count(severity="warning"),
            "notes": self.count(severity="note"),
            "by_check": rows,
        }


def gate_quarantine(n_quarantined: int, n_candidates: int, max_fraction: float):
    """Abort when too many input buildings had to be left out: that signals a broken input, not a few bad objects."""
    if n_candidates == 0:
        raise QAError("no candidate buildings in the area")
    frac = n_quarantined / n_candidates
    if frac > max_fraction:
        raise QAError(f"{n_quarantined} of {n_candidates} buildings quarantined ({frac:.1%}) exceeds the "
                      f"configured maximum of {max_fraction:.1%}")
    return frac


def gate_invariants(failures: dict):
    """Abort if any output invariant failed. `failures` maps invariant name -> list of object ids."""
    bad = {k: v for k, v in failures.items() if v}
    if bad:
        detail = "; ".join(f"{k}: {len(v)} (e.g. {', '.join(map(str, v[:3]))})" for k, v in sorted(bad.items()))
        raise QAError(f"output invariants failed - {detail}")
