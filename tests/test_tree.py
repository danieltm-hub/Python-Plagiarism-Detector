from plagio.labels import Label
from plagio.tree import Node


def sample() -> Node:
    return Node(
        Label.START,
        1,
        10,
        [
            Node(Label.FUNCTION, 1, 5, [Node(Label.LOOP, 2, 3), Node(Label.RETURN, 5, 5)]),
            Node(Label.CONDITIONAL, 7, 8),
        ],
    )


def test_preorder_visits_parents_before_children_in_order():
    labels = [node.label for node in sample().preorder()]
    assert labels == [
        Label.START,
        Label.FUNCTION,
        Label.LOOP,
        Label.RETURN,
        Label.CONDITIONAL,
    ]


def test_size_counts_every_node():
    assert sample().size() == 5
    assert Node(Label.START, 1, 1).size() == 1


def test_render_uses_the_csharp_format():
    assert sample().render() == "\n".join(
        [
            "└── START",
            "    ├── FUNCTION_NODE",
            "    │   ├── LOOP_NODE",
            "    │   └── RETURN_NODE",
            "    └── CONDITIONAL_NODE",
        ]
    )
