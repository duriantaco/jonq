from __future__ import annotations
from collections.abc import Callable
from dataclasses import dataclass, replace
import json
import logging
import re
from typing import Optional
from jonq.ast import (
    AndCondition,
    BetweenCondition,
    Condition,
    Expression,
    ExprType,
    InCondition,
    NotCondition,
    OrCondition,
    Path,
    PathElement,
    PathType,
    Predicate,
)
from jonq.parser import (
    _QUOTED_KEY, aggregate_operand, contains_aggregate, parse_path, parse_expression, resolve_from_path,
)

logger = logging.getLogger(__name__)
_PATH_ARRAYS = re.compile(rf"(?:{_QUOTED_KEY.pattern})|(?P<array>\[\])")

_FUNC_MAP = {
    "upper": "ascii_upcase",
    "lower": "ascii_downcase",
    "length": "length",
    "round": "round",
    "abs": "fabs",
    "ceil": "ceil",
    "floor": "floor",
    "int": "tonumber | floor",
    "float": "tonumber",
    "str": "tostring",
    "string": "tostring",
    "to_number": "tonumber",
    "to_string": "tostring",
    "keys": "keys",
    "values": "values",
    "type": "type",
    "trim": 'ltrimstr(" ") | rtrimstr(" ")',
    "reverse": "reverse",
    "sort": "sort",
    "unique": "unique",
    "flatten": "flatten",
    "not_null": "values",
    "to_entries": "to_entries",
    "from_entries": "from_entries",
    "todate": "todate",
    "fromdate": "fromdate",
    "date": "todate",
    "timestamp": "fromdate",
    "ltrim": 'ltrimstr(" ")',
    "rtrim": 'rtrimstr(" ")',
    "tojson": "tojson",
    "fromjson": "fromjson",
}


def _quote(name: str) -> str:
    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
        return name
    return json.dumps(name)


def _array_references(expr: Expression, scope: Path | None) -> int:
    if expr.type == ExprType.FIELD:
        path = _strip_array_context(expr.value, scope) if scope else expr.value
        return int(_path_iterates(parse_path(path)))
    if expr.type == ExprType.CASE:
        branches = [value for _, value in expr.args or ()]
        if expr.value is not None:
            branches.append(expr.value)
        # CASE evaluates only one branch for a row. Its predicates emit one boolean.
        return max(
            (
                _array_references(
                    value if isinstance(value, Expression) else parse_expression(value),
                    scope,
                )
                for value in branches
            ),
            default=0,
        )
    return sum(_array_references(arg, scope) for arg in expr.args or () if isinstance(arg, Expression))


def _call_text(func: str, arg: str) -> str:
    """Show an aggregate call without the spaces that tokenizing adds around parentheses."""
    operand = re.sub(r"\s*([()])\s*", r"\1", arg).strip()
    return f"{func}({operand})"


def _nested_aggregate_message(func: str, arg: str) -> str:
    return f"{_call_text(func, arg)} nests one aggregate inside another, which jonq does not support."


def _check_aggregate_operand(func: str, arg: str, operand: Expression, array_references: int) -> None:
    if contains_aggregate(operand):
        raise ValueError(_nested_aggregate_message(func, arg))
    if array_references > 1:
        raise ValueError(
            f"{_call_text(func, arg)} would pair every value of one array with every value of another. "
            "Select the child rows with from, then aggregate their fields, "
            "for example: select sum(price * qty) as total from [].items"
        )


def _extreme(func: str) -> str:
    """Take min or max of an array's numbers, or compare its strings in text order."""
    return (
        f'(map(numbers) as $numbers | if $numbers != [] then ($numbers | {func}) '
        f'else (map(strings) | if length > 0 then {func} else null end) end)'
    )


def _per_row_scalar_message(func: str, arg: str) -> str:
    return (
        f"jonq: {func}({arg}) is calculated within each row because other fields are selected, "
        f"and {arg} is not an array in this row. Use group by, or select only aggregates "
        "to calculate across rows."
    )


def generate_jq_path(path: Path, context: str = "root", null_check: bool = True) -> str:
    base = "$jonq_parent" if path.from_parent else ""
    if not path.elements:
        return base or "."

    result = base
    for i, element in enumerate(path.elements):
        if element.type == PathType.FIELD:
            indexed = (
                i + 1 < len(path.elements)
                and path.elements[i + 1].type == PathType.ARRAY_INDEX
            )
            if indexed:
                # In .field[0]? the optional index does not protect .field
                # when the parent is a string or another non-object.
                result = f"({result or '.'} | (objects // null))"
            result += f".{_quote(element.value)}"
            if null_check and not indexed:
                result += "?"
        elif element.type == PathType.ARRAY:
            if element.value:
                result += f".{_quote(element.value)}?"
            # jq's [] also expands object values, which are not array elements.
            result = f"({result or '.'} | arrays)[]?"
        elif element.type == PathType.ARRAY_INDEX:
            result += f"{'.' if not result else ''}[{element.value}]?"

    return result


