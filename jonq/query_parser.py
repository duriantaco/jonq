from __future__ import annotations
import re
from typing import Optional
from jonq.tokenizer import tokenize
from jonq.expr_parser import (
    AGGREGATE_FUNCTIONS as _AGGREGATE_FUNCTIONS,
    MULTI_ARG_FUNCTIONS as _MULTI_ARG_FUNCTIONS,
    SCALAR_FUNCTIONS as _SCALAR_FUNCTIONS,
    parse_predicate_ast,
)
from jonq.generator import generate_jq_condition
from jonq.parser import (
    _FIELD_TOKEN,
    _QUOTED_KEY,
    decode_quoted_key,
    parse_path,
)


def tokenize_query(query: str) -> list[str]:
    if not isinstance(query, str):
        raise ValueError("Query must be a string")
    tokens = tokenize(query)
    if not is_balanced(tokens):
        raise ValueError("Unbalanced parentheses in query")
    return tokens


def is_balanced(tokens: list[str]) -> bool:
    depth = 0
    for token in tokens:
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def parse_condition_string(cond_str: str, *, allow_alias_arithmetic: bool = False):
    return parse_predicate_ast(
        cond_str,
        allow_aggregates=False,
        allow_alias_arithmetic=allow_alias_arithmetic,
    )


def parse_condition_for_from(tokens: list[str]) -> Optional[str]:
    if not tokens:
        return None
    condition_str = " ".join(tokens)
    cond = parse_condition_string(condition_str)
    return generate_jq_condition(cond, "array")


def parse_condition(tokens: list[str]) -> Optional[str]:
    if not tokens:
        return None
    condition_str = " ".join(tokens)

    cond = parse_condition_string(condition_str)
    return generate_jq_condition(cond, "root")


_ARITHMETIC_OPS = {"+", "-", "*", "/", "%", "^", "||"}
_FILTER_CLAUSES = {"if", "where"}
_SELECT_CLAUSES = _FILTER_CLAUSES | {"sort", "group", "having", "from", "limit"}
_ALIAS_STOP_TOKENS = _SELECT_CLAUSES | {","}


def _quoted_field(token: str) -> tuple[str, str]:
    if not _QUOTED_KEY.fullmatch(token):
        if _QUOTED_KEY.search(token):
            elements = parse_path(token).elements
            return token, elements[-1].value.replace(" ", "_")
        return token, token.split(".")[-1].replace(" ", "_")
    name = decode_quoted_key(token)
    # Keep quote boundaries where they change the meaning of path syntax.
    if name and name == name.strip() and name != "*" and not name.startswith("'") and not any(
        character in name for character in '.[]"'
    ):
        token = name
    return token, name.replace(" ", "_")


def _distinct_column_names(fields: list[tuple], derived_names: dict[int, str]) -> list[tuple]:
    """Give every selected column its own output key.

    A nested field is named after its last key, so `select id, user.id` would
    write both values to `id`. When names collide, nested fields take their
    full path as the name. Columns that still share a name need an alias.
    """
    names = [field[-1] for field in fields]
    counts: dict[str, int] = {}
    for name in names:
        counts[name] = counts.get(name, 0) + 1
    for index, path in derived_names.items():
        if counts[names[index]] > 1 and len(parse_path(path).elements) > 1:
            names[index] = path
    seen: set[str] = set()
    for index, name in enumerate(names):
        if name == "*":
            continue
        if name in seen:
            source = derived_names.get(index)
            hint = f" For example: {source} as {fields[index][-1]}_2" if source else ""
            raise ValueError(
                f"Two selected columns are both named {name!r}. Rename one with 'as'.{hint}"
            )
        seen.add(name)
    return [field[:-1] + (name,) for field, name in zip(fields, names)]


def _is_order_by(tokens: list[str], index: int) -> bool:
    return (
        index + 1 < len(tokens)
        and tokens[index].lower() == "order"
        and tokens[index + 1].lower() == "by"
    )


def _is_offset_clause(tokens: list[str], index: int) -> bool:
    return (
        index + 1 < len(tokens)
        and tokens[index].lower() == "offset"
        and tokens[index + 1].isdigit()
    )


def _join_quoted_path_tokens(tokens: list[str]) -> list[str]:
    merged: list[str] = []
    for token in tokens:
        if merged:
            previous = merged[-1]
            if (previous.endswith(".") and _QUOTED_KEY.fullmatch(token)) or (
                previous.endswith(('"', "'")) and token.startswith((".", "["))
            ):
                merged[-1] += token
                continue
        merged.append(token)
    return merged


def parse_query(tokens: list[str]) -> tuple:
    fields, predicate, *clauses = parse_query_structure(tokens)
    from_path = clauses[-2]
    condition = (
        generate_jq_condition(predicate, "array" if from_path else "root")
        if predicate is not None
        else None
    )
    return fields, condition, *clauses


