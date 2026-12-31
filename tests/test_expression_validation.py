import pytest

from jonq import compile_query, query
from jonq.parser import parse_expression


@pytest.mark.parametrize(
    "expression",
    [
        "sum()",
        "count(())",
        "avg(price, qty)",
        "sum(price +)",
        "sum((price +) * qty)",
        "sum(price qty)",
        "sum(round())",
        "sum(abs(price, qty))",
        "sum(round(price) qty)",
        "sum(coalesce(price,))",
        "sum(if_null(, qty))",
        "sum(unknown(price))",
        "sum(coalesce(round(price), unknown(rate)))",
    ],
)
def test_invalid_operands_fail_before_execution(expression):
    with pytest.raises(ValueError):
        parse_expression(expression)
    with pytest.raises(ValueError):
        compile_query(f"select {expression} as total")


def test_aggregate_preserves_quoted_keys_that_look_like_expressions():
    rows = [
        {"price)": 2.25, "unknown(price)": 4, "details": {"(fee": 0.5}},
        {"price)": 3.75, "unknown(price)": 6, "details": {"(fee": 1.5}},
    ]
    assert query(
        rows,
        """select sum("price)") as total, sum('unknown(price)') as literal_name,
        sum(details."(fee") as fee""",
    ) == {"total": 6, "literal_name": 10, "fee": 2}


def test_nested_calls_ignore_delimiters_and_operators_inside_quoted_keys():
    rows = [
        {'quote"), x': 7.8, "unit + rate": 3.3, "qty": 2},
        {"qty": 1},
    ]
    assert query(
        rows,
        r'select sum(coalesce(round("quote\"), x"), 1) * qty) as total, '
        'sum(round("unit + rate")) as rounded, count(*) as rows',
    ) == {"total": 17, "rounded": 3, "rows": 2}