def _aggregate(func: str, arg: str | Path, context: str, scope: Path | None) -> str:
    """Evaluate an operand once per input row, then reduce its values."""
    per_row = context == "array"
    if func == "count" and arg == "*":
        return "1" if per_row else "length"

    if isinstance(arg, Path) or func == "count_distinct":
        operand = Expression(ExprType.FIELD, arg)
    else:
        operand = aggregate_operand(arg)
    references = _array_references(operand, scope)
    _check_aggregate_operand(func, arg, operand, references)
    value = generate_jq_expression(operand, aggregate_scope=scope, row_operand=True)

    if per_row and not references:
        if func == "count":
            return (
                f'(first({value}, null) | if type == "array" then length '
                'elif . == null then 0 else 1 end)'
            )
        if func == "count_distinct":
            value += ' | if type == "array" then .[] else . end'
        else:
            message = json.dumps(_per_row_scalar_message(func, arg))
            value += f' | if type == "array" then .[] elif . == null then empty else error({message}) end'
    elif not per_row:
        value = f".[] | {value}"
        if func not in {"count", "count_distinct"} and not references:
            value += ' | if type == "array" then .[] else . end'

    if func in {"count", "count_distinct"}:
        distinct = "unique | " if func == "count_distinct" else ""
        return f"([{value} | select(. != null)] | {distinct}length)"
    if func == "sum":
        return f"([{value} | numbers] | add // 0)"
    if func == "avg":
        return f"([{value} | numbers] | if length > 0 then add / length else null end)"
    return f"([{value}] | {_extreme(func)})"


def generate_jq_expression(
    expr: Expression,
    context: str = "root",
    *,
    aggregate_scope: Path | None = None,
    row_operand: bool = False,
    in_condition: bool = False,
) -> str:
    def render(child: Expression) -> str:
        return generate_jq_expression(
            child,
            context,
            aggregate_scope=aggregate_scope,
            row_operand=row_operand,
            in_condition=in_condition,
        )

    if expr.type == ExprType.FIELD:
        field = expr.value
        if aggregate_scope:
            field = _strip_array_context(field, aggregate_scope)
        path = parse_path(field)
        return generate_jq_path(path, context)
    elif expr.type == ExprType.AGGREGATION:
        return _aggregate(expr.value, expr.args[0], context, aggregate_scope)
    elif expr.type == ExprType.LITERAL:
        return str(expr.value)
    elif expr.type == ExprType.UNARY:
        operand = render(expr.args[0])
        if in_condition or row_operand:
            return f'({operand} | if type == "number" then (-.) else null end)'
        return f"(-({operand}))"
    elif expr.type == ExprType.OPERATION:
        op = expr.value
        left = render(expr.args[0])
        right = render(expr.args[1])
        if in_condition:
            if op == "+":
                return (
                    f"(({left}) as $left | ({right}) as $right | "
                    'if ($left | type) == "number" and ($right | type) == "number" then ($left + $right) '
                    'elif ($left | type) == "string" and ($right | type) == "string" then ($left + $right) '
                    "else null end)"
                )
            if op in {"/", "%"}:
                return (
                    f"(({left}) as $left | ({right}) as $right | "
                    'if ($left | type) == "number" and ($right | type) == "number" and $right != 0 '
                    f"then ($left {op} $right) else null end)"
                )
            return (
                f"(({left}) as $left | ({right}) as $right | "
                'if ($left | type) == "number" and ($right | type) == "number" '
                f"then ($left {op} $right) else null end)"
            )
        # With a constant operand only the other side needs a null check.
        if expr.args[1].type == ExprType.LITERAL and right != "null":
            return f"({left} | if . == null then null else . {op} {right} end)"
        if expr.args[0].type == ExprType.LITERAL and left != "null":
            return f"({right} | if . == null then null else {left} {op} . end)"
        return (
            f"(({left}) as $left | ({right}) as $right | "
            f"if $left == null or $right == null then null else $left {op} $right end)"
        )
    elif expr.type == ExprType.BINARY_CONDITION:
        op = expr.value
        left = generate_jq_expression(expr.args[0], context, in_condition=True)
        right = generate_jq_expression(expr.args[1], context, in_condition=True)

        if op == "contains":
            return f"(({left} != null) and (({left} | tostring) | contains({right})))"
        elif op in {"like", "ilike"}:
            predicate = _like_test(json.loads(right), case_insensitive=(op == "ilike"))
            # An array path can yield several values, but the row matches only once.
            return (
                f'any({left}; (type == "string" or type == "number") '
                f"and (tostring | {predicate}))"
            )
        elif op == "matches":
            pattern = json.loads(right)
            return (
                f'any({left}; (type == "string" or type == "number") '
                f"and (tostring | test({json.dumps(str(pattern), ensure_ascii=False)})))"
            )
        else:
            if op in {"<", "<=", ">", ">="}:
                left_expr, right_expr = expr.args
                if _is_numeric_literal(right_expr):
                    return f'(({left} | type) == "number" and {left} {op} {right})'
                if _is_numeric_literal(left_expr):
                    return f'(({right} | type) == "number" and {left} {op} {right})'
                # jq orders unlike JSON types. A missing cutoff must not be
                # smaller than every price, or a string greater than any number.
                return (
                    f"(({left}) as $left | ({right}) as $right | "
                    '($left | type) == ($right | type) and '
                    '(($left | type) == "number" or ($left | type) == "string") '
                    f"and $left {op} $right)"
                )
            return f"{left} {op} {right}"

    elif expr.type == ExprType.FUNCTION:
        func = expr.value
        if func in {"coalesce", "if_null", "default"} and expr.args:
            parts = [render(arg) for arg in expr.args]
            return f"(first((({', '.join(parts)}) | select(. != null)), null))"
        if func == "join" and expr.args and len(expr.args) == 2:
            arr_jq = render(expr.args[0])
            sep_jq = render(expr.args[1])
            return (
                f'({arr_jq} | if type == "array" then (map(tostring) | join({sep_jq})) else null end)'
            )
        if func == "split" and expr.args and len(expr.args) == 2:
            str_jq = render(expr.args[0])
            sep_jq = render(expr.args[1])
            return f'({str_jq} | if type == "string" then split({sep_jq}) else null end)'
        if func == "replace" and expr.args and len(expr.args) == 3:
            str_jq = render(expr.args[0])
            old_jq = render(expr.args[1])
            new_jq = render(expr.args[2])
            return (
                f'({str_jq} | if type == "string" then '
                f'(if ({old_jq}) == "" then . else (split({old_jq}) | join({new_jq})) end) '
                "else null end)"
            )
        if func == "substr" and expr.args and len(expr.args) in (2, 3):
            str_jq = render(expr.args[0])
            start_jq = render(expr.args[1])
            if len(expr.args) == 2:
                slice_expr = f".[{start_jq}:]"
            else:
                len_jq = render(expr.args[2])
                slice_expr = f".[{start_jq}:(({start_jq}) + ({len_jq}))]"
            return f'({str_jq} | if type == "string" or type == "array" then {slice_expr} else null end)'
        arg = render(expr.args[0]) if expr.args else "."
        jq_func = _FUNC_MAP.get(func, func)
        _NULL_SENSITIVE = {"todate", "fromdate", "date", "timestamp", "tonumber", "tonumber | floor"}
        if in_condition:
            if func == "type":
                return f"({arg} | type)"
            return f"({arg} | if . != null then (try ({jq_func}) catch null) else null end)"
        if row_operand or func in {"round", "abs", "ceil", "floor"} or (
            context in {"aggregate", "group"} and contains_aggregate(expr)
        ):
            return f"({arg} | if . == null then null else ({jq_func}) end)"
        if jq_func in _NULL_SENSITIVE:
            return f"({arg} | if . != null then ({jq_func}) else null end)"
        return f"({arg} | {jq_func})"

    elif expr.type == ExprType.CASE:
        from jonq.query_parser import parse_condition_string
        whens = expr.args or []
        else_val = expr.value
        parts = []
        for i, (cond_item, val_item) in enumerate(whens):
            cond_ast = (
                cond_item
                if isinstance(
                    cond_item,
                    (Condition, AndCondition, OrCondition, NotCondition, BetweenCondition, InCondition),
                )
                else parse_condition_string(cond_item)
            )
            if aggregate_scope:
                cond_ast = _rebase_predicate_paths(
                    cond_ast, lambda path: _strip_array_context(path, aggregate_scope)
                )
            cond_jq = generate_jq_condition(cond_ast, context)
            val_expr = val_item if isinstance(val_item, Expression) else parse_expression(val_item)
            val_jq = render(val_expr)
            if i == 0:
                parts.append(f"if {cond_jq} then {val_jq}")
            else:
                parts.append(f"elif {cond_jq} then {val_jq}")
        if else_val is not None:
            else_expr = else_val if isinstance(else_val, Expression) else parse_expression(else_val)
            else_jq = render(else_expr)
            parts.append(f"else {else_jq}")
        else:
            parts.append("else null")
        parts.append("end")
        return "(" + " ".join(parts) + ")"

    return str(expr.value)


