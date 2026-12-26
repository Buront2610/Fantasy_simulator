"""Reuse existing UI templates for the corresponding durable event summaries."""


def event_summaries(text: dict[str, str]) -> dict[str, str]:
    sources = {
        "condition_improved": "condition_improved",
        "recovered_from_injuries": "recovered_from_injuries",
        "population_migrant_arrived": "population_migrant_arrived",
        "population_migrants_arrived": "population_migrants_arrived",
        "adventure_set_out": "summary_adventure_set_out",
        "party_set_out": "summary_party_set_out",
        "rescue_departure": "adventure.rescue_departure",
        "cargo_departure": "cargo.departure",
        "search_departure": "summary_search_departure",
        "search_depleted": "summary_search_depleted",
        "search_preceded": "summary_search_preceded",
        "repair_departure": "repair.departure",
        "study_departure": "study.departure",
    }
    return {f"events.{kind}.summary": text[key] for kind, key in sources.items()}
