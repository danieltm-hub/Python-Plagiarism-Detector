from textwrap import dedent

import libcst as cst
import pytest

from plagio.builder import build_tree


def sexpr(code: str) -> str:
    return build_tree(dedent(code)).to_sexpr()


def test_empty_module_is_only_the_root():
    assert sexpr("") == "START"


def test_statements_without_structure_are_ignored():
    assert sexpr("x = 1\nprint(x)\n") == "START"


def test_sample_from_csharp_program():
    # Program.cs of the C# version, translated to Python.
    code = """
        class Test:
            def method(self):
                x = 0
                if x > 0:
                    z = 3
                else:
                    z = 4
                if x < 1:
                    z = z + 1
                else:
                    z = z - 1
                y = x + 1
                x = y * 2
                print(x)
    """
    assert sexpr(code) == (
        "START(CLASS_NODE(METHOD_NODE(CONDITIONAL_NODE(ELSE_NODE), CONDITIONAL_NODE(ELSE_NODE))))"
    )


def test_if_else_differs_from_nested_if():
    if_else = """
        if a:
            pass
        else:
            pass
    """
    nested_if = """
        if a:
            if b:
                pass
    """
    assert sexpr(if_else) == "START(CONDITIONAL_NODE(ELSE_NODE))"
    assert sexpr(nested_if) == "START(CONDITIONAL_NODE(CONDITIONAL_NODE))"


def test_elif_is_normalised_as_else_if():
    with_elif = """
        if a:
            pass
        elif b:
            pass
        else:
            pass
    """
    with_else_if = """
        if a:
            pass
        else:
            if b:
                pass
            else:
                pass
    """
    expected = "START(CONDITIONAL_NODE(ELSE_NODE(CONDITIONAL_NODE(ELSE_NODE))))"
    assert sexpr(with_elif) == expected
    assert sexpr(with_else_if) == expected


def test_function_kinds_depend_on_enclosing_definition():
    code = """
        def top():
            def helper():
                pass

            class Local:
                def method(self):
                    pass

        if flag:
            def conditional():
                pass
    """
    assert sexpr(code) == (
        "START(FUNCTION_NODE(LOCAL_FUNCTION_NODE, CLASS_NODE(METHOD_NODE)), "
        "CONDITIONAL_NODE(FUNCTION_NODE))"
    )


def test_comprehension_has_the_same_tree_as_the_loop():
    comprehension = """
        def f(xs):
            result = [g(x) for x in xs if x]
    """
    loop = """
        def f(xs):
            result = []
            for x in xs:
                if x:
                    result.append(g(x))
    """
    expected = "START(FUNCTION_NODE(LOOP_NODE(CONDITIONAL_NODE)))"
    assert sexpr(comprehension) == expected
    assert sexpr(loop) == expected


def test_nested_comprehension_and_element_position():
    assert sexpr("[x for a in A for b in B if c]") == (
        "START(LOOP_NODE(LOOP_NODE(CONDITIONAL_NODE)))"
    )
    # The element is evaluated inside the innermost loop/condition.
    assert sexpr("[(lambda: a) for a in A if a]") == (
        "START(LOOP_NODE(CONDITIONAL_NODE(LAMBDA_NODE)))"
    )


def test_all_comprehension_kinds_are_loops():
    code = """
        a = [x for x in xs]
        b = {x for x in xs}
        c = {k: (lambda: v) for k, v in items}
        d = sum(x for x in xs)
    """
    assert sexpr(code) == "START(LOOP_NODE, LOOP_NODE, LOOP_NODE(LAMBDA_NODE), LOOP_NODE)"


def test_try_with_all_clauses():
    code = """
        try:
            pass
        except ValueError:
            pass
        except Exception:
            pass
        else:
            pass
        finally:
            pass
    """
    assert sexpr(code) == "START(TRY_NODE(EXCEPT_NODE, EXCEPT_NODE, ELSE_NODE, FINALLY_NODE))"


def test_match_cases():
    code = """
        match command:
            case "go":
                pass
            case _:
                pass
    """
    assert sexpr(code) == "START(CONDITIONAL_NODE(CASE_NODE, CASE_NODE))"


def test_jumps_and_loop_else():
    code = """
        def f(xs):
            for x in xs:
                if x:
                    continue
                break
            else:
                raise ValueError
            while True:
                yield 1
            return 2
    """
    assert sexpr(code) == (
        "START(FUNCTION_NODE("
        "LOOP_NODE(CONDITIONAL_NODE(CONTINUE_NODE), BREAK_NODE, ELSE_NODE(RAISE_NODE)), "
        "LOOP_NODE(YIELD_NODE), "
        "RETURN_NODE))"
    )


def test_async_forms_use_the_same_labels():
    sync = """
        def f():
            with a:
                for x in xs:
                    pass
    """
    asynchronous = """
        async def f():
            async with a:
                async for x in xs:
                    pass
    """
    expected = "START(FUNCTION_NODE(WITH_NODE(LOOP_NODE)))"
    assert sexpr(sync) == expected
    assert sexpr(asynchronous) == expected


def test_decorators_and_annotations_are_ignored():
    code = """
        @register(lambda: 1)
        def f(x: int = 0) -> int:
            y: int = 1
    """
    assert sexpr(code) == "START(FUNCTION_NODE)"


def test_lambda_with_ternary():
    assert sexpr("f = lambda x: x if x else 0") == "START(LAMBDA_NODE(CONDITIONAL_NODE))"


def test_children_keep_source_order():
    code = """
        def f():
            while a:
                pass
            if b:
                pass
            for c in d:
                pass
    """
    assert sexpr(code) == "START(FUNCTION_NODE(LOOP_NODE, CONDITIONAL_NODE, LOOP_NODE))"


def test_nodes_record_source_lines():
    code = dedent(
        """\
        import os

        @decorator
        def f():
            if a:
                return 1
            return 2
        """
    )
    root = build_tree(code)
    function = root.children[0]
    conditional = function.children[0]
    assert (root.start_line, root.end_line) == (1, 7)
    # The decorator is not part of the function's range.
    assert (function.start_line, function.end_line) == (4, 7)
    assert (conditional.start_line, conditional.end_line) == (5, 6)


def test_classes_and_functions_keep_their_names():
    code = """
        class Shop:
            def buy(self):
                def helper():
                    pass

        def main():
            pass
    """
    root = build_tree(dedent(code))
    shop, main = root.children
    buy = shop.children[0]
    assert (shop.name, buy.name, buy.children[0].name, main.name) == (
        "Shop",
        "buy",
        "helper",
        "main",
    )


def test_bytes_honour_the_encoding_cookie():
    source = "# -*- coding: latin-1 -*-\ndef f():\n    return 'ñ'\n".encode("latin-1")
    assert build_tree(source).to_sexpr() == "START(FUNCTION_NODE(RETURN_NODE))"


def test_syntax_error_is_raised():
    with pytest.raises(cst.ParserSyntaxError):
        build_tree("def broken(:\n")
