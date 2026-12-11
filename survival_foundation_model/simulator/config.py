from dataclasses import dataclass

PREDICTOR_FAMILIES = ("blocks", "graph")
EVENT_FAMILIES = ("weibull", "piecewise", "lognormal_aft")
FOLLOWUP_FAMILIES = ("closure", "dropout")


@dataclass(frozen=True)
class StudyConfig:
    patients: int = 128
    features: int = 12
    query_count: int = 32
    predictors: str = "blocks"
    event: str = "weibull"
    followup: str = "closure"
    signal: str = "moderate"

    def __post_init__(self):
        if not (2 <= self.patients <= 8192 and 4 <= self.features <= 256):
            raise ValueError("patients must be 2-8192 and features 4-256")
        if not 0 < self.query_count < self.patients:
            raise ValueError("context and query must both be nonempty")
        for key, allowed in {
            "predictors": PREDICTOR_FAMILIES,
            "event": EVENT_FAMILIES,
            "followup": FOLLOWUP_FAMILIES,
            "signal": ("null", "weak", "moderate"),
        }.items():
            if getattr(self, key) not in allowed:
                raise ValueError(f"unsupported {key}: {getattr(self, key)}")
