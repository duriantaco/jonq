from __future__ import annotations

from dataclasses import dataclass
import json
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
    Predicate,
)
from jonq.tokenizer import Token, TokenType, tokenize_with_lexer


_QUOTED_KEY = re.compile(r'"(?:[^"\\]|\\.)*"' r"|'(?:[^'\\]|\\.)*'")
_NUM_RE = re.compile(r"^[+-]?(?:(?:\d+(?:\.\d*)?)|(?:\.\d+))(?:[eE][+-]?\d+)?$")

AGGREGATE_FUNCTIONS = frozenset({"count", "sum", "avg", "min", "max"})
MULTI_ARG_FUNCTIONS = frozenset(
    {"coalesce", "if_null", "default", "join", "split", "replace", "substr"}
)
SCALAR_FUNCTIONS = frozenset(
    {
        "upper", "lower", "length", "round", "abs", "ceil", "floor",
        "int", "float", "str", "string", "to_number", "to_string",
        "keys", "values", "type", "trim", "reverse", "sort", "unique",
        "flatten", "not_null", "to_entries", "from_entries",
        "todate", "fromdate", "date", "timestamp",
        "ltrim", "rtrim", "tojson", "fromjson",
    }
)
KNOWN_FUNCTIONS = AGGREGATE_FUNCTIONS | MULTI_ARG_FUNCTIONS | SCALAR_FUNCTIONS

_COMPARISON_OPS = frozenset({"=", "==", "!=", "<", "<=", ">", ">="})
_PREDICATE_BOUNDARY_WORDS = frozenset({"and", "or", "then", "else", "end", "when"})


def decode_quoted_key(value: str) -> str:
    if value.startswith('"'):
        return json.loads(value)
    return re.sub(r"\\(['\\])", r"\1", value[1:-1])


@dataclass(frozen=True)
class _Tok:
    kind: TokenType
    value: str
    pos: int


def _lex_tokens(text: str) -> list[_Tok]:
    raw: list[Token] = tokenize_with_lexer(text, with_positions=True)
    merged: list[_Tok] = []
    i = 0
    while i < len(raw):
        tok = raw[i]
        # Merge `=` followed immediately by `=` into `==`.
        if (
            tok.type == TokenType.OPERATOR
            and tok.value == "="
            and i + 1 < len(raw)
            and raw[i + 1].type == TokenType.OPERATOR
            and raw[i + 1].value == "="
        ):
            merged.append(_Tok(TokenType.OPERATOR, "==", tok.position))
            i += 2
            continue

        # Merge adjacent quoted path segments such as `user."first name"` or `[]."arr.key"`.
        if merged:
            prev = merged[-1]
            if (
                prev.kind == TokenType.IDENTIFIER
                and prev.value.endswith(".")
                and tok.type == TokenType.STRING
            ) or (
                prev.kind in {TokenType.STRING, TokenType.IDENTIFIER}
                and prev.value.endswith(('"', "'"))
                and tok.type == TokenType.IDENTIFIER
                and tok.value.startswith((".", "["))
            ):
                merged[-1] = _Tok(TokenType.IDENTIFIER, prev.value + tok.value, prev.pos)
                i += 1
                continue

        # Split unary minus off non-numeric identifiers such as `-age` or `-profile.age`,
        # while keeping negative numbers (`-3.5e2`) and hyphenated keys (`first-name`) intact.
        if (
            tok.type == TokenType.IDENTIFIER
            and len(tok.value) > 1
            and tok.value.startswith("-")
            and not _NUM_RE.fullmatch(tok.value)
        ):
            merged.append(_Tok(TokenType.OPERATOR, "-", tok.position))
            merged.append(_Tok(TokenType.IDENTIFIER, tok.value[1:], tok.position + 1))
            i += 1
            continue

        merged.append(_Tok(tok.type, tok.value, tok.position))
        i += 1
    return merged


