"""Labels of the structural tree (decision D3).

The values are shared with the C# version so trees from both versions can be
compared. Labels marked as new do not exist in the C# version yet.
"""

from enum import StrEnum


class Label(StrEnum):
    START = "START"

    # Shared with the C# version.
    CLASS = "CLASS_NODE"
    METHOD = "METHOD_NODE"
    LOCAL_FUNCTION = "LOCAL_FUNCTION_NODE"
    CONDITIONAL = "CONDITIONAL_NODE"
    LOOP = "LOOP_NODE"
    LAMBDA = "LAMBDA_NODE"

    # New in the Python version.
    FUNCTION = "FUNCTION_NODE"
    ELSE = "ELSE_NODE"
    CASE = "CASE_NODE"
    TRY = "TRY_NODE"
    EXCEPT = "EXCEPT_NODE"
    FINALLY = "FINALLY_NODE"
    WITH = "WITH_NODE"
    RETURN = "RETURN_NODE"
    BREAK = "BREAK_NODE"
    CONTINUE = "CONTINUE_NODE"
    RAISE = "RAISE_NODE"
    YIELD = "YIELD_NODE"