def _like_test(pattern: str, *, case_insensitive: bool = False) -> str:
    """Build the jq test for a LIKE/ILIKE pattern, where only `%` is special."""

    def literal(text: str) -> str:
        return json.dumps(text, ensure_ascii=False)

    def regex(text: str) -> str:
        return re.sub(r"([\\^$.|?*+()\[\]{}])", r"\\\1", text)

    if case_insensitive:
        anchored = r"\A" + r"[\s\S]*".join(regex(part) for part in pattern.split("%")) + r"\z"
        return f'test({literal(anchored)}; "i")'

    if "%" not in pattern:
        return f". == {literal(pattern)}"

    pattern = re.sub(r"%+", "%", pattern)
    starts_open = pattern.startswith("%")
    ends_open = pattern.endswith("%")
    text = pattern.removeprefix("%").removesuffix("%")
    if "%" in text:
        body = ".*".join(regex(part) for part in text.split("%"))
        start = "" if starts_open else r"\A"
        end = "" if ends_open else r"\z"
        return f'test({literal(start + body + end)}; "p")'
    if starts_open and not ends_open:
        return f"endswith({literal(text)})"
    if ends_open and not starts_open:
        return f"startswith({literal(text)})"
    return f"test({literal(regex(text))})"


def _is_numeric_literal(expr: Expression) -> bool:
    return expr.type == ExprType.LITERAL and bool(
        re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", str(expr.value))
    )