def _contains_aggregate_expr(expr: Expression) -> bool:
    if expr.type == ExprType.AGGREGATION:
        return True
    if expr.type == ExprType.CASE:
        for cond, val in expr.args or ():
            if isinstance(cond, (Condition, AndCondition, OrCondition, NotCondition, BetweenCondition, InCondition)):
                if _predicate_contains_aggregate(cond):
                    return True
            if isinstance(val, Expression) and _contains_aggregate_expr(val):
                return True
        if isinstance(expr.value, Expression) and _contains_aggregate_expr(expr.value):
            return True
        return False
    return any(
        _contains_aggregate_expr(arg)
        for arg in (expr.args or ())
        if isinstance(arg, Expression)
    )


def _predicate_contains_aggregate(pred: Predicate) -> bool:
    if isinstance(pred, (AndCondition, OrCondition)):
        return _predicate_contains_aggregate(pred.left) or _predicate_contains_aggregate(pred.right)
    if isinstance(pred, NotCondition):
        return _predicate_contains_aggregate(pred.condition)
    if isinstance(pred, (BetweenCondition, InCondition)):
        if isinstance(pred.field, Expression) and _contains_aggregate_expr(pred.field):
            return True
        if isinstance(pred, BetweenCondition):
            for bound in (pred.low, pred.high):
                if isinstance(bound, Expression) and _contains_aggregate_expr(bound):
                    return True
        return False
    return _contains_aggregate_expr(pred.expr)


