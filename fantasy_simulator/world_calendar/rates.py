"""How much of an annual chance applies to a fraction of the year."""


def annual_probability_to_fraction(annual_probability: float, year_fraction: float) -> float:
    """Convert an annual probability into the equivalent probability for a sub-period."""
    annual_probability = max(0.0, min(1.0, annual_probability))
    year_fraction = max(0.0, year_fraction)
    if annual_probability <= 0.0 or year_fraction <= 0.0:
        return 0.0
    if annual_probability >= 1.0:
        return 1.0
    return 1.0 - ((1.0 - annual_probability) ** year_fraction)
