"""A public reading can return a lost noun to speech, centuries after it was written."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from ..chronicles.archive import Original
from ..chronicles.comparison import quotation
from ..chronicles.word_routes import Usage
from ..language.lexeme import DeletedRoot
from ..language.loan_history import TEACHING
from .regional import language_at

if TYPE_CHECKING:
    from ..content.setting_bundle_schema import WorldDefinition
    from ..language.grammar import LanguageGrammar
    from ..language.state import LanguageEvolutionRecord
    from ..world_event.models import WorldEventRecord

# A generation has to grow up with a taught term before another teacher can displace it.
GENERATION = 25


@dataclass(frozen=True)
class Lesson:
    publication: str
    root: str
    original: str
    recipient: str
    previous: str
    form: str
    fluency: int
    quoted: bool = False
    site: str = ""

    @property
    def voice(self) -> str:
        return "revive" if self.original == self.form else "teach"

    @property
    def summary(self) -> str:
        return "chronicle.revive_event" if self.original == self.form else "chronicle.lesson_event"

    def bindings(self, speaker: str) -> dict[str, str]:
        names = dict(person=speaker, form=self.form)
        if self.original != self.form:
            names["original"] = self.original
        return names

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if not self.quoted:
            del data["quoted"]
        if not self.site:
            del data["site"]
        return data


def _recent_lesson(
    grammar: LanguageGrammar, cursor: int, year: int, recipient: str, root: str, site: str,
) -> bool:
    for change in reversed(grammar.history.history[:cursor]):
        if year - change.year >= GENERATION:
            break
        if (change.cause_key == TEACHING and change.language_key == recipient
                and change.payload.get("root_key") == root
                and (not site or change.payload.get("taught_at", site) == site)):
            return True
    return False


def propose(
    grammar: LanguageGrammar, original: Original, root: str, recipient: str, year: int,
    cursor: int, publication: str, fluency: int, event_id: str = "", *, quoted: bool = False,
    usage: Usage | None = None, site: str = "",
) -> tuple[Lesson, LanguageEvolutionRecord] | None:
    entry = grammar.lexicon.roots.get(root)
    if not entry or entry.part_of_speech != "noun" or not 35 <= fluency <= 100:
        return None
    if not usage or not usage.definition.regional_annals:
        site = ""
    if _recent_lesson(grammar, cursor, year, recipient, root, site):
        return None
    limits = usage.limits(grammar, recipient, site, {root}, cursor) if usage and site else ()
    try:
        previous = grammar.retaining(limits).lexeme(recipient, root, cursor=cursor).surface
    except DeletedRoot:
        previous = ""
    donor, written = original.tablet.language_key, original.tablet.cursor
    if quoted:
        quote = quotation(grammar, original, root)
        if not quote:
            return None
        donor, written = quote.word.language_key, quote.cursor
    loan = grammar.borrowing(recipient, root, source_language=donor, source_root=root,
                             cursor=cursor, source_cursor=written, year=year,
                             source_limit=None if quoted else dict(original.tablet.retained).get(root),
                             cause_key=TEACHING, cause_event_id=event_id)
    form = loan.payload["form"]
    if form == previous:
        return None
    if site:
        loan.payload["taught_at"] = site
        if limits:
            loan.payload["previous_limit"] = str(dict(limits)[root])
    lesson = Lesson(publication, root, loan.payload["source_form"], recipient, previous, form, fluency, quoted, site)
    return lesson, loan


def _source(
    events: dict[str, WorldEventRecord], event: WorldEventRecord, data: dict[str, Any],
) -> Original:
    publication = events.get(data["publication"])
    if (not publication or publication.absolute_day > event.absolute_day
            or event.cause_event_ids[:1] != [publication.record_id]):
        raise ValueError("Missing teaching publication")
    note = publication.render_params.get("chronicle")
    if (not isinstance(note, dict) or note.get("action") != "study" or note.get("published") is not True
            or not isinstance(note.get("words"), dict) or not isinstance(note.get("source_id"), str)
            or data["root"] not in note["words"] or type(data.get("quoted", False)) is not bool):
        raise ValueError("A lesson requires a translated word")
    source = events.get(note["source_id"])
    if source:
        for tablet in source.tablets:
            if tablet.site_id == note.get("site_id") and tablet.seal == note.get("seal"):
                return Original(source, tablet)
    raise ValueError("Missing tablet for a lesson")


def _verify(
    usage: Usage, grammar: LanguageGrammar, events: dict[str, WorldEventRecord],
    event: WorldEventRecord, index: int, change: LanguageEvolutionRecord,
) -> None:
    definition = usage.definition
    data = event.render_params.get("lesson")
    site = definition.site_seed_by_id(event.location_id or "")
    if (not isinstance(data, dict) or not isinstance(data.get("root"), str)
            or not isinstance(data.get("publication"), str) or type(data.get("fluency")) is not int
            or not event.primary_actor_id or event.secondary_actor_ids or not site or not site.language_key
            or event.visibility != "public" or len(event.tablets) != 1 or event.year != change.year
            or not isinstance(event.render_params.get("name"), str)):
        raise ValueError("Invalid teaching event")
    original = _source(events, event, data)
    target = language_at(definition, grammar.history.history, site.location_id, cursor=index)
    result = propose(grammar, original, data["root"], target, event.year, index,
                     data["publication"], data["fluency"], event.record_id, quoted=data.get("quoted", False),
                     usage=usage, site=site.location_id if "taught_at" in change.payload else "")
    if not result or result[0].to_dict() != data or result[1] != change:
        raise ValueError("The teaching does not match the attested word or its adaptation")
    _verify_inscription(event, result[0], grammar, index)


def _verify_inscription(
    event: WorldEventRecord, lesson: Lesson, grammar: LanguageGrammar, index: int,
) -> None:
    copy, = event.tablets
    names = lesson.bindings(event.render_params["name"])
    # Stage cursors include only the lineage of this language. Other languages can change in between.
    if (copy.language_key != lesson.recipient or copy.cursor > index
            or copy.site_id != event.location_id or copy.frame_key != "annals_" + lesson.voice
            or dict(copy.names) != names or event.summary_key != lesson.summary
            or copy.stage_id != grammar.history.stage(lesson.recipient, cursor=index).stage_id):
        raise ValueError("The teaching tablet does not match the lesson")


def validate_lessons(
    definition: WorldDefinition, grammar: LanguageGrammar | None, records: list[WorldEventRecord],
) -> None:
    lessons = {e.record_id: e for e in records if e.kind == TEACHING}
    changes = [(i, c) for i, c in enumerate(grammar.history.history) if c.cause_key == TEACHING] if grammar else []
    if len(lessons) != len(changes):
        raise ValueError("Unpaired teaching and word change")
    if not grammar or not lessons:
        return
    events = {e.record_id: e for e in records}
    usage = Usage(definition, grammar.history.history)
    pending = iter(changes)
    for event in records:
        if event.kind == TEACHING:
            index, change = next(pending)
            if event.record_id != change.cause_event_id:
                raise ValueError("Unmatched teaching")
            _verify(usage, grammar, events, event, index, change)
        usage.observe(event)