def generate_jq_condition(
    cond: Predicate,
    context: str = "root",
) -> str:
    if isinstance(cond, AndCondition):
        left = generate_jq_condition(cond.left, context)
        right = generate_jq_condition(cond.right, context)
        return f"({left} and {right})"
    elif isinstance(cond, OrCondition):
        left = generate_jq_condition(cond.left, context)
        right = generate_jq_condition(cond.right, context)
        return f"({left} or {right})"
    elif isinstance(cond, NotCondition):
        inner = generate_jq_condition(cond.condition, context)
        return f"({inner} | not)"
    elif isinstance(cond, InCondition):
        if isinstance(cond.field, Expression):
            target_jq = generate_jq_expression(cond.field, context, in_condition=True)
            if _iterates_array(cond.field):
                return f"any({target_jq}; {' or '.join(f'. == {v}' for v in cond.values)})"
            return f"(({target_jq}) as $val | {' or '.join(f'$val == {v}' for v in cond.values)})"
        path = parse_path(cond.field)
        path_jq = generate_jq_path(path, context)
        if _path_iterates(path):
            return f"any({path_jq}; {' or '.join(f'. == {v}' for v in cond.values)})"
        clauses = " or ".join(f"{path_jq} == {v}" for v in cond.values)
        return f"({clauses})"
    elif isinstance(cond, BetweenCondition):
        low_jq = (
            generate_jq_expression(cond.low, context, in_condition=True)
            if isinstance(cond.low, Expression)
            else str(cond.low)
        )
        high_jq = (
            generate_jq_expression(cond.high, context, in_condition=True)
            if isinstance(cond.high, Expression)
            else str(cond.high)
        )
        numeric_bounds = (
            not isinstance(cond.low, Expression)
            and not isinstance(cond.high, Expression)
            and _is_numeric_literal(Expression(ExprType.LITERAL, cond.low))
            and _is_numeric_literal(Expression(ExprType.LITERAL, cond.high))
        )
        type_guard = 'type == "number"' if numeric_bounds else ". != null"
        if isinstance(cond.field, Expression):
            target_jq = generate_jq_expression(cond.field, context, in_condition=True)
            if _iterates_array(cond.field):
                return f"any({target_jq}; {type_guard} and . >= ({low_jq}) and . <= ({high_jq}))"
            return (
                f"(({target_jq}) as $val | ({low_jq}) as $lo | ({high_jq}) as $hi | "
                f"($val | {type_guard}) and $lo != null and $hi != null and $val >= $lo and $val <= $hi)"
            )
        path = parse_path(cond.field)
        path_jq = generate_jq_path(path, context)
        if _path_iterates(path):
            return f"any({path_jq}; {type_guard} and . >= {low_jq} and . <= {high_jq})"
        guard = f'({path_jq} | type) == "number"' if numeric_bounds else f"{path_jq} != null"
        return f"({guard} and {path_jq} >= {low_jq} and {path_jq} <= {high_jq})"
    elif isinstance(cond, Condition):
        return _leaf_condition(cond.expr, context)

    return ""


def _path_iterates(path: Path) -> bool:
    return any(element.type == PathType.ARRAY for element in path.elements)


def _iterates_array(expr: Expression) -> bool:
    if expr.type == ExprType.FIELD:
        return _path_iterates(parse_path(expr.value))
    if expr.type == ExprType.CASE:
        for _, val in expr.args or ():
            v_expr = val if isinstance(val, Expression) else parse_expression(val)
            if _iterates_array(v_expr):
                return True
        if expr.value is not None:
            e_expr = expr.value if isinstance(expr.value, Expression) else parse_expression(expr.value)
            if _iterates_array(e_expr):
                return True
        return False
    return any(_iterates_array(arg) for arg in expr.args or () if isinstance(arg, Expression))


def _leaf_condition(expr: Expression, context: str) -> str:
    """A condition on array elements holds when any element satisfies it.

    Without this, each matching element yields its own true and the row is
    selected once per match.
    """
    if (
        expr.type == ExprType.BINARY_CONDITION
        and expr.value in {"like", "ilike", "matches"}
    ) or not _iterates_array(expr):
        return generate_jq_expression(expr, context, in_condition=True)
    if expr.type == ExprType.BINARY_CONDITION:
        if all(arg.type == ExprType.FIELD for arg in expr.args):
            left, right = (parse_path(arg.value) for arg in expr.args)
            # Compare two fields of the same element before testing whether
            # any element matches. Independent iterations would cross pairs.
            shared = 0
            if left.from_parent == right.from_parent:
                for i, (a, b) in enumerate(zip(left.elements, right.elements)):
                    if a != b:
                        break
                    if a.type == PathType.ARRAY:
                        shared = i + 1
            if shared:
                source = generate_jq_path(Path(left.elements[:shared], left.from_parent))
                args = [
                    Expression(ExprType.FIELD, Path(path.elements[shared:]))
                    for path in (left, right)
                ]
                element = _leaf_condition(replace(expr, args=args), context)
                return f"any({source}; {element})"
        for side, operand in enumerate(expr.args):
            other = expr.args[1 - side]
            # A field comparison needs the original row for the other operand.
            if operand.type == ExprType.FIELD and other.type == ExprType.LITERAL:
                args = list(expr.args)
                args[side] = Expression(ExprType.FIELD, Path([]))
                element = generate_jq_expression(replace(expr, args=args), context, in_condition=True)
                return f"any({generate_jq_expression(operand, context, in_condition=True)}; {element})"
    return f"any({generate_jq_expression(expr, context, in_condition=True)}; .)"


