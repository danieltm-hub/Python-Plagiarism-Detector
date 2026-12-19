from textwrap import dedent

from plagio.builder import build_tree
from plagio.units import MODULE_UNIT_NAME, extract_units


def units_of(code: str, min_size: int = 1) -> dict[str, str]:
    root = build_tree(dedent(code))
    return {unit.name: unit.tree.to_sexpr() for unit in extract_units(root, min_size=min_size)}


def test_functions_and_methods_are_units_with_qualified_names():
    code = """
        class Shop:
            def buy(self, item):
                if item:
                    return item

        def main():
            for x in xs:
                pass
    """
    assert units_of(code) == {
        MODULE_UNIT_NAME: "START",
        "Shop.buy": "METHOD_NODE(CONDITIONAL_NODE(RETURN_NODE))",
        "main": "FUNCTION_NODE(LOOP_NODE)",
    }


def test_module_unit_keeps_code_outside_functions():
    code = """
        def helper():
            pass

        for x in xs:
            if x:
                helper()
    """
    units = units_of(code)
    assert units[MODULE_UNIT_NAME] == "START(LOOP_NODE(CONDITIONAL_NODE))"


def test_nested_definitions_stay_inside_their_unit():
    code = """
        def outer():
            def inner():
                pass

            class Local:
                def method(self):
                    pass

            return lambda: 1
    """
    assert units_of(code) == {
        MODULE_UNIT_NAME: "START",
        "outer": (
            "FUNCTION_NODE(LOCAL_FUNCTION_NODE, CLASS_NODE(METHOD_NODE), RETURN_NODE(LAMBDA_NODE))"
        ),
    }


def test_empty_classes_are_dropped_but_class_level_structure_is_kept():
    code = """
        class Empty:
            def method(self):
                pass

        class WithBody:
            table = [x for x in range(3)]

            def method(self):
                pass
    """
    units = units_of(code)
    assert units[MODULE_UNIT_NAME] == "START(CLASS_NODE(LOOP_NODE))"
    assert set(units) == {MODULE_UNIT_NAME, "Empty.method", "WithBody.method"}


def test_function_inside_a_conditional_is_a_unit():
    code = """
        if flag:
            def f():
                while True:
                    pass
    """
    assert units_of(code) == {
        MODULE_UNIT_NAME: "START(CONDITIONAL_NODE)",
        "f": "FUNCTION_NODE(LOOP_NODE)",
    }


def test_small_units_are_dropped_by_default():
    code = """
        class Point:
            def x(self):
                return self._x

            def norm(self):
                if self._x:
                    return abs(self._x)
                return 0
    """
    root = build_tree(dedent(code))
    names = [unit.name for unit in extract_units(root)]
    # Module unit (1 node) and the getter (2 nodes) are under the default of 3.
    assert names == ["Point.norm"]


def test_unit_keeps_file_and_size():
    root = build_tree("def f():\n    for x in xs:\n        break\n")
    (unit,) = extract_units(root, file="a/main.py")
    assert (unit.file, unit.size) == ("a/main.py", 3)