class _RecursiveDescentParser:
    def __init__(
        self,
        source: str,
        tokens: list[_Tok],
        *,
        allow_aggregates: bool = True,
        allow_alias_arithmetic: bool = False,
    ) -> None:
        self.source = source
        self.tokens = tokens
        self.pos = 0
        self.allow_aggregates = allow_aggregates
        self.allow_alias_arithmetic = allow_alias_arithmetic

    def _peek(self, offset: int = 0) -> _Tok | None:
        idx = self.pos + offset
        return self.tokens[idx] if 0 <= idx < len(self.tokens) else None

    def _advance(self) -> _Tok:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def _at_end(self) -> bool:
        return self.pos >= len(self.tokens)

    def _error(self, message: str, tok: _Tok | None = None) -> ValueError:
        if tok is not None:
            return ValueError(f"{message} at column {tok.pos + 1}")
        return ValueError(message)

    def _match_word(self, *words: str) -> _Tok | None:
        tok = self._peek()
        if tok is not None and tok.kind != TokenType.STRING and tok.value.lower() in words:
            return self._advance()
        return None

    def _peek_word(self, *words: str, offset: int = 0) -> bool:
        tok = self._peek(offset)
        return tok is not None and tok.kind != TokenType.STRING and tok.value.lower() in words

    def _expect_punct(self, ch: str) -> _Tok:
        tok = self._peek()
        if tok is None or tok.value != ch:
            raise self._error(f"Expected '{ch}'", tok)
        return self._advance()

    # ------------------------------------------------------------------
    # Predicate grammar: OR -> AND -> NOT -> comparison / grouped
    # ------------------------------------------------------------------

    def parse_predicate(self) -> Predicate:
        if self._at_end():
            raise ValueError("Expected condition")
        pred = self._parse_or()
        return pred

    def _parse_or(self) -> Predicate:
        left = self._parse_and()
        while self._match_word("or"):
            right = self._parse_and()
            left = OrCondition(left, right)
        return left

    def _parse_and(self) -> Predicate:
        left = self._parse_not()
        while self._match_word("and"):
            right = self._parse_not()
            left = AndCondition(left, right)
        return left

    def _parse_not(self) -> Predicate:
        if self._peek_word("not"):
            # `not` binds tighter than `and` and looser than comparisons.
            self._advance()
            return NotCondition(self._parse_not())
        return self._parse_comparison()

    def _parse_comparison(self) -> Predicate:
        # Handle parenthesized predicates like `(a = 1 or b = 2) and c = 3`
        # without breaking parenthesized arithmetic like `(a + b) * 2 > 10`.
        if self._peek() is not None and self._peek().value == "(":
            saved = self.pos
            self._advance()
            try:
                inner = self._parse_or()
                if self._peek() is not None and self._peek().value == ")":
                    self._advance()
                    nxt = self._peek()
                    if nxt is None or nxt.value == ")" or (
                        nxt.kind != TokenType.STRING and nxt.value.lower() in _PREDICATE_BOUNDARY_WORDS
                    ):
                        return inner
            except ValueError:
                pass
            self.pos = saved

        left = self._parse_additive(field_position=True)

        # IS [NOT] NULL
        if self._peek_word("is"):
            self._advance()
            negated = bool(self._match_word("not"))
            if not self._match_word("null"):
                raise self._error("Expected 'null' after 'is'", self._peek())
            op = "!=" if negated else "=="
            return Condition(
                Expression(ExprType.BINARY_CONDITION, op, [left, Expression(ExprType.LITERAL, "null")])
            )

        # Optional infix `not` before between / in / like / ilike / matches / ~ / contains
        infix_not = False
        if self._peek_word("not") and (
            self._peek_word("between", "in", "like", "ilike", "matches", "contains", offset=1)
            or (self._peek(1) is not None and self._peek(1).value == "~")
        ):
            self._advance()
            infix_not = True

        # [NOT] BETWEEN low AND high
        if self._peek_word("between"):
            self._advance()
            low_expr = self._parse_additive(field_position=False)
            if not self._match_word("and"):
                raise self._error("Expected 'and' in BETWEEN condition", self._peek())
            high_expr = self._parse_additive(field_position=False)
            field_val = left.value if left.type == ExprType.FIELD else left
            low_val = low_expr.value if low_expr.type == ExprType.LITERAL else low_expr
            high_val = high_expr.value if high_expr.type == ExprType.LITERAL else high_expr
            cond: Predicate = BetweenCondition(field_val, low_val, high_val)
            return NotCondition(cond) if infix_not else cond

        # [NOT] IN (v1, v2, ...)
        if self._peek_word("in"):
            self._advance()
            self._expect_punct("(")
            values: list[str] = []
            if self._peek() is None or self._peek().value == ")":
                raise self._error("Expected at least one value inside IN (...)", self._peek())
            while True:
                item = self._parse_additive(field_position=False)
                if item.type == ExprType.LITERAL:
                    values.append(str(item.value))
                else:
                    raise self._error("IN expects a list of literal values", self._peek())
                if self._peek() is not None and self._peek().value == ",":
                    self._advance()
                    if self._peek() is None or self._peek().value == ")":
                        raise self._error("Expected value after ',' in IN list", self._peek())
                    continue
                break
            self._expect_punct(")")
            field_val = left.value if left.type == ExprType.FIELD else left
            cond = InCondition(field_val, values)
            return NotCondition(cond) if infix_not else cond

        # [NOT] LIKE / ILIKE / MATCHES / ~
        tok = self._peek()
        if tok is not None and (
            (tok.kind != TokenType.STRING and tok.value.lower() in {"like", "ilike", "matches"})
            or tok.value == "~"
        ):
            self._advance()
            op = "matches" if tok.value == "~" else tok.value.lower()
            pat_tok = self._peek()
            if pat_tok is None:
                raise self._error(f"Expected pattern after '{op}'")
            self._advance()
            if pat_tok.kind == TokenType.STRING:
                pattern = decode_quoted_key(pat_tok.value)
            else:
                pattern = pat_tok.value
            cond = Condition(
                Expression(
                    ExprType.BINARY_CONDITION,
                    op,
                    [left, Expression(ExprType.LITERAL, json.dumps(pattern))],
                )
            )
            return NotCondition(cond) if infix_not else cond

        # [NOT] CONTAINS
        if self._peek_word("contains"):
            self._advance()
            val_tok = self._peek()
            if val_tok is None:
                raise self._error("Expected value after 'contains'")
            self._advance()
            if val_tok.kind == TokenType.STRING:
                val_lit = json.dumps(decode_quoted_key(val_tok.value))
            elif _NUM_RE.fullmatch(val_tok.value):
                val_lit = json.dumps(val_tok.value)
            else:
                val_lit = json.dumps(val_tok.value)
            cond = Condition(
                Expression(
                    ExprType.BINARY_CONDITION,
                    "contains",
                    [left, Expression(ExprType.LITERAL, val_lit)],
                )
            )
            return NotCondition(cond) if infix_not else cond

        # Binary comparison: =, ==, !=, <, <=, >, >=
        if tok is not None and tok.kind == TokenType.OPERATOR and tok.value in _COMPARISON_OPS:
            self._advance()
            op = "==" if tok.value == "=" else tok.value
            right = self._parse_additive(field_position=False)
            return Condition(Expression(ExprType.BINARY_CONDITION, op, [left, right]))

        # Bare truthy expression (e.g. `where active` or `where not between and b = 1`)
        return Condition(left)

    # ------------------------------------------------------------------
    # Expression grammar: additive -> multiplicative -> unary -> primary
    # ------------------------------------------------------------------

    def parse_expression(self) -> Expression:
        if self._at_end():
            raise ValueError("Expected expression")
        return self._parse_additive(field_position=False)

    def _parse_additive(self, *, field_position: bool = False) -> Expression:
        left = self._parse_multiplicative(field_position=field_position)
        while True:
            tok = self._peek()
            if tok is not None and tok.kind == TokenType.OPERATOR and tok.value in {"+", "-", "||"}:
                self._advance()
                # If a bare quoted token was provisionally parsed as FIELD in field_position,
                # switch string concatenation LHS back if needed — keep quoted keys as fields
                # when double-quoted or allow `'a' || 'b'` when single-quoted.
                op = "+" if tok.value == "||" else tok.value
                right = self._parse_multiplicative(field_position=False)
                left = Expression(ExprType.OPERATION, op, [left, right])
            else:
                break
        return left

    def _parse_multiplicative(self, *, field_position: bool = False) -> Expression:
        left = self._parse_unary(field_position=field_position)
        while True:
            tok = self._peek()
            if tok is not None and tok.kind == TokenType.OPERATOR and tok.value in {"*", "/", "%"}:
                self._advance()
                right = self._parse_unary(field_position=False)
                left = Expression(ExprType.OPERATION, tok.value, [left, right])
            else:
                break
        return left

    def _parse_unary(self, *, field_position: bool = False) -> Expression:
        tok = self._peek()
        if tok is not None and tok.kind == TokenType.OPERATOR and tok.value == "-":
            self._advance()
            operand = self._parse_unary(field_position=False)
            if operand.type == ExprType.LITERAL and _NUM_RE.fullmatch(str(operand.value)):
                val = str(operand.value)
                return Expression(ExprType.LITERAL, val[1:] if val.startswith("-") else f"-{val}")
            return Expression(ExprType.UNARY, "-", [operand])
        return self._parse_primary(field_position=field_position)

    def _parse_primary(self, *, field_position: bool = False) -> Expression:
        tok = self._peek()
        if tok is None:
            raise ValueError("Expected value or expression")

        # CASE WHEN <pred> THEN <expr> [WHEN ...] [ELSE <expr>] END
        if tok.kind != TokenType.STRING and tok.value.lower() == "case":
            return self._parse_case()

        # Parenthesized sub-expression
        if tok.value == "(":
            self._advance()
            expr = self._parse_additive(field_position=False)
            self._expect_punct(")")
            return expr

        # Function call: <name>(...)
        nxt = self._peek(1)
        if (
            tok.kind in {TokenType.FUNCTION, TokenType.IDENTIFIER, TokenType.KEYWORD}
            and nxt is not None
            and nxt.value == "("
        ):
            return self._parse_function_call()

        # Quoted string or quoted field key
        if tok.kind == TokenType.STRING:
            self._advance()
            nxt_tok = self._peek()
            is_quoted_field = field_position and (
                self._next_is_predicate_operator()
                or nxt_tok is None
                or nxt_tok.value == ")"
                or self._peek_word("and", "or", "then", "else", "end")
                or (
                    tok.value.startswith('"')
                    and nxt_tok.kind == TokenType.OPERATOR
                    and nxt_tok.value in {"+", "-", "*", "/", "%"}
                )
            )
            if is_quoted_field:
                return Expression(ExprType.FIELD, tok.value)
            return Expression(ExprType.LITERAL, json.dumps(decode_quoted_key(tok.value)))

        # Numeric literal (including negative or scientific notation tokenized as IDENTIFIER)
        if tok.kind == TokenType.NUMBER or (
            tok.kind == TokenType.IDENTIFIER and _NUM_RE.fullmatch(tok.value)
        ):
            self._advance()
            return Expression(ExprType.LITERAL, tok.value)

        # Boolean / null literals
        if tok.kind != TokenType.STRING and tok.value.lower() in {"true", "false", "null"}:
            self._advance()
            return Expression(ExprType.LITERAL, tok.value.lower())

        # Field path (including contextual keywords like `between`, `order`, `offset`, `type`)
        if tok.kind in {TokenType.IDENTIFIER, TokenType.FUNCTION} or (
            tok.kind == TokenType.KEYWORD
            and tok.value.lower() not in {"and", "or", "not", "is", "in", "like", "ilike", "then", "else", "end", "when", "case"}
        ):
            self._advance()
            return Expression(ExprType.FIELD, tok.value)

        raise self._error(f"Unexpected token {tok.value!r}", tok)

    def _next_is_predicate_operator(self) -> bool:
        tok = self._peek()
        if tok is None:
            return False
        if tok.kind == TokenType.OPERATOR and tok.value in (_COMPARISON_OPS | {"~"}):
            return True
        if tok.kind != TokenType.STRING and tok.value.lower() in {
            "is", "in", "between", "like", "ilike", "matches", "contains", "not",
        }:
            return True
        return False

    def _parse_case(self) -> Expression:
        self._advance()  # consume `case`
        whens: list[tuple[Predicate, Expression]] = []
        else_expr: Expression | None = None
        while not self._at_end():
            if self._match_word("when"):
                cond = self._parse_or()
                if not self._match_word("then"):
                    raise self._error("Expected 'then' in CASE expression", self._peek())
                val = self._parse_additive(field_position=False)
                whens.append((cond, val))
            elif self._match_word("else"):
                else_expr = self._parse_additive(field_position=False)
                break
            elif self._peek_word("end"):
                break
            else:
                raise self._error("Expected 'when', 'else', or 'end' in CASE expression", self._peek())
        if not self._match_word("end"):
            raise self._error("Expected 'end' to close CASE expression", self._peek())
        if not whens:
            raise ValueError("CASE expression requires at least one WHEN ... THEN ... branch")
        return Expression(ExprType.CASE, else_expr, whens)

    def _parse_function_call(self) -> Expression:
        name_tok = self._advance()
        func = name_tok.value.lower()
        if func not in KNOWN_FUNCTIONS:
            raise self._error(f"Unknown function '{name_tok.value}'", name_tok)

        self._expect_punct("(")

        # Aggregate functions
        if func in AGGREGATE_FUNCTIONS:
            if not self.allow_aggregates:
                if self.allow_alias_arithmetic:
                    raise ValueError("HAVING must refer to selected aggregate aliases")
                if func == "count":
                    raise ValueError(
                        "Aggregate function 'count(...)' is not allowed in WHERE; "
                        "use length(...) for array size or HAVING with GROUP BY."
                    )
                raise ValueError(
                    f"Aggregate function '{func}(...)' is not allowed in WHERE; use HAVING with GROUP BY."
                )
            start_pos = self.pos
            depth = 1
            while not self._at_end() and depth > 0:
                t = self._advance()
                if t.kind == TokenType.PUNCTUATION and t.value == "(":
                    depth += 1
                elif t.kind == TokenType.PUNCTUATION and t.value == ")":
                    depth -= 1
            if depth != 0:
                raise self._error("Unclosed '(' in aggregate call", name_tok)
            inner_tokens = self.tokens[start_pos : self.pos - 1]
            if not inner_tokens:
                raise self._error(f"{func} requires an argument", name_tok)
            inner_text = " ".join(t.value for t in inner_tokens)
            # Validate inner operand eagerly unless it is `count(*)` or a single quoted key
            # like `sum("price)")` / `sum('unknown(price)')`.
            is_count_star = func == "count" and len(inner_tokens) == 1 and inner_tokens[0].value == "*"
            is_single_quoted = len(inner_tokens) == 1 and inner_tokens[0].kind == TokenType.STRING
            if not is_count_star and not is_single_quoted:
                sub = _RecursiveDescentParser(
                    inner_text,
                    inner_tokens,
                    allow_aggregates=True,
                )
                sub.parse_expression()
                if not sub._at_end():
                    extra = sub._peek()
                    raise sub._error(f"Unexpected token {extra.value!r} in {func}(...)", extra)
            return Expression(ExprType.AGGREGATION, func, [inner_text])

        # Parse comma-separated expression arguments
        args: list[Expression] = []
        raw_arg_spans: list[tuple[int, int]] = []
        if self._peek() is not None and self._peek().value != ")":
            while True:
                if self._peek() is None or self._peek().value in {",", ")"}:
                    raise ValueError(f"{func} requires nonempty arguments")
                arg_start = self.pos
                args.append(self._parse_additive(field_position=False))
                raw_arg_spans.append((arg_start, self.pos))
                if self._peek() is not None and self._peek().value == ",":
                    self._advance()
                    if self._peek() is None or self._peek().value == ")":
                        raise ValueError(f"{func} requires nonempty arguments")
                    continue
                break
        self._expect_punct(")")

        if func in {"coalesce", "if_null", "default"}:
            if not args:
                raise ValueError(f"{func} requires nonempty arguments")
            if func in {"if_null", "default"} and len(args) != 2:
                raise ValueError(f"{func} requires two arguments")
            return Expression(
                ExprType.FUNCTION, "coalesce" if func == "default" else func, args
            )

        if func in {"join", "split", "replace", "substr"}:
            expected = {"join": (2, 2), "split": (2, 2), "replace": (3, 3), "substr": (2, 3)}
            lo, hi = expected[func]
            if not (lo <= len(args) <= hi):
                req = f"{lo}" if lo == hi else f"{lo} or {hi}"
                raise ValueError(f"{func} requires {req} arguments")
            return Expression(ExprType.FUNCTION, func, args)

        # Single-argument scalar functions
        if len(args) != 1:
            raise ValueError(f"{func} requires exactly 1 argument, got {len(args)}")
        operand = args[0]
        # Scalar functions also accept quoted field names and numeric keys as field paths
        # when passed a single quoted token or single literal token.
        a_start, a_end = raw_arg_spans[0]
        if operand.type == ExprType.LITERAL and a_end - a_start == 1:
            raw_tok = self.tokens[a_start]
            if raw_tok.kind == TokenType.STRING:
                operand = Expression(ExprType.FIELD, raw_tok.value)
        return Expression(ExprType.FUNCTION, func, [operand])