def split_base_array(path: str) -> tuple[Optional[str], str]:
    for match in _PATH_ARRAYS.finditer(path):
        if match.group("array"):
            return path[:match.start()].rstrip("."), path[match.end():].lstrip(".")
    return None, path


def strip_prefix(path: str, prefix: str) -> str:
    needle = f"{prefix}[]"
    return path[len(needle) :].lstrip(".") if path.startswith(needle) else path


def format_field_path(field: str) -> str:
    path = parse_path(field)
    return generate_jq_path(path)


def build_jq_path(field_path: str) -> str:
    path = parse_path(field_path)
    return generate_jq_path(path)


def transform_nested_array_path(field_path: str) -> str:
    path = parse_path(field_path)
    return generate_jq_path(path, context="array")


def escape_string(s: str) -> str:
    if (s.startswith("'") and s.endswith("'")) or (
        s.startswith('"') and s.endswith('"')
    ):
        content = s[1:-1]
        escaped = content.replace('"', '\\"')
        return f'"{escaped}"'
    return s


def process_having_condition(having: str, fields: Optional[list[tuple]] = None) -> str:
    if not having:
        return ""

    from jonq.query_parser import parse_condition_string

    return generate_jq_condition(parse_condition_string(having, allow_alias_arithmetic=True))


def make_selector_from_path(path_with_arrays: str) -> str:
    return _array_source(parse_path(path_with_arrays), include_tail=False)


def _array_source(path: Path, *, include_tail: bool, from_text: str | None = None) -> str:
    """Iterate the arrays along a path, skipping values that are not arrays.

    With `from_text`, the first array is read from the input itself and must
    exist, so a mistyped or non-array `from` path fails instead of returning
    no rows. Later arrays belong to individual rows, which may lack them.
    """
    pieces = []
    segments = []
    for element in path.elements:
        if element.type != PathType.ARRAY:
            segments.append(element)
            continue
        if element.value:
            segments.append(PathElement(PathType.FIELD, element.value))
        if from_text is not None and not pieces:
            pieces.append(f"{_input_array(from_text, segments)} | .[]")
            segments = []
            continue
        if segments:
            pieces.append(generate_jq_path(Path(segments)))
            segments = []
        pieces.append("arrays[]")
    if include_tail and segments:
        pieces.append(generate_jq_path(Path(segments)))
    return " | ".join(pieces)


def _input_array(from_text: str, segments: list[PathElement]) -> str:
    """Read the first array of a FROM path, or fail with the reason it is absent."""
    if not segments:
        not_array = json.dumps(f"jonq: from {from_text} needs an array input, but the input is ")
        return f'(if type == "array" then . else error({not_array} + type) end)'

    path = generate_jq_path(Path(segments))
    if segments[0].type == PathType.FIELD:
        root_array = json.dumps(
            f"jonq: from {from_text} reads a field of the input, but the input is an array. "
            f"Use from [].{from_text.lstrip('.')} to read it from each element."
        )
        path = f'(if type == "array" then error({root_array}) else . end) | {path}'

    missing = json.dumps(
        f"jonq: from {from_text} found no value at that path. "
        "Run jonq on the file without a query to list its fields."
    )
    not_array = json.dumps(f"jonq: from {from_text} needs an array of rows, but the value there is ")
    # An optional path can emit nothing. Reading the first result treats that as null.
    return (
        f'([{path}][0] | if type == "array" then . elif . == null then error({missing}) '
        f"else error({not_array} + type) end)"
    )


def _split_array_context(path: str) -> tuple[Optional[str], str]:
    end = None
    for match in _PATH_ARRAYS.finditer(path):
        if match.group("array"):
            end = match.end()
    if end is None:
        return None, path
    return path[:end], path[end:].lstrip(".")


@dataclass(frozen=True)
class _ArrayProjection:
    scope: Path
    source_text: str
    column_count: int
    has_parent_columns: bool


def _array_scope_error(from_path: str | None, scope_text: str) -> ValueError:
    scope_text = scope_text.lstrip(".")
    if scope_text.startswith("[]"):
        sources = f"`from {scope_text}`"
    elif from_path:
        parent = from_path
        if resolve_from_path(parent) != parse_path(parent):
            parent += "[]"
        sources = f"`from {parent}.{scope_text}`"
    else:
        sources = f"`from {scope_text}` for an object or `from [].{scope_text}` for an array of parents"
    return ValueError(
        f"Select fields from one row source. Use {sources} and select paths relative to that source."
    )


def _row_paths(expr: Expression):
    """Only paths outside aggregates can determine the projected row source."""
    if expr.type == ExprType.FIELD:
        yield expr.value
    elif expr.type == ExprType.CASE:
        for _, result in expr.args or ():
            val = result if isinstance(result, Expression) else parse_expression(result)
            yield from _row_paths(val)
        if expr.value is not None:
            else_val = expr.value if isinstance(expr.value, Expression) else parse_expression(expr.value)
            yield from _row_paths(else_val)
    elif expr.type != ExprType.AGGREGATION:
        for arg in expr.args or ():
            if isinstance(arg, Expression):
                yield from _row_paths(arg)


