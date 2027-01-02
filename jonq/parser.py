from __future__ import annotations

import re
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
)
from jonq.expr_parser import (
    _QUOTED_KEY,
    decode_quoted_key,
    parse_expression_ast,
    parse_predicate_ast,
)

_FIELD_TOKEN = re.compile(rf"(?:{_QUOTED_KEY.pattern}|[\w.\[\]-])+")
_PATH_PARTS = re.compile(_QUOTED_KEY.pattern + r"|\.")


def parse_path(path_str: str | Path) -> Path:
    if isinstance(path_str, Path):
        return path_str
    if not path_str or path_str == "*":
        return Path([])

    elements = []
    cleaned_path = path_str.lstrip(".")
    parts = []
    start = 0
    for match in _PATH_PARTS.finditer(cleaned_path):
        if match.group() == ".":
            parts.append(cleaned_path[start:match.start()])
            start = match.end()
    parts.append(cleaned_path[start:])

    for part in parts:
        quoted_part = part.strip()
        quoted = _QUOTED_KEY.match(quoted_part)
        if quoted:
            name = decode_quoted_key(quoted.group())
            suffix = quoted_part[quoted.end():].strip()
            if suffix.startswith("[]"):
                elements.append(PathElement(PathType.ARRAY, name))
                suffix = suffix[2:]
            else:
                elements.append(PathElement(PathType.FIELD, name))
            if suffix:
                elements.extend(parse_path(suffix).elements)
            continue

        if "[]" in part:
            base, *rest = part.split("[]", 1)
            elements.append(PathElement(PathType.ARRAY, base))
            if rest:
                remaining_path = rest[0]
                parsed_remaining = parse_path(remaining_path)
                elements.extend(parsed_remaining.elements)

        elif "[" in part and "]" in part:
            idx_matches = list(re.finditer(r"\[(\d+)\]", part))
            if idx_matches:
                base = part[: idx_matches[0].start()]
                if base:
                    elements.append(PathElement(PathType.FIELD, base))

                for i, match in enumerate(idx_matches):
                    idx = match.group(1)
                    elements.append(PathElement(PathType.ARRAY_INDEX, idx))

                    if i < len(idx_matches) - 1:
                        field = part[match.end() : idx_matches[i + 1].start()]
                        if field and field.startswith("."):
                            field = field[1:]
                        if field:
                            elements.append(PathElement(PathType.FIELD, field))

                if idx_matches[-1].end() < len(part):
                    field = part[idx_matches[-1].end() :]
                    if field and field.startswith("."):
                        field = field[1:]
                    if field:
                        elements.append(PathElement(PathType.FIELD, field))
            else:
                elements.append(PathElement(PathType.FIELD, part))
        else:
            elements.append(PathElement(PathType.FIELD, part))

    return Path(elements)


def resolve_from_path(from_path: str) -> Path:
    """Resolve FROM to the ordered field lookups and array expansions it performs."""
    elements = parse_path(from_path).elements
    root_array = bool(elements and elements[0] == PathElement(PathType.ARRAY, ""))
    if not any(element.type == PathType.ARRAY for element in elements) or (
        root_array and elements[-1].type != PathType.ARRAY
    ):
        if elements and elements[-1].type == PathType.FIELD and elements[-1].value:
            elements[-1] = PathElement(PathType.ARRAY, elements[-1].value)
        else:
            elements.append(PathElement(PathType.ARRAY, ""))
    return Path(elements)


def _expression_syntax(s: str) -> str:
    """Hide quoted text from operator searches while preserving string offsets."""
    return _QUOTED_KEY.sub(lambda m: "_" * len(m.group()), s)


def _split_args(s: str) -> list[str]:
    args = []
    depth = 0
    start = 0
    for i, ch in enumerate(_expression_syntax(s)):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("Unexpected closing parenthesis in function argument")
        elif ch == "," and depth == 0:
            args.append(s[start:i].strip())
            start = i + 1
    if depth:
        raise ValueError("Unclosed parenthesis in function argument")
    if s:
        args.append(s[start:].strip())
    return args