def parse_expression_ast(expr_str: str) -> Expression:
    tokens = _lex_tokens(expr_str)
    if not tokens:
        raise ValueError("Expected expression")
    parser = _RecursiveDescentParser(expr_str, tokens, allow_aggregates=True)
    expr = parser.parse_expression()
    if not parser._at_end():
        tok = parser._peek()
        raise parser._error(f"Unexpected token {tok.value!r}", tok)
    return expr


def parse_predicate_ast(
    cond_str: str,
    *,
    allow_aggregates: bool = False,
    allow_alias_arithmetic: bool = False,
) -> Predicate:
    tokens = _lex_tokens(cond_str)
    if not tokens:
        raise ValueError("Expected value in condition")
    parser = _RecursiveDescentParser(
        cond_str,
        tokens,
        allow_aggregates=allow_aggregates,
        allow_alias_arithmetic=allow_alias_arithmetic,
    )
    pred = parser.parse_predicate()
    if not parser._at_end():
        tok = parser._peek()
        raise parser._error(f"Unexpected token {tok.value!r}", tok)
    if not allow_aggregates and _predicate_contains_aggregate(pred):
        if allow_alias_arithmetic:
            raise ValueError("HAVING must refer to selected aggregate aliases")
        raise ValueError(
            "Aggregate functions are not allowed in WHERE; use HAVING with GROUP BY."
        )
    return pred