def parse_query_structure(tokens: list[str]) -> tuple:
    """Parse a query while retaining the WHERE predicate for scope resolution."""
    tokens = _join_quoted_path_tokens(tokens)
    if not tokens or tokens[0].lower() != "select":
        raise ValueError("Query must start with 'select'")
    i = 1
    distinct = False
    if i < len(tokens) and tokens[i].lower() == "distinct":
        distinct = True
        i += 1
    fields = []
    # Paths of fields named after their last key, by position in `fields`.
    derived_names: dict[int, str] = {}
    expecting_field = True
    while (
        i < len(tokens)
        and tokens[i].lower() not in _SELECT_CLAUSES
        and not _is_order_by(tokens, i)
        and not _is_offset_clause(tokens, i)
    ):
        if tokens[i] == ",":
            if not expecting_field:
                expecting_field = True
                i += 1
            else:
                raise ValueError(f"Unexpected comma at position {i}")
            continue
        if expecting_field:
            if tokens[i] == "*":
                i += 1
                if (
                    i + 1 < len(tokens)
                    and tokens[i].lower() in {"except", "exclude"}
                    and tokens[i + 1] == "("
                ):
                    i += 2
                    excluded: list[str] = []
                    expecting_excluded = True
                    while i < len(tokens) and tokens[i] != ")":
                        if tokens[i] == ",":
                            if expecting_excluded:
                                raise ValueError("Expected field name before comma in 'except'")
                            expecting_excluded = True
                            i += 1
                            continue
                        if not expecting_excluded:
                            raise ValueError("Expected comma between excluded fields")
                        ex_field, _ = _quoted_field(tokens[i])
                        excluded.append(ex_field)
                        expecting_excluded = False
                        i += 1
                    if i >= len(tokens) or tokens[i] != ")":
                        raise ValueError("Unclosed '(' in 'except' clause")
                    if not excluded or expecting_excluded:
                        raise ValueError("Expected field name(s) inside 'except (...)'")
                    i += 1
                    fields.append(("except", tuple(excluded), "*"))
                else:
                    fields.append(("field", "*", "*"))
                expecting_field = False
                continue
            if tokens[i].lower() == "case":
                case_tokens = []
                i += 1
                while i < len(tokens) and tokens[i].lower() != "end":
                    case_tokens.append(tokens[i])
                    i += 1
                if i == len(tokens):
                    raise ValueError("CASE requires END")
                i += 1
                case_expr = " ".join(case_tokens)
                alias = None
                if i < len(tokens) and tokens[i] == "as":
                    i += 1
                    if i < len(tokens) and tokens[i].lower() not in _ALIAS_STOP_TOKENS:
                        alias = tokens[i]
                        i += 1
                    else:
                        raise ValueError("Expected alias after 'as'")
                alias = alias or f"case_{len(fields) + 1}"
                fields.append(("expression", f"case {case_expr} end", alias))
                expecting_field = False
                continue
            if i + 1 < len(tokens) and tokens[i + 1] == "(":
                start_idx = i
                func = tokens[i]
                depth = 0
                end_idx = i
                while end_idx < len(tokens):
                    tok = tokens[end_idx]
                    if tok == "(":
                        depth += 1
                    elif tok == ")":
                        depth -= 1
                        if depth == 0:
                            break
                    end_idx += 1
                if depth != 0:
                    raise ValueError("Unbalanced parentheses in field list")
                inner_tokens = tokens[i + 2 : end_idx]
                inner_expr = " ".join(inner_tokens)
                i = end_idx + 1
                if i < len(tokens) and tokens[i] in _ARITHMETIC_OPS:
                    expr_tokens = tokens[start_idx:i]
                    depth = 0
                    while i < len(tokens):
                        token = tokens[i]
                        if token == "(":
                            depth += 1
                        elif token == ")":
                            depth -= 1
                        if depth == 0 and (
                            token == ","
                            or token.lower() in (_SELECT_CLAUSES | {"as"})
                            or _is_order_by(tokens, i)
                            or _is_offset_clause(tokens, i)
                        ):
                            break
                        expr_tokens.append(token)
                        i += 1
                    alias = None
                    if i < len(tokens) and tokens[i] == "as":
                        i += 1
                        if i < len(tokens) and tokens[i].lower() not in _ALIAS_STOP_TOKENS:
                            alias = tokens[i]
                            i += 1
                        else:
                            raise ValueError("Expected alias after 'as'")
                    expression = " ".join(expr_tokens)
                    alias = alias or f"expr_{len(fields) + 1}"
                    fields.append(("expression", expression, alias))
                    expecting_field = False
                    continue
                alias = None
                if i < len(tokens) and tokens[i] == "as":
                    i += 1
                    if i < len(tokens) and tokens[i].lower() not in _ALIAS_STOP_TOKENS:
                        alias = tokens[i]
                        i += 1
                    else:
                        raise ValueError("Expected alias after 'as'")
                func_lower = func.lower()
                if (
                    func_lower == "count"
                    and inner_tokens
                    and inner_tokens[0].lower() == "distinct"
                ):
                    cd_field = " ".join(inner_tokens[1:])
                    if not _FIELD_TOKEN.fullmatch(cd_field):
                        raise ValueError("count(distinct ...) requires one field path")
                    alias = alias or f"count_distinct_{cd_field.replace('.', '_')}"
                    fields.append(("count_distinct", cd_field, alias))
                elif func_lower in _MULTI_ARG_FUNCTIONS:
                    alias = alias or f"{func_lower}_{len(fields) + 1}"
                    fields.append(("expression", f"{func_lower}({inner_expr})", alias))
                elif func_lower in _SCALAR_FUNCTIONS and not _FIELD_TOKEN.fullmatch(inner_expr):
                    alias = alias or f"expr_{len(fields) + 1}"
                    fields.append(("expression", f"{func_lower}({inner_expr})", alias))
                elif func_lower in _SCALAR_FUNCTIONS:
                    alias = alias or f"{func_lower}_{inner_expr.replace('.', '_')}"
                    fields.append(("function", func_lower, inner_expr, alias))
                else:
                    is_plain_path = re.fullmatch(r"[\w\.\[\]]+", inner_expr)
                    is_star = inner_expr.strip() == "*"
                    if func_lower not in _AGGREGATE_FUNCTIONS:
                        raise ValueError(f"Unknown function '{func}'")
                    if is_plain_path or is_star:
                        alias = (
                            alias
                            or f"{func}_{inner_expr.replace('.', '_').replace('[', '_').replace(']', '').replace('*', 'star')}"
                        )
                        fields.append(("aggregation", func_lower, inner_expr, alias))
                    else:
                        alias = alias or f"expr_{len(fields) + 1}"
                        fields.append(("expression", f"{func} ( {inner_expr} )", alias))
                expecting_field = False
                continue
            else:
                depth = 0
                field_tokens = []
                while i < len(tokens):
                    token = tokens[i]
                    if token == "(":
                        depth += 1
                    elif token == ")":
                        depth -= 1
                    elif depth == 0 and (
                        token in [",", "as"]
                        or token.lower() in _SELECT_CLAUSES
                        or _is_order_by(tokens, i)
                        or _is_offset_clause(tokens, i)
                    ):
                        break
                    field_tokens.append(token)
                    i += 1
                if not field_tokens:
                    raise ValueError("Expected field name")
                if len(field_tokens) > 1 and all(
                    t not in _ARITHMETIC_OPS and _FIELD_TOKEN.fullmatch(t) for t in field_tokens
                ):
                    raise ValueError(f"Expected a comma before {field_tokens[1]!r}")
                alias = None
                if i < len(tokens) and tokens[i] == "as":
                    i += 1
                    if i < len(tokens) and tokens[i].lower() not in _ALIAS_STOP_TOKENS:
                        alias = tokens[i]
                        i += 1
                    else:
                        raise ValueError("Expected alias after 'as'")
                if len(field_tokens) == 1:
                    field_path, default_alias = _quoted_field(field_tokens[0])
                    if alias is None:
                        derived_names[len(fields)] = field_path
                    fields.append(("field", field_path, alias or default_alias))
                else:
                    expression = " ".join(field_tokens)
                    alias = alias or f"expr_{len(fields) + 1}"
                    fields.append(("expression", expression, alias))
            expecting_field = False
        else:
            break
    if not fields:
        raise ValueError("Expected field list after 'select'")
    if expecting_field:
        raise ValueError("Expected field name after comma")
    fields = _distinct_column_names(fields, derived_names)
    from_path = None
    if i < len(tokens) and tokens[i].lower() == "from":
        i += 1
        if (
            i < len(tokens)
            and tokens[i].lower() not in (_FILTER_CLAUSES | {"sort", "group", "having", "limit"})
            and not _is_order_by(tokens, i)
            and not _is_offset_clause(tokens, i)
        ):
            from_path = tokens[i]
            i += 1
        else:
            raise ValueError("Expected path after 'from'")
    condition = None
    if i < len(tokens) and tokens[i].lower() in _FILTER_CLAUSES:
        i += 1
        condition_tokens = []
        while (
            i < len(tokens)
            and tokens[i].lower() not in ["sort", "group", "having", "limit"]
            and not _is_order_by(tokens, i)
            and not _is_offset_clause(tokens, i)
        ):
            condition_tokens.append(tokens[i])
            i += 1
        if not condition_tokens:
            raise ValueError("Expected a condition after 'where' or 'if'")
        condition = parse_condition_string(" ".join(condition_tokens))
    group_by = None
    if i < len(tokens) and tokens[i].lower() == "group":
        i += 1
        if i < len(tokens) and tokens[i].lower() == "by":
            i += 1
            group_by_fields = []
            expecting_field = True
            while (
                i < len(tokens)
                and tokens[i].lower() not in ["sort", "having", "from", "limit"]
                and not _is_order_by(tokens, i)
                and not _is_offset_clause(tokens, i)
            ):
                if tokens[i] == ",":
                    if expecting_field:
                        raise ValueError("Expected field before comma in 'group by'")
                    i += 1
                    expecting_field = True
                    continue
                if expecting_field:
                    field_token, _ = _quoted_field(tokens[i])
                    group_by_fields.append(field_token)
                    expecting_field = False
                else:
                    raise ValueError("Expected comma between 'group by' fields")
                i += 1
            if expecting_field:
                raise ValueError("Expected field(s) after 'group by'")
            group_by = group_by_fields
        else:
            raise ValueError("Expected 'by' after 'group'")
    having = None
    if i < len(tokens) and tokens[i].lower() == "having":
        if not group_by:
            raise ValueError("HAVING clause can only be used with GROUP BY")
        i += 1
        having_tokens = []
        while (
            i < len(tokens)
            and tokens[i].lower() not in ["sort", "from", "limit"]
            and not _is_order_by(tokens, i)
            and not _is_offset_clause(tokens, i)
        ):
            having_tokens.append(tokens[i])
            i += 1
        if not having_tokens:
            raise ValueError("Expected a condition after 'having'")
        having = " ".join(having_tokens)
    if i < len(tokens) and tokens[i].lower() == "from":
        i += 1
        if (
            i < len(tokens)
            and tokens[i].lower() not in ["sort", "limit"]
            and not _is_order_by(tokens, i)
            and not _is_offset_clause(tokens, i)
        ):
            from_path = tokens[i]
            i += 1
        else:
            raise ValueError("Expected path after 'from'")
    order_by = None
    sort_direction = "asc"
    limit = None
    offset = None
    if i < len(tokens) and (tokens[i].lower() == "sort" or _is_order_by(tokens, i)):
        sort_keyword = "order by" if _is_order_by(tokens, i) else "sort"
        i += 2 if sort_keyword == "order by" else 1
        sort_specs: list[tuple[str, str]] = []
        while True:
            if (
                i == len(tokens)
                or tokens[i].lower() in _SELECT_CLAUSES
                or _is_offset_clause(tokens, i)
                or tokens[i] == ","
            ):
                raise ValueError(f"Expected field after '{sort_keyword}'")
            field_token, _ = _quoted_field(tokens[i])
            i += 1
            direction = "asc"
            if i < len(tokens) and tokens[i].lower() in ["desc", "asc"]:
                direction = tokens[i].lower()
                i += 1
            sort_specs.append((field_token, direction))
            if i < len(tokens) and tokens[i] == ",":
                i += 1
                continue
            break
        if len(sort_specs) == 1:
            order_by, sort_direction = sort_specs[0]
        else:
            order_by = tuple(sort_specs)
            sort_direction = sort_specs[0][1]
        if i < len(tokens) and tokens[i].isdigit():
            limit = tokens[i]
            i += 1
        if i < len(tokens) and tokens[i].lower() == "from":
            i += 1
            if i < len(tokens):
                from_path = tokens[i]
                i += 1
            else:
                raise ValueError("Expected path after 'from'")
    if from_path is None and i < len(tokens) and tokens[i].lower() == "from":
        i += 1
        if i < len(tokens):
            from_path = tokens[i]
            i += 1
        else:
            raise ValueError("Expected path after 'from'")
    # Standalone LIMIT and/or OFFSET (either order)
    while i < len(tokens) and tokens[i].lower() in {"limit", "offset"}:
        clause = tokens[i].lower()
        i += 1
        if i < len(tokens) and tokens[i].isdigit():
            if clause == "limit":
                limit = tokens[i]
            else:
                offset = tokens[i]
            i += 1
        else:
            raise ValueError(f"Expected number after '{clause}'")
    if offset is not None:
        start = int(offset)
        if limit is not None:
            limit = f"{start}:{start + int(limit)}"
        else:
            limit = f"{start}:"
    if i < len(tokens):
        raise ValueError(f"Unexpected token {tokens[i]!r} at position {i}")
    return (
        fields,
        condition,
        group_by,
        having,
        order_by,
        sort_direction,
        limit,
        from_path,
        distinct,
    )