def _column_expression(column: tuple) -> Expression:
    if column[0] == "expression":
        return parse_expression(column[1])
    if column[0] == "function":
        param = column[2]
        if isinstance(param, Path):
            operand = Expression(ExprType.FIELD, param)
        else:
            operand = parse_expression(param)
            if operand.type == ExprType.LITERAL:
                operand = Expression(ExprType.FIELD, param)
        return Expression(ExprType.FUNCTION, column[1], [operand])
    return Expression(ExprType.FIELD, column[1])


def _projection_paths(fields):
    for column in fields:
        if column[0] in {"field", "function", "expression"}:
            yield from _row_paths(_column_expression(column))


def _implicit_field_array_context(fields, from_path: str | None) -> _ArrayProjection | None:
    scope = None
    source_text = ""
    column_count = 0
    has_parent_columns = False
    for field_path in _projection_paths(fields):
        context, _ = _split_array_context(field_path)
        if not context:
            has_parent_columns = True
            continue
        path = parse_path(context)
        if scope is None:
            scope = path
            source_text = context
        elif path != scope:
            raise _array_scope_error(from_path, source_text)
        column_count += 1
    if scope is not None:
        return _ArrayProjection(scope, source_text, column_count, has_parent_columns)
    return None


def _has_path_prefix(path: Path, prefix: Path) -> bool:
    return path.elements[:len(prefix.elements)] == prefix.elements


def _strip_array_context(path: str | Path, scope: Path) -> str | Path:
    parsed = parse_path(path)
    if _has_path_prefix(parsed, scope):
        return Path(parsed.elements[len(scope.elements):])
    return path


def _rebase_predicate_paths(
    predicate: Predicate, rebase: Callable[[str | Path], str | Path]
) -> Predicate:
    def rebase_expression(expr: Expression) -> Expression:
        if expr.type == ExprType.FIELD:
            return replace(expr, value=rebase(expr.value))
        if expr.type == ExprType.CASE:
            new_args = [
                (
                    visit(cond)
                    if isinstance(
                        cond,
                        (Condition, AndCondition, OrCondition, NotCondition, BetweenCondition, InCondition),
                    )
                    else cond,
                    rebase_expression(val) if isinstance(val, Expression) else val,
                )
                for cond, val in (expr.args or ())
            ]
            new_else = rebase_expression(expr.value) if isinstance(expr.value, Expression) else expr.value
            return replace(expr, value=new_else, args=new_args)
        if not expr.args:
            return expr
        return replace(expr, args=[
            rebase_expression(arg) if isinstance(arg, Expression) else arg for arg in expr.args
        ])

    def visit(node: Predicate) -> Predicate:
        if isinstance(node, (AndCondition, OrCondition)):
            return replace(node, left=visit(node.left), right=visit(node.right))
        if isinstance(node, NotCondition):
            return replace(node, condition=visit(node.condition))
        if isinstance(node, BetweenCondition):
            new_field = rebase_expression(node.field) if isinstance(node.field, Expression) else rebase(node.field)
            new_low = rebase_expression(node.low) if isinstance(node.low, Expression) else node.low
            new_high = rebase_expression(node.high) if isinstance(node.high, Expression) else node.high
            return replace(node, field=new_field, low=new_low, high=new_high)
        if isinstance(node, InCondition):
            new_field = rebase_expression(node.field) if isinstance(node.field, Expression) else rebase(node.field)
            return replace(node, field=new_field)
        return replace(node, expr=rebase_expression(node.expr))

    return visit(predicate)


def _scope_array_filter(predicate: Predicate, scope: Path) -> tuple[Predicate, bool, bool]:
    uses_child = False
    uses_parent = False

    def rebase(path: str | Path) -> Path:
        nonlocal uses_child, uses_parent
        parsed = parse_path(path)
        if _has_path_prefix(parsed, scope):
            uses_child = True
            return Path(parsed.elements[len(scope.elements):])
        uses_parent = True
        return Path(parsed.elements, from_parent=True)

    rewritten = _rebase_predicate_paths(predicate, rebase)
    return rewritten, uses_child, uses_parent


def _normalize_sort_specs(order_by, sort_direction: str) -> list[tuple[str | Path, str]]:
    if not order_by:
        return []
    if isinstance(order_by, (list, tuple)):
        return [(field, direction) for field, direction in order_by]
    return [(order_by, sort_direction)]


def _sort_filter(order_by, sort_direction: str, *, safe: bool = False) -> str:
    specs = _normalize_sort_specs(order_by, sort_direction)
    if not specs:
        return ""
    if len(specs) == 1:
        field, direction = specs[0]
        sort_expr = generate_jq_path(parse_path(field), context="root", null_check=safe)
        return f" | sort_by({sort_expr})" + (" | reverse" if direction == "desc" else "")

    directions = {direction for _, direction in specs}
    if len(directions) == 1:
        exprs = [generate_jq_path(parse_path(field), context="root", null_check=safe) for field, _ in specs]
        direction = next(iter(directions))
        return f" | sort_by([{', '.join(exprs)}])" + (" | reverse" if direction == "desc" else "")

    # Sort from least-significant to most-significant key.
    # For descending keys in multi-column sorts, group_by | reverse | add // []
    # reverses group order without flipping tie-breaking order from earlier sort keys.
    stages = []
    for field, direction in reversed(specs):
        sort_expr = generate_jq_path(parse_path(field), context="root", null_check=safe)
        if direction == "desc":
            stages.append(f" | (group_by({sort_expr}) | reverse | add // [])")
        else:
            stages.append(f" | sort_by({sort_expr})")
    return "".join(stages)


