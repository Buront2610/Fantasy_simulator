"""Localized, bounded views of the parentage projection."""

from __future__ import annotations

from itertools import groupby
from typing import TYPE_CHECKING

from ..character_model.culture import MarriageCustoms
from ..character_model.kinship import KinshipIndex, Lineage, build_kinship_index, spouse_status
from ..i18n import tr

if TYPE_CHECKING:
    from ..character import Character
    from ..world import World


PERSON_PREVIEW_LIMIT = 24
SHARED_PREVIEW_LIMIT = 6
PATH_PREVIEW_LIMIT = 2


def member_label(index: KinshipIndex, char_id: str) -> str:
    person = index.members.get(char_id)
    if person is None:
        return tr("kinship.missing_person", id=char_id)
    return person.name if person.alive else tr("kinship.deceased_person", name=person.name)


def profile_family_lines(world: World, character: Character) -> list[str]:
    index = build_kinship_index(world)
    char_id = character.char_id
    result: list[str] = []
    if character.spouse_id:
        status = spouse_status(character, world.get_character_by_id(character.spouse_id))
        label = {
            "current": "roster_profile_spouse",
            "past": "roster_profile_past_spouse",
            "unverified": "roster_profile_unverified_spouse",
        }[status]
        result.append(tr(label, name=member_label(index, character.spouse_id)))
    for people, key in (
        (index.parents.get(char_id, ()), "roster_profile_parents"),
        (index.children.get(char_id, ()), "roster_profile_children"),
    ):
        if people:
            result.append(tr(key, names=", ".join(sorted(member_label(index, person) for person in people))))
    if not result:
        result.append(tr("roster_profile_no_family"))
    if character.culture_key:
        labels = {e.key: e.display_name for e in world._setting_bundle.world_definition.culture_entries()}
        result.append(tr("kinship.culture", culture=labels[character.culture_key]))
    return result


def custom_lines(world: World, index: KinshipIndex, first_id: str, second_id: str) -> list[str]:
    first, second = world.get_character_by_id(first_id), world.get_character_by_id(second_id)
    if not first or not second:
        return []
    restrictions = MarriageCustoms(world, index).restrictions(first, second)
    if not restrictions:
        return []
    labels = {e.key: e.display_name for e in world._setting_bundle.world_definition.culture_entries()}
    return [tr("kinship.custom", culture=labels[key], reason=tr(f"kinship.custom.{reason}"))
            for key, reason in restrictions]


def lineage_lines(index: KinshipIndex, char_id: str) -> list[str]:
    ancestors, descendants = index.ancestors(char_id), index.descendants(char_id)
    lines = [
        tr("kinship.evidence_note"),
        *_generation_lines(index, ancestors, "kinship.ancestors"),
        *_generation_lines(index, descendants, "kinship.descendants"),
    ]
    parents = index.parents.get(char_id, ())
    if len(parents) < 2:
        lines.append(tr("kinship.parents_incomplete", count=len(parents)))
    return [*lines, *_caveats(index, ancestors, descendants)]


def comparison_lines(index: KinshipIndex, first_id: str, second_id: str) -> list[str]:
    comparison = index.compare(first_id, second_id)
    first, second = comparison.first, comparison.second
    lines: list[str] = []
    if comparison.lineal_relation:
        # Each witness is oriented from the descendant up to the ancestor.
        lineage, root = (first, second_id) if comparison.lineal_relation == "ancestor" else (second, first_id)
        key = f"kinship.lineal_{comparison.lineal_relation}"
        lines.append(tr(key, first=member_label(index, first_id), second=member_label(index, second_id),
                        generation=lineage.generations[root]))
        lines.extend(_path_lines(index, lineage, root))
    if comparison.shared_ancestors:
        lines.append(tr("kinship.shared_heading"))
        for ancestor in comparison.shared_ancestors[:SHARED_PREVIEW_LIMIT]:
            common = ancestor.ancestor_id
            lines.append(tr("kinship.shared_ancestor", name=member_label(index, common),
                            first=ancestor.first_generations, second=ancestor.second_generations))
            lines.extend(_path_lines(index, first, common))
            lines.extend(_path_lines(index, second, common))
        if len(comparison.shared_ancestors) > SHARED_PREVIEW_LIMIT:
            lines.append(tr("kinship.limit", count=len(comparison.shared_ancestors) - SHARED_PREVIEW_LIMIT))
    if not lines:
        lines.append(tr("kinship.not_established"))
    if comparison.unresolved_shared_ids:
        lines.append(tr("kinship.shared_missing"))
    return [*lines, *_caveats(index, first, second), tr("kinship.evidence_note")]


def _generation_lines(index: KinshipIndex, lineage: Lineage, heading_key: str) -> list[str]:
    ordered = sorted(lineage.generations, key=lambda key: (lineage.generations[key], member_label(index, key), key))
    lines = [tr(heading_key)]
    if not ordered:
        return [*lines, tr("kinship.none_recorded")]
    for generation, group in groupby(ordered[:PERSON_PREVIEW_LIMIT], key=lineage.generations.__getitem__):
        lines.append(tr("kinship.generation", generation=generation,
                        names=", ".join(member_label(index, char_id) for char_id in group)))
    if len(ordered) > PERSON_PREVIEW_LIMIT:
        lines.append(tr("kinship.limit", count=len(ordered) - PERSON_PREVIEW_LIMIT))
    return lines


def _path_lines(index: KinshipIndex, lineage: Lineage, endpoint: str) -> list[str]:
    rows = []
    for path in lineage.paths_to(endpoint, limit=PATH_PREVIEW_LIMIT):
        pieces = [member_label(index, path[0])]
        for child, parent in zip(path, path[1:]):
            sources = index.evidence[child, parent]
            labels = []
            if any(source.kind == "birth" for source in sources):
                labels.append(tr("kinship.source_birth"))
            if any(source.kind != "birth" for source in sources):
                labels.append(tr("kinship.source_tag"))
            pieces.extend((f" [{', '.join(labels)}] → ", member_label(index, parent)))
        rows.append(tr("kinship.path", path="".join(pieces)))
    remaining = lineage.shortest_path_counts[endpoint] - len(rows)
    if remaining > 0:
        rows.append(tr("kinship.more_paths", count=remaining))
    return rows


def _caveats(index: KinshipIndex, *branches: Lineage) -> list[str]:
    involved: set[str] = set()
    for lineage in branches:
        involved.add(lineage.start_id)
        involved.update(lineage.generations)
    kinds = {issue.kind for issue in index.issues if involved.intersection(issue.person_ids)}
    rows = [tr("kinship.infer_missing")] if any(branch.missing_ids for branch in branches) else []
    return [*rows, *(tr(f"kinship.{kind if kind != 'incomplete_record' else 'bad_record'}") for kind in sorted(kinds))]
