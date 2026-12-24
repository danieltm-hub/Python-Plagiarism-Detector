import hashlib
from collections import Counter
from textwrap import dedent

from plagio.builder import build_tree_from, parse_source
from plagio.dataflow import MODULE_KEY, DataGraph, build_data_graphs
from plagio.units import extract_units


def graphs(code: str) -> dict[int, DataGraph]:
    return build_data_graphs(parse_source(dedent(code).lstrip("\n")))


def described(graph: DataGraph) -> tuple[list[str], set[tuple[str, str]]]:
    """Labels, and edges as (label@line, label@line), easy to read in asserts."""
    names = [f"{label}@{line}" for label, line in zip(graph.labels, graph.lines, strict=True)]
    return names, {(names[s], names[t]) for s, t in graph.edges}


def test_definitions_point_to_their_uses() -> None:
    (graph,) = graphs(
        """
        def area(w, h):
            result = w * h
            return result
        """
    ).values()

    names, edges = described(graph)
    assert names == ["PARAM@1", "PARAM@1", "ASSIGN@2", "RETURN@3"]
    assert edges == {("PARAM@1", "ASSIGN@2"), ("ASSIGN@2", "RETURN@3")}


def test_renaming_variables_gives_the_same_graph() -> None:
    original = graphs("def f(xs):\n    total = 0\n    for x in xs:\n        total += x\n")
    renamed = graphs("def g(items):\n    acc = 0\n    for it in items:\n        acc += it\n")

    (a,) = original.values()
    (b,) = renamed.values()
    assert (a.labels, a.edges) == (b.labels, b.edges)
    assert a.features == b.features


def test_augmented_assignment_reads_the_previous_definition() -> None:
    (graph,) = graphs(
        """
        def count(xs):
            total = 0
            for x in xs:
                total += x
            return total
        """
    ).values()

    _, edges = described(graph)
    assert ("ASSIGN@2", "AUG_ASSIGN@4") in edges
    assert ("FOR@3", "AUG_ASSIGN@4") in edges
    assert ("AUG_ASSIGN@4", "RETURN@5") in edges


def test_compound_statement_headers_are_nodes() -> None:
    (graph,) = graphs(
        """
        def f(path, limit):
            with open(path) as handle:
                data = handle.read()
            while limit:
                limit = limit - 1
            if data:
                print(data)
        """
    ).values()

    names, edges = described(graph)
    assert names == [
        "PARAM@1", "PARAM@1", "WITH@2", "ASSIGN@3", "WHILE@4", "ASSIGN@5", "IF@6", "CALL@7",
    ]  # fmt: skip
    assert ("PARAM@1", "WITH@2") in edges
    assert ("WITH@2", "ASSIGN@3") in edges
    assert ("ASSIGN@3", "IF@6") in edges
    assert ("ASSIGN@3", "CALL@7") in edges


def test_statements_without_logic_are_left_out() -> None:
    (graph,) = graphs(
        '''
        import os
        from math import pi

        def f(r):
            """Docstring."""
            global counter
            pass
            ...
            return pi * r * r + len(os.sep)
        '''
    ).values()

    assert graph.labels == ("PARAM", "RETURN")
    assert graph.edges == ((0, 1),)


def test_calls_and_other_expressions() -> None:
    (graph,) = graphs(
        """
        async def f(x):
            print(x)
            await fetch(x)
            x + 1
        """
    ).values()

    assert graph.labels == ("PARAM", "CALL", "CALL", "EXPR")


def test_units_are_keyed_by_the_line_of_their_def() -> None:
    result = graphs(
        """
        LIMIT = 10

        class Shop:
            rate = 3

            @staticmethod
            def buy(n):
                return n * LIMIT

        def main():
            def helper(y):
                return y
            return helper(LIMIT)
        """
    )

    assert set(result) == {MODULE_KEY, 7, 10}
    module_names, _ = described(result[MODULE_KEY])
    assert module_names == ["ASSIGN@1", "CLASS@3", "ASSIGN@4"]
    # The nested function is part of its unit: its definition and parameter.
    names, edges = described(result[10])
    assert names == ["DEF@11", "PARAM@11", "RETURN@12", "RETURN@13"]
    assert edges == {("PARAM@11", "RETURN@12"), ("DEF@11", "RETURN@13")}
    # LIMIT is defined in the module unit: edges between units are dropped.
    assert result[7].edges == ((0, 1),)


def test_no_self_loops() -> None:
    (graph,) = graphs(
        "def f(xs):\n    squares = [x * x for x in xs]\n    return squares\n"
    ).values()

    assert all(source != target for source, target in graph.edges)
    assert graph.labels == ("PARAM", "ASSIGN", "RETURN")


def test_units_carry_their_graphs() -> None:
    code = dedent(
        """\
        def area(w, h):
            if w > 0:
                return w * h
            return 0

        for line in open("data.txt"):
            print(line)
        """
    )
    parsed = parse_source(code)

    module, area = extract_units(build_tree_from(parsed), "a.py", 1, build_data_graphs(parsed))

    assert area.name == "area"
    assert area.graph.labels == ("PARAM", "PARAM", "IF", "RETURN", "RETURN")
    assert module.graph.labels == ("FOR", "CALL")


def test_features_are_stable_between_processes() -> None:
    graph = DataGraph(("PARAM", "RETURN"), (1, 2), ((0, 1),))

    # BLAKE2 digests, not the salted built-in hash(): the same in every run.
    def digest(text: str) -> str:
        return hashlib.blake2b(text.encode(), digest_size=8).hexdigest()

    param_1, return_1 = digest("PARAM||RETURN"), digest("RETURN|PARAM|")
    param_2 = digest(f"{param_1}||{return_1}")
    return_2 = digest(f"{return_1}|{param_1}|")
    assert graph.features == Counter(["PARAM", "RETURN", param_1, return_1, param_2, return_2])