def _parse_case_expression(expr_str: str) -> Expression:
    """Parse CASE WHEN cond THEN val [WHEN ...] [ELSE val] END into a CASE expression."""
    body = expr_str[4:].strip()  # strip leading 'case'
    if not body.lower().endswith(" end"):
        raise ValueError("CASE requires END")
    body = body[:-3].strip()

    whens = []
    else_val = None

    remaining = body
    while remaining:
        remaining = remaining.strip()
        lower = remaining.lower()
        if lower.startswith("when "):
            remaining = remaining[5:]
            then_pos = _find_keyword(remaining, "then")
            if then_pos == -1:
                raise ValueError("CASE WHEN requires THEN")
            cond_str = remaining[:then_pos].strip()
            remaining = remaining[then_pos + 4:].strip()
            next_when = _find_keyword(remaining, "when")
            next_else = _find_keyword(remaining, "else")
            end_pos = len(remaining)
            if next_when != -1:
                end_pos = min(end_pos, next_when)
            if next_else != -1:
                end_pos = min(end_pos, next_else)
            val_str = remaining[:end_pos].strip()
            if not cond_str or not val_str:
                raise ValueError("CASE WHEN needs a condition and a result")
            whens.append((cond_str, val_str))
            remaining = remaining[end_pos:]
        elif lower.startswith("else "):
            else_val = remaining[5:].strip()
            break
        else:
            break

    if not whens or (remaining and else_val is None):
        raise ValueError("CASE requires WHEN and THEN")
    return Expression(ExprType.CASE, else_val, whens)


def _find_keyword(s: str, keyword: str) -> int:
    match = re.search(r"\b" + keyword + r"\b", _expression_syntax(s), re.IGNORECASE)
    return match.start() if match else -1


def parse_expression(expr_str: str) -> Expression:
    return parse_expression_ast(expr_str)


def aggregate_operand(arg: str) -> Expression:
    """Quoted names identify fields. Unquoted numbers and null are constants."""
    if _QUOTED_KEY.fullmatch(arg):
        return Expression(ExprType.FIELD, arg)
    return parse_expression(arg)


def _predicate_has_aggregate(pred) -> bool:
    if isinstance(pred, (AndCondition, OrCondition)):
        return _predicate_has_aggregate(pred.left) or _predicate_has_aggregate(pred.right)
    if isinstance(pred, NotCondition):
        return _predicate_has_aggregate(pred.condition)
    if isinstance(pred, (BetweenCondition, InCondition)):
        if isinstance(pred.field, Expression) and contains_aggregate(pred.field):
            return True
        if isinstance(pred, BetweenCondition):
            return any(
                isinstance(b, Expression) and contains_aggregate(b)
                for b in (pred.low, pred.high)
            )
        return False
    if isinstance(pred, Condition):
        return contains_aggregate(pred.expr)
    return False


def contains_aggregate(expr: Expression) -> bool:
    if expr.type == ExprType.AGGREGATION:
        return True
    if expr.type == ExprType.CASE:
        for cond, value in expr.args or ():
            if isinstance(cond, (Condition, AndCondition, OrCondition, NotCondition, BetweenCondition, InCondition)):
                if _predicate_has_aggregate(cond):
                    return True
            val_expr = value if isinstance(value, Expression) else parse_expression(value)
            if contains_aggregate(val_expr):
                return True
        if expr.value is not None:
            else_expr = expr.value if isinstance(expr.value, Expression) else parse_expression(expr.value)
            if contains_aggregate(else_expr):
                return True
        return False
    return any(
        contains_aggregate(arg) for arg in expr.args or () if isinstance(arg, Expression)
    )


def parse_condition(cond_str):
    return parse_predicate_ast(cond_str, allow_aggregates=False)


def parse_condition_tokens(tokens):
    if not tokens:
        return None
    return parse_predicate_ast(" ".join(tokens), allow_aggregates=False)
