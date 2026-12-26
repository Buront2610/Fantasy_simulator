"""Read-only ancestor, descendant and shared-ancestor queries by character ID."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, Mapping

from .kinship_evidence import ParentageIssue, ParentageKey, ParentageSource, collect_parentage

if TYPE_CHECKING:
    from ..character import Character
    from ..world import World


SpouseStatus = Literal["current", "past", "unverified"]


def spouse_status(actor: Character, partner: Character | None) -> SpouseStatus:
    """The survivor loses their pointer at death. The deceased keeps a historical reference."""
    if partner is None or actor.char_id == partner.char_id or actor.spouse_id != partner.char_id:
        return "unverified"
    if not actor.alive or not partner.alive:
        return "past"
    if partner.spouse_id != actor.char_id:
        return "unverified"
    return "current"


@dataclass(frozen=True)
class KinshipMember:
    name: str
    alive: bool


@dataclass(frozen=True)
class Lineage:
    start_id: str
    generations: Mapping[str, int]
    predecessors: Mapping[str, tuple[str, ...]]
    shortest_path_counts: Mapping[str, int]
    missing_ids: tuple[str, ...]

    def paths_to(self, target_id: str, *, limit: int = 3) -> tuple[tuple[str, ...], ...]:
        """Return at most limit shortest witness paths in stable ID order."""
        if target_id not in self.generations or limit < 1:
            return ()
        results: list[tuple[str, ...]] = []
        reverse_path = [target_id]
        stack = [iter(self.predecessors[target_id])]
        while stack and len(results) < limit:
            if reverse_path[-1] == self.start_id:
                results.append(tuple(reversed(reverse_path)))
            else:
                predecessor = next(stack[-1], None)
                if predecessor is not None:
                    reverse_path.append(predecessor)
                    stack.append(iter(self.predecessors.get(predecessor, ())))
                    continue
            reverse_path.pop()
            stack.pop()
        return tuple(results)


@dataclass(frozen=True)
class SharedAncestor:
    ancestor_id: str
    first_generations: int
    second_generations: int


@dataclass(frozen=True)
class KinshipComparison:
    first: Lineage
    second: Lineage
    lineal_relation: Literal["ancestor", "descendant"] | None  # second relative to first
    shared_ancestors: tuple[SharedAncestor, ...]
    unresolved_shared_ids: tuple[str, ...]


@dataclass(frozen=True)
class KinshipIndex:
    members: Mapping[str, KinshipMember]
    parents: Mapping[str, tuple[str, ...]]
    children: Mapping[str, tuple[str, ...]]
    evidence: Mapping[ParentageKey, tuple[ParentageSource, ...]]
    issues: tuple[ParentageIssue, ...]

    def ancestors(self, char_id: str) -> Lineage:
        return _traverse(self.members, self.parents, char_id)

    def descendants(self, char_id: str) -> Lineage:
        return _traverse(self.members, self.children, char_id)

    def compare(self, first_id: str, second_id: str) -> KinshipComparison:
        if first_id == second_id:
            raise ValueError("Kinship comparison requires two different character IDs.")
        first, second = self.ancestors(first_id), self.ancestors(second_id)
        common = first.generations.keys() & second.generations.keys()
        shared_ancestors = tuple(sorted(
            (SharedAncestor(key, first.generations[key], second.generations[key])
             for key in common & self.members.keys()),
            key=lambda item: (item.first_generations + item.second_generations,
                              max(item.first_generations, item.second_generations), item.ancestor_id),
        ))
        direct: Literal["ancestor", "descendant"] | None = None
        if second_id in first.generations:
            direct = "ancestor"
        elif first_id in second.generations:
            direct = "descendant"
        return KinshipComparison(first, second, direct, shared_ancestors, tuple(sorted(common - self.members.keys())))


def build_kinship_index(world: World) -> KinshipIndex:
    """Project existing evidence. No RNG, caching on the world, or save changes."""
    members = {character.char_id: KinshipMember(character.name, character.alive) for character in world.characters}
    evidence, issues = collect_parentage(world)
    parents: dict[str, list[str]] = defaultdict(list)
    children: dict[str, list[str]] = defaultdict(list)
    for child, parent in evidence:
        parents[child].append(parent)
        children[parent].append(child)
    return KinshipIndex(
        MappingProxyType(members), _freeze_links(parents), _freeze_links(children),
        MappingProxyType(evidence), issues,
    )


def _freeze_links(links: Mapping[str, list[str]]) -> Mapping[str, tuple[str, ...]]:
    return MappingProxyType({key: tuple(sorted(values)) for key, values in links.items()})


def _traverse(
    members: Mapping[str, KinshipMember],
    adjacency: Mapping[str, tuple[str, ...]],
    start: str,
) -> Lineage:
    if start not in members:
        raise KeyError(start)
    depth = {start: 0}
    predecessors: dict[str, list[str]] = defaultdict(list)
    counts = {start: 1}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        if current not in members:
            continue  # a dangling reference is evidence of a gap, not a traversable person
        next_depth = depth[current] + 1
        for neighbor in adjacency.get(current, ()):
            if neighbor not in depth:
                depth[neighbor] = next_depth
                counts[neighbor] = 0
                queue.append(neighbor)
            if depth[neighbor] == next_depth:
                predecessors[neighbor].append(current)
                counts[neighbor] += counts[current]
    del depth[start]
    del counts[start]
    return Lineage(
        start, MappingProxyType(depth), _freeze_links(predecessors),
        MappingProxyType(counts), tuple(sorted(depth.keys() - members.keys())),
    )
