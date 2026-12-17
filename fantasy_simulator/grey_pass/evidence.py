"""Texts, claims and interpretations. None of these functions can change a road."""

from dataclasses import replace

from ..assets.ledger import AssetLedger
from ..assets.models import AssetRef
from ..character import Character
from ..content.setting_bundle import WorldDefinition
from ..language.khazic import pass_grammar
from .model import ABBEY, COPY, PASS, REGISTER, STONE, TOLL, YEAR, GreyPass, Lesson, Reading, Source, Texts


def compose(definition: WorldDefinition) -> Texts:
    grammar = pass_grammar(definition, base_year=100)
    return Texts(
        grammar.utterance("khazic", "gate_closed", year=100),
        grammar.utterance("khazic_valley", "toll_paid", year=300),
        grammar.lexeme("khazic_valley", "gate", year=300).surface,
        grammar.inflect("khazic_valley", "gate", ("ACC",), year=300).surface,
        grammar.lexeme("khazic_ridge", "gate", year=300).surface,
        grammar.lexeme("khazic_valley", "toll_gate", year=300).surface,
    )


def residents() -> dict[str, Character]:
    # Story roles double as stable IDs. Geography and language skill are distinct.
    cast = [
        ("clerk", "Vera", 42, "female", "Merchant", TOLL, 55),
        ("elder", "Nara", 72, "female", "Ranger", PASS, 40),
        ("scholar", "Ira", 63, "male", "Mage", PASS, 95),
        ("pupil", "Fia", 18, "female", "Mage", PASS, 25),
        ("scout", "Lio", 26, "male", "Ranger", PASS, 25),
        ("owner", "Daro", 44, "male", "Merchant", TOLL, 30),
        ("carrier", "Garin", 33, "male", "Warrior", TOLL, 40),
        ("merchant", "Sela", 36, "female", "Merchant", PASS, 40),
        ("medic", "Mira", 34, "female", "Healer", PASS, 40),
        ("patient", "Neri", 29, "female", "Ranger", ABBEY, 35),
    ]
    return {
        key: Character(name, age, gender, "Human", job, char_id=key, location_id=site,
                       residence_location_id=site, known_languages={"khazic": skill})
        for key, name, age, gender, job, site, skill in cast
    }


def inscribe(ledger: AssetLedger, texts: Texts) -> None:
    for site_id in (PASS, ABBEY, TOLL):
        ledger.seed_site(site_id)
    # The damaged copy is missing the first word, not a fresh generation in year 280.
    copy = "… " + " ".join(token.surface for token in texts.stone.tokens[1:])
    for asset_id, year, material, source, inscription in (
        (STONE, 100, "stone", texts.stone, texts.stone.surface),
        (COPY, 280, "vellum", texts.stone, copy),
        (REGISTER, 300, "paper", texts.register, texts.register.surface),
    ):
        ledger.artifacts[asset_id] = replace(
            ledger.artifacts[asset_id], creation_year=year, material=material,
            inscription=inscription, inscription_language=source.language_key, inscription_stage=source.stage_id,
        )
    for artifact_id, who in ((COPY, "scholar"), (REGISTER, "clerk")):
        reader = AssetRef("character", who)
        ledger.move_artifact(artifact_id, reader, reader, operation_id=f"found:{who}", tick=0, reason="discovered")


def can_read(state: GreyPass) -> bool:
    item = state.assets.artifacts[COPY]
    reader = state.people["scholar"]
    pupil = state.people["pupil"]
    return (reader.alive and pupil.alive and reader.location_id == pupil.location_id == PASS
            and item.custodian == AssetRef("character", reader.char_id)
            and reader.known_languages.get(item.inscription_language or "", 0) >= 80)


def investigate(state: GreyPass, task: str) -> None:
    if task == "elder":
        reading = Reading(YEAR, "elder", COPY, "ridge", PASS, "hearsay")
    elif task == "study":
        # The words alone don't locate a gate. The old margin sign suggests a survey site.
        reading = Reading(YEAR, "scholar", COPY, "past", PASS, "possible")
    else:
        site = AssetRef("site", PASS)
        state.assets.move_artifact(STONE, site, site, operation_id="stone:found", tick=state.day, reason="discovered")
        state.sources[STONE] = Source(STONE, 100, YEAR, "closure", attested_site=PASS)
        reading = Reading(YEAR, "scholar", STONE, "rubbing", PASS, "located")
    state.readings.append(reading)
    state.note(task, f"start.{task}", operations=("stone:found",) if task == "rub" else ())
    if reading.reader == "scholar" and (not state.lesson or task == "rub"):
        pupil = state.people["pupil"]
        state.lesson = Lesson("scholar", "pupil", reading, state.day)
        pupil.known_languages["khazic"] = 80 if task == "rub" else 60
        pupil.add_relation_tag("scholar", "mentor", task)


def inherit(state: GreyPass) -> None:
    for person in state.people.values():
        if person.alive:
            person.age += 30
    state.people["scholar"].alive = state.people["elder"].alive = False
    # The copy survives in both branches. Only the apprentice preserves the analysis.
    holder = AssetRef("character", "pupil") if state.lesson else AssetRef("site", PASS)
    state.assets.move_artifact(COPY, holder, holder, operation_id="copy:legacy", tick=state.day + 30 * 360,
                               reason="transferred")
    if state.lesson:
        state.readings.append(replace(state.lesson.reading, reader="pupil", year=YEAR + 30))
        state.note("succession", "decade", "rub" if STONE in state.sources else "study",
                   year=YEAR + 30, reason="school", operations=("copy:legacy",))
    else:
        state.note("succession", "decade", year=YEAR + 30, reason="lost_school", operations=("copy:legacy",))