def _slice_filter(limit: str | None) -> str:
    if not limit:
        return ""
    limit_str = str(limit)
    if ":" in limit_str:
        return f" | .[{limit_str}]"
    return f" | .[0:{limit_str}]"


def _gen_field_selector(
    ftype: str, data: list, base_context: str, *, aggregate_scope: Path | None = None
) -> Optional[str]:
    *params, alias = data
    key = json.dumps(alias)
    context = "array" if base_context == "root" else base_context
    if ftype == "field":
        field = _strip_array_context(params[0], aggregate_scope) if aggregate_scope else params[0]
        path = parse_path(field)
        source = ".[0] | " if base_context == "group" else ""
        # A missing array has no children. Apply the null fallback to the
        # field of each existing child, never to the expansion itself.
        if _path_iterates(path):
            last = max(i for i, part in enumerate(path.elements) if part.type == PathType.ARRAY)
            source += generate_jq_path(Path(path.elements[:last + 1]), base_context) + " | "
            path = Path(path.elements[last + 1:])
        value = generate_jq_path(path, base_context)
        return f"{key}: ({source}(({value} | [.]) // [null] | .[]))"
    if ftype == "aggregation":
        func, param = params
        value = _aggregate(func, param, context, aggregate_scope)
    elif ftype == "count_distinct":
        value = _aggregate(ftype, params[0], context, aggregate_scope)
    elif ftype == "direct_jq":
        value = params[0]
    elif ftype in {"function", "expression"}:
        expr = _column_expression((ftype, *data))
        value = generate_jq_expression(expr, context, aggregate_scope=aggregate_scope)
        if base_context == "group" and not contains_aggregate(expr):
            value = f"(.[0] | {value})"
    else:
        return None
    return f"{key}: {value}"


def _aggregate_projection(field: tuple) -> bool:
    if field[0] in ("aggregation", "count_distinct"):
        return True
    if field[0] == "function":
        expr = _column_expression(field)
        return contains_aggregate(expr) and not any(_row_paths(expr))
    if field[0] != "expression":
        return False
    expr = parse_expression(field[1])
    return contains_aggregate(expr) and not any(_row_paths(expr))


