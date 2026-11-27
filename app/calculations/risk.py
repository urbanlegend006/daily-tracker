"""Risk scoring: probability (1-5) x impact (1-5) mapped to configurable severity bands."""


def risk_score(probability: int, impact: int) -> int:
    if not (1 <= probability <= 5 and 1 <= impact <= 5):
        raise ValueError("Probability and impact must be between 1 and 5.")
    return probability * impact


def risk_severity(score: int, *, low_max: int = 4, medium_max: int = 9, high_max: int = 14) -> str:
    if not 1 <= score <= 25:
        raise ValueError("Risk score must be between 1 and 25.")
    if score <= low_max:
        return "low"
    if score <= medium_max:
        return "medium"
    if score <= high_max:
        return "high"
    return "critical"


def risk_matrix(*, low_max: int = 4, medium_max: int = 9, high_max: int = 14) -> list[list[str]]:
    """Rows from probability 5 down to 1; columns impact 1..5; each cell is the severity."""
    return [
        [
            risk_severity(
                probability * impact, low_max=low_max, medium_max=medium_max, high_max=high_max
            )
            for impact in range(1, 6)
        ]
        for probability in range(5, 0, -1)
    ]
