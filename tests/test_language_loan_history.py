"""A similarly spelled replacement is insufficient evidence that an old word survives."""

import pytest

from fantasy_simulator.language.grammar import LanguageGrammar
from fantasy_simulator.language.loan_history import loan_at, transmission
from fantasy_simulator.language.state import LanguageEvolutionRecord as Change
from fantasy_simulator.world import World


def _word(key, form):
    return Change(1000, key, kind="lexical", payload={"root_key": "gate", "form": form})


def _borrow(definition, history, target, source):
    loan = LanguageGrammar(definition, history).borrowing(
        target, "gate", source_language=source, source_root="gate", year=1000,
    )
    history.append(loan)
    return loan.payload["form"]


@pytest.mark.parametrize("replace_donor", [True, False])
@pytest.mark.parametrize("replace_recipient", [True, False])
def test_identical_replacements_end_the_connection_on_either_side(replace_donor, replace_recipient):
    definition = World().setting_bundle.world_definition
    history = [_word("khazic", "bar")]
    first = _borrow(definition, history, "sindral", "khazic")
    if replace_donor:
        history.append(_word("khazic", "bar"))
    if replace_recipient:
        history.append(_word("sindral", first))
    history.append(Change(1000, "khazic", "b", "p"))
    _borrow(definition, history, "khazic", "quenic")
    grammar = LanguageGrammar(definition, history)
    old, new = loan_at(grammar, 2), loan_at(grammar, len(history))
    assert old.source.surface == "bar" and new.previous.surface == "par"
    assert old.carries(new.previous) is (not replace_donor)
    assert old.surviving_form(grammar, 999) is None
    assert old.surviving_form(grammar, 1000) == (None if replace_recipient else first)


def test_a_relay_keeps_earlier_forms_but_not_a_homograph_or_a_future_loan():
    definition = World().setting_bundle.world_definition
    history = [_word("khazic", "bar")]
    _borrow(definition, history, "sindral", "khazic")
    history.append(Change(1000, "sindral", "b", "p"))
    final = _borrow(definition, history, "aethic_common", "sindral")
    history.extend([_word("aethic_common", final), _word("khazic", "bar")])
    grammar = LanguageGrammar(definition, history)
    original = grammar.lexeme("khazic", "gate", cursor=1)
    descendant = grammar.lexeme("aethic_common", "gate", cursor=4)
    assert [v.cursor for v in transmission(grammar, original, descendant, 4)] == [2, 4]
    for cursor in (1, 3, 5):
        assert not transmission(grammar, original, grammar.lexeme("aethic_common", "gate", cursor=cursor), cursor)
    assert not transmission(grammar, grammar.lexeme("khazic", "gate"), descendant, 4)
    with pytest.raises(ValueError, match="stage"):
        transmission(grammar, original, descendant, 5)


def test_a_loan_can_fill_a_gap_and_then_disappear():
    definition = World().setting_bundle.world_definition
    history = [_word("khazic", "b"), Change(1000, "khazic", "b"), _word("sindral", "ka")]
    accepted = _borrow(definition, history, "khazic", "sindral")
    history.append(Change(1001, "khazic", accepted))
    grammar = LanguageGrammar(definition, history)
    loan = loan_at(grammar, 4)
    assert loan.previous is None and not loan.carries(None)
    assert loan.surviving_form(grammar, 1000) == accepted
    assert loan.surviving_form(grammar, 1001) is None


def test_no_source_can_be_claimed_for_a_non_loan_or_a_mismatched_record():
    definition = World().setting_bundle.world_definition
    history = [_word("sindral", "ka")]
    _borrow(definition, history, "khazic", "sindral")
    history[1].payload["source_form"] = "forged"
    grammar = LanguageGrammar(definition, history)
    for cursor in (0, True, 1, 3):
        with pytest.raises(ValueError, match="cursor"):
            loan_at(grammar, cursor)
    with pytest.raises(ValueError, match="source"):
        loan_at(grammar, 2)
