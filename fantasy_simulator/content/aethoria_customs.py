"""Authored starting communities for the standard Aethoria campaign."""

from ..i18n import tr_for_locale
from ..language.definitions import SemanticRootDefinition
from ..language.innovation_rules import LanguageInnovation
from .cultures import CultureRule


# Four founding houses have no initially controlled site. Their records stay
# at the traditional meeting place, even if another polity later occupies it.
TRADITIONAL_SEATS = {
    "skyveil_ley_monks": "loc_skyveil_monastery",
    "ironvein_delvers_compact": "loc_ironvein_mine",
    "thornwood_circle": "loc_thornwood",
    "sandstone_frontier_clans": "loc_sandstone_outpost",
}


_HOMES = {
    "aethic_heartlanders": (
        "loc_stormwatch_keep", "loc_eastwatch_tower", "loc_aethoria_capital", "loc_hearthglow_town",
    ),
    "aethic_lowlanders": ("loc_silverbrook", "loc_millhaven", "loc_dusty_crossroads"),
    "high_quenic_courts": ("loc_skyveil_monastery", "loc_elderroot_forest"),
    "thornwood_sindral_circles": ("loc_thornwood", "loc_ashenvale", "loc_the_verdant_vale"),
    "northern_khazic_holds": ("loc_frostpeak_summit", "loc_the_grey_pass", "loc_ironvein_mine"),
    "frontier_steppe_clans": (
        "loc_goblin_warrens", "loc_mirefen_swamp", "loc_sunbaked_plains", "loc_sandstone_outpost",
    ),
    "dragonbone_reaches": ("loc_dragonbone_ridge", "loc_sunken_ruins", "loc_obsidian_crater"),
    "dawnport_and_saltmarsh_mariners": ("loc_dawnport", "loc_saltmarsh"),
    "coral_cove_sea_mages": ("loc_coral_cove",),
}


def campaign_customs() -> list[CultureRule]:
    """New residents use a local custom. A move alone never changes membership."""
    excluded = ("lineal", "siblings", "avuncular", "first_cousins")
    return [CultureRule(key, homes, excluded_relations=excluded, friendly_sparring=True)
            for key, homes in _HOMES.items()]


def campaign_vocabulary() -> list[SemanticRootDefinition]:
    """Goods and measures used in new campaigns. Imported root inventories stay intact."""
    words = []
    for root, part in (("remedy", "noun"), ("with_tool", "particle")):
        gloss = "medicine.word." + root
        words.append(SemanticRootDefinition(
            root, root, tr_for_locale("en", gloss), tr_for_locale("ja", gloss), part_of_speech=part,
        ))
    words.append(SemanticRootDefinition(
        "load", "load", tr_for_locale("en", "chronicle.load"), tr_for_locale("ja", "chronicle.load"),
    ))
    return words


def campaign_innovations() -> list[LanguageInnovation]:
    """The common-language market keeps a record of traders and changes of era."""
    return [
        LanguageInnovation("migrant_speech", "borrowing", 25, {"root_key": "traveller"}),
        LanguageInnovation("adventure_medicine_given", "borrowing", 25, {"root_key": "remedy"}),
        LanguageInnovation("route_reopened", "borrowing", 75, {"root_key": "salt"}, "aethic_common"),
        LanguageInnovation("route_blocked", "morphology", 100, {"morpheme_key": "PL"}),
        LanguageInnovation("era_shifted", "lexical", 100,
                           {"root_key": "market", "modifier": "merchant", "head": "hall"}, "aethic_common"),
    ]
