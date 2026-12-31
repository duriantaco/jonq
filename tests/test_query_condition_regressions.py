import pytest

from jonq import query


@pytest.mark.parametrize("condition", ["scores[] > cutoff", "cutoff < scores[]"])
def test_array_comparison_uses_the_same_rows_cutoff(condition):
    rows = [
        {"id": 1, "scores": [5, 15, 20], "cutoff": 10},
        {"id": 2, "scores": [20], "cutoff": 25},
        {"id": 3, "scores": [], "cutoff": 5},
    ]

    assert query(rows, f"select id where {condition}") == [{"id": 1}]


def test_nested_array_comparison_can_use_a_parent_field():
    orders = [{"id": 1, "scores": [5, 15, 20]}, {"id": 2, "scores": [5]}]
    rows = [{"cutoff": 10, "orders": orders}]

    assert query(rows, "select orders[].id where orders[].scores[] > cutoff") == [
        {"id": 1}
    ]


def test_between_field_followed_by_and_is_a_comparison_operand():
    rows = [
        {"id": 1, "a": 10, "between": 10, "b": 1},
        {"id": 2, "a": 10, "between": 10, "b": 2},
        {"id": 3, "a": 10, "between": 5, "b": 1},
    ]

    assert query(rows, "select id where a = between and b = 1") == [{"id": 1}]


def test_not_between_treats_between_as_a_field_before_and():
    rows = [
        {"id": 1, "between": False, "b": 1},
        {"id": 2, "between": False, "b": 2},
        {"id": 3, "between": True, "b": 1},
    ]

    assert query(rows, "select id where not between and b = 1") == [{"id": 1}]


def test_unicode_with_multi_character_lowercase_preserves_and_position():
    rows = [{"id": 1, "a": "İ", "b": 1}, {"id": 2, "a": "İ", "b": 2}]

    assert query(rows, 'select id where a = "İ" and b = 1') == [{"id": 1}]


def test_quoted_delimiters_are_data_in_filters():
    rows = [{"id": 1, "name": "a,b"}, {"id": 2, "name": "a contains b"}, {"id": 3, "name": "a"}]
    assert query(rows, "select id where name in ('a,b', 'x')") == [{"id": 1}]
    assert query(rows, "select id where name = 'a contains b'") == [{"id": 2}]


def test_ordered_comparisons_need_comparable_values():
    rows = [
        {"id": 1, "scores": [None, "20"], "cutoff": 10},
        {"id": 2, "scores": [20], "cutoff": None},
        {"id": 3, "scores": [20]},
        {"id": 4, "scores": ["b", "c"], "cutoff": "a"},
        {"id": 5, "scores": [20, 30], "cutoff": 10},
    ]
    assert query(rows, "select id where scores[] > cutoff") == [{"id": 4}, {"id": 5}]


def test_field_comparisons_on_a_shared_array_use_the_same_item():
    rows = [
        {"id": 1, "items": [{"v": 3, "cap": 4}, {"v": 1, "cap": 2}]},
        {"id": 2, "items": [{"v": 3, "cap": 2}, {"v": 4, "cap": 2}]},
        {"id": 3, "items": []},
    ]
    assert query(rows, "select id where items[].v > items[].cap") == [{"id": 2}]
