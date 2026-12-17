"""Read directional parentage from retained records; never infer it from social ties."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, TypeGuard

if TYPE_CHECKING:
    from ..character import Character
    from ..world import World
    from ..world_event.models import WorldEventRecord


ParentageKey = tuple[str, str]  # (child ID, parent ID)


@dataclass(frozen=True, order=True)
class ParentageSource:
    kind: Literal["birth", "parent_tag", "child_tag"]
    source_id: str  # birth record ID or the owner character ID of the tag
    attached_event_ids: tuple[str, ...] = ()


@dataclass(frozen=True, order=True)
class ParentageIssue:
    kind: Literal["incomplete_record", "conflict", "cycle"]
    person_ids: tuple[str, ...]


@dataclass
class _Claims:
    sources: dict[ParentageKey, set[ParentageSource]] = field(default_factory=lambda: defaultdict(set))
    complete_births: dict[str, set[frozenset[str]]] = field(default_factory=lambda: defaultdict(set))
    issues: set[ParentageIssue] = field(default_factory=set)

    def add(self, child: str, parent: str, source: ParentageSource) -> None:
        if child == parent:
            self.issues.add(ParentageIssue("cycle", (child,)))
        else:
            self.sources[child, parent].add(source)


def collect_parentage(
    world: World,
) -> tuple[dict[ParentageKey, tuple[ParentageSource, ...]], tuple[ParentageIssue, ...]]:
    claims = _Claims()
    for character in world.characters:
        _add_directional_tags(character, claims)
    for record in world.event_records:
        if record.kind == "birth":
            _add_birth(record, claims)
    selected = _reconcile_claims(claims)
    cyclic = _cyclic_links(selected)
    for child, parent in cyclic:
        claims.issues.add(ParentageIssue("cycle", tuple(sorted((child, parent)))))
    return {key: selected[key] for key in sorted(selected.keys() - cyclic)}, tuple(sorted(claims.issues))


def _is_id(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _known_ids(raw: object) -> frozenset[str]:
    if not isinstance(raw, list):
        return frozenset()
    return frozenset(value for value in raw if _is_id(value))


def _add_directional_tags(character: Character, claims: _Claims) -> None:
    for target, tags in character.relation_tags.items():
        if not _is_id(target):
            continue
        for tag, child, parent in (
            ("parent", character.char_id, target),
            ("child", target, character.char_id),
        ):
            if tag in tags:
                sources = _known_ids(character.relation_tag_sources.get(f"{target}:{tag}", []))
                kind: Literal["parent_tag", "child_tag"] = "parent_tag" if tag == "parent" else "child_tag"
                claims.add(child, parent, ParentageSource(kind, character.char_id, tuple(sorted(sources))))


def _add_birth(record: WorldEventRecord, claims: _Claims) -> None:
    params = record.render_params
    child = params.get("child_id", record.primary_actor_id)
    primary = record.primary_actor_id
    if not _is_id(child):
        if primary and _is_id(primary):
            claims.issues.add(ParentageIssue("incomplete_record", (primary,)))
        return
    if primary and primary != child:
        claims.issues.add(ParentageIssue("conflict", tuple(sorted({child, primary}))))
        return
    parents, issue = _birth_parent_ids(record)
    if issue is not None:
        claims.issues.add(ParentageIssue(issue, tuple(sorted({child, *parents}))))
    source = ParentageSource("birth", record.record_id)
    for parent in parents:
        claims.add(child, parent, source)
    if len(parents) == 2 and child not in parents and issue is None:
        claims.complete_births[child].add(parents)


def _birth_parent_ids(
    record: WorldEventRecord,
) -> tuple[frozenset[str], Literal["incomplete_record", "conflict"] | None]:
    # A legacy birth has a dedicated actor order: child first, at most two parents second.
    # If the named field exists, its gaps are not filled from a weaker representation.
    secondary = _known_ids(record.secondary_actor_ids)
    if "parent_ids" not in record.render_params:
        return _parse_parent_ids(record.secondary_actor_ids)
    parents, issue = _parse_parent_ids(record.render_params["parent_ids"])
    if parents and secondary and not (parents <= secondary or secondary <= parents):
        return parents & secondary, "conflict"
    return parents, issue


def _parse_parent_ids(raw: object) -> tuple[frozenset[str], Literal["incomplete_record", "conflict"] | None]:
    parents = _known_ids(raw)
    if len(parents) > 2:
        return frozenset(), "conflict"
    return parents, None if isinstance(raw, list) and len(raw) == len(parents) == 2 else "incomplete_record"


def _reconcile_claims(claims: _Claims) -> dict[ParentageKey, tuple[ParentageSource, ...]]:
    candidates: dict[str, set[str]] = defaultdict(set)
    for child, parent in claims.sources:
        candidates[child].add(parent)
    resolved = {}
    for child, parents in candidates.items():
        births = claims.complete_births.get(child)
        if births:
            allowed = set.intersection(*(set(birth) for birth in births))
        else:
            allowed = parents if len(parents) <= 2 else set()
        if parents - allowed:
            claims.issues.add(ParentageIssue("conflict", tuple(sorted({child, *(parents - allowed)}))))
        for parent in allowed:
            resolved[child, parent] = tuple(sorted(claims.sources[child, parent]))
    return resolved


def _cyclic_links(links: dict[ParentageKey, tuple[ParentageSource, ...]]) -> set[ParentageKey]:
    """Exclude only edges within a cycle, not unrelated valid branches into or out of it."""
    up: dict[str, list[str]] = defaultdict(list)
    down: dict[str, list[str]] = defaultdict(list)
    for child, parent in links:
        up[child].append(parent)
        down[parent].append(child)
    components: dict[str, str] = {}
    for root in reversed(_finish_order(up, up.keys() | down.keys())):
        if root in components:
            continue
        components[root] = root
        stack = [root]
        while stack:
            for neighbor in down.get(stack.pop(), ()):
                if neighbor not in components:
                    components[neighbor] = root
                    stack.append(neighbor)
    return {(child, parent) for child, parent in links if components[child] == components[parent]}


def _finish_order(adjacency: dict[str, list[str]], nodes: set[str]) -> list[str]:
    """Iterative DFS postorder, safe even for a long chain in an old save."""
    seen: set[str] = set()
    finished: list[str] = []
    for root in nodes:
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(adjacency.get(root, ())))]
        while stack:
            node, neighbors = stack[-1]
            neighbor = next(neighbors, None)
            if neighbor is None:
                finished.append(node)
                stack.pop()
            elif neighbor not in seen:
                seen.add(neighbor)
                stack.append((neighbor, iter(adjacency.get(neighbor, ()))))
    return finished