def generate_jq_filter(
    fields,
    condition,
    group_by,
    having,
    order_by,
    sort_direction,
    limit,
    from_path=None,
    distinct=False,
):
    base_context = "root"
    base_selector = ""
    aggregate_scope = None
    all_aggregations = all(_aggregate_projection(field) for field in fields)
    root_array = [PathElement(PathType.ARRAY, "")]
    explicit_root_array = False
    if from_path:
        path = resolve_from_path(from_path)
        explicit_root_array = path.elements == root_array
        base_selector = _array_source(path, include_tail=True, from_text=from_path)
        base_context = "array"

    # Group keys determine the child rows. Independent aggregates each read
    # their own operand from the same filtered parent rows.
    row_fields = fields
    if group_by:
        columns = {field[-1]: field for field in fields}
        row_fields = [columns.get(key, ("field", key, key)) for key in group_by]
        if any(_aggregate_projection(field) for field in row_fields):
            raise ValueError("GROUP BY cannot use an aggregate as a group key")
    projection = _implicit_field_array_context(row_fields, from_path)
    if projection is not None:
        field_array_context = projection.scope
        infer_child = (not from_path or explicit_root_array) and not projection.has_parent_columns
        uses_child = False
        if condition is not None and not isinstance(condition, str):
            scoped_condition, uses_child, use_parent = _scope_array_filter(condition, field_array_context)
        if not infer_child and (group_by or not from_path or projection.column_count > 1 or uses_child):
            raise _array_scope_error(from_path, projection.source_text)
        if infer_child:
            base_selector = _array_source(field_array_context, include_tail=False)
            base_context = "array"
            aggregate_scope = field_array_context
            if uses_child:
                condition = scoped_condition
                if use_parent:
                    base_selector = f". as $jonq_parent | {base_selector}"
            elif condition:
                parent_condition = condition if isinstance(condition, str) else generate_jq_condition(condition)
                base_selector = f"select({parent_condition}) | {base_selector}"
                condition = None
            if field_array_context.elements[:1] != root_array:
                # Resolve relative nested paths from each root record.
                parents = (
                    f"{_input_array(from_path, [])} | .[]"
                    if from_path
                    else '(if type=="array" then .[] else . end)'
                )
                base_selector = f"{parents} | {base_selector}"
            elif from_path:
                base_selector = f"{_input_array(from_path, [])} | {base_selector}"
            if order_by:
                if isinstance(order_by, (list, tuple)):
                    order_by = tuple(
                        (_strip_array_context(f, field_array_context), d)
                        for f, d in order_by
                    )
                else:
                    order_by = _strip_array_context(order_by, field_array_context)

    if condition is not None and not isinstance(condition, str):
        condition = generate_jq_condition(condition, base_context)

    if all_aggregations and not group_by:
        base_data = base_selector or '(if type=="array" then .[] else . end)'
        if condition:
            base_data += f" | select({condition})"

        selection = [
            _gen_field_selector(kind, data, "aggregate", aggregate_scope=aggregate_scope)
            for kind, *data in fields
        ]
        jq_filter = f"[ {base_data} ] | {{ {', '.join(selection)} }}"

    elif group_by:
        group_keys = []
        for column in row_fields:
            expr = _column_expression(column)
            if expr.type == ExprType.FIELD:
                path = _strip_array_context(expr.value, aggregate_scope) if aggregate_scope else expr.value
                group_keys.append(generate_jq_path(parse_path(path), null_check=False))
            else:
                group_keys.append(generate_jq_expression(expr, aggregate_scope=aggregate_scope))

        group_key = ", ".join(group_keys)
        agg_sel = [
            _gen_field_selector(kind, data, "group", aggregate_scope=aggregate_scope)
            for kind, *data in fields
        ]

        source = base_selector or '(if type=="array" then .[] else . end)'
        if condition:
            source = f"{source} | select({condition})"
        prefix = f"[ {source} ] | "

        jq_filter = f"{prefix}map(select(. != null)) | group_by({group_key}) | map({{ {', '.join(agg_sel)} }})"
        if having:
            jq_filter += f" | map(select({process_having_condition(having, fields)}))"
        if order_by:
            jq_filter += _sort_filter(order_by, sort_direction)
        if limit:
            jq_filter += _slice_filter(limit)
    else:
        if len(fields) == 1 and fields[0][0] == "except":
            excluded = fields[0][1]
            del_paths = ", ".join(
                generate_jq_path(parse_path(path), context="root", null_check=True)
                for path in excluded
            )
            drop_expr = f'if type=="object" then del({del_paths}) else . end'
            row_filter = f"select({condition}) | " if condition else ""
            if from_path:
                jq_filter = f"[{base_selector} | {row_filter}{drop_expr}]"
            else:
                jq_filter = (
                    f'if type=="array" then [.[] | {row_filter}{drop_expr}] '
                    f'elif type=="object" then [{row_filter}{drop_expr}] '
                    "else . end"
                )
            if distinct:
                jq_filter += " | unique"
            if order_by:
                jq_filter += _sort_filter(order_by, sort_direction, safe=True)
            if limit:
                jq_filter += _slice_filter(limit)
        elif fields == [("field", "*", "*")]:
            if from_path:
                jq_filter = f"[{base_selector}]"
            else:
                jq_filter = "."
            if condition:
                if from_path:
                    jq_filter = f"[{base_selector} | select({condition})]"
                else:
                    jq_filter = f'if type=="array" then [.[] | select({condition})] elif type=="object" then if {condition} then [.] else [] end else . end'
            if distinct:
                jq_filter += " | unique"
            if order_by:
                jq_filter += _sort_filter(order_by, sort_direction)
            if limit:
                jq_filter += _slice_filter(limit)

        else:
            sel = []
            for ftype, *data in fields:
                s = _gen_field_selector(ftype, data, base_context, aggregate_scope=aggregate_scope)
                if s:
                    sel.append(s)
            map_filter = f"{{ {', '.join(sel)} }}"
            sort_specs = _normalize_sort_specs(order_by, sort_direction)
            projected_names = {field[-1] for field in fields}
            sort_projection = bool(sort_specs) and all(
                len(parse_path(sort_field).elements) == 1
                and parse_path(sort_field).elements[0].type == PathType.FIELD
                and parse_path(sort_field).elements[0].value in projected_names
                for sort_field, _ in sort_specs
            )
            source_sort = ""
            if order_by and not sort_projection:
                if distinct:
                    raise ValueError("Sort field must be selected when using distinct")
                source_sort = _sort_filter(order_by, sort_direction, safe=True)
            row_filter = f"select({condition}) | " if condition else ""
            if from_path or base_selector:
                if source_sort:
                    filter_source = f" | select({condition})" if condition else ""
                    jq_filter = f"[ {base_selector}{filter_source} ]{source_sort} | map({map_filter})"
                else:
                    jq_filter = f"[ {base_selector} | {row_filter}{map_filter} ]"
            else:
                array_projection = f". | map({row_filter}{map_filter})"
                if source_sort:
                    filter_array = f" | map(select({condition}))" if condition else ""
                    array_projection = f".{filter_array}{source_sort} | map({map_filter})"
                scalar_projection = ""
                if any(ft[0] in ("field", "function", "count_distinct") for ft in fields):
                    scalar = '[{"value":.}]'
                    if condition:
                        scalar = f"if {condition} then {scalar} else [] end"
                    scalar_projection = f'elif type=="number" or type=="string" then {scalar} '
                jq_filter = (
                    f'if type=="array" then {array_projection} '
                    f'elif type=="object" then [{row_filter}{map_filter}] '
                    f"{scalar_projection}else [] end"
                )
            if distinct:
                jq_filter += " | unique"
            if sort_projection:
                jq_filter += _sort_filter(order_by, sort_direction)
            if limit:
                jq_filter += _slice_filter(limit)
    logging.info(f"Generated jq filter: {jq_filter}")
    return jq_filter
