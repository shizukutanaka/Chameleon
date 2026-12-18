"""Shape validation for workflow-level collection fields.

`tasks` is the ordered collection of task definitions; `conditions` and
`metadata` are object-valued workflow fields whose executors dereference them
with `.get`. Malformed collection values used either to crash inside iteration
or attribute access, or (for empty strings/dicts) to be mistaken for an empty
workflow. These tests pin collection-level rejection at the loading boundary
while preserving valid list/tuple/iterator inputs and documented defaults.
"""

import json

import pytest

import batch_automation as ba


def _valid_task():
    return {
        "id": "sqrt",
        "function": {"type": "builtin", "module": "math", "name": "sqrt"},
        "inputs": {"x": 16},
    }


def _config(**overrides):
    config = {"id": "workflow", "tasks": [_valid_task()]}
    config.update(overrides)
    return config


@pytest.mark.parametrize(
    "tasks",
    [
        None,
        3,
        1.5,
        True,
        "",
        "bad",
        b"",
        b"bad",
        {},
        {"x": _valid_task()},
        bytearray(),
        memoryview(b""),
        set(),
        frozenset(),
    ],
)
def test_tasks_collection_wrong_shape_is_rejected_before_element_validation(tasks):
    with pytest.raises(ValueError, match=r"field 'tasks'.*array") as excinfo:
        ba.WorkflowBuilder().from_dict(_config(tasks=tasks))

    assert type(tasks).__name__ in str(excinfo.value)


@pytest.mark.parametrize(
    "tasks",
    [
        [],
        [_valid_task()],
        (_valid_task(),),
    ],
)
def test_tasks_valid_array_shapes_still_load(tasks):
    workflow = ba.WorkflowBuilder().from_dict(_config(tasks=tasks))

    assert len(workflow.tasks) == len(tasks)


def test_tasks_iterator_shape_still_loads():
    workflow = ba.WorkflowBuilder().from_dict(
        _config(tasks=(task for task in [_valid_task()]))
    )

    assert len(workflow.tasks) == 1
    assert workflow.tasks[0].id == "sqrt"


def test_missing_tasks_collection_still_uses_the_empty_default():
    workflow = ba.WorkflowBuilder().from_dict({"id": "workflow"})

    assert workflow.tasks == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("conditions", None),
        ("conditions", []),
        ("conditions", [1]),
        ("conditions", ""),
        ("conditions", "bad"),
        ("conditions", 3),
        ("conditions", True),
        ("metadata", None),
        ("metadata", []),
        ("metadata", [1]),
        ("metadata", ""),
        ("metadata", "bad"),
        ("metadata", 3),
        ("metadata", True),
    ],
)
def test_object_valued_workflow_collections_reject_non_objects(field, value):
    with pytest.raises(ValueError, match=rf"field '{field}'.*object") as excinfo:
        ba.WorkflowBuilder().from_dict(_config(**{field: value}))

    assert type(value).__name__ in str(excinfo.value)


@pytest.mark.parametrize("field", ["conditions", "metadata"])
def test_object_valued_workflow_collections_accept_missing_and_empty_objects(field):
    missing = ba.WorkflowBuilder().from_dict(_config())
    present = ba.WorkflowBuilder().from_dict(_config(**{field: {}}))

    assert getattr(missing, field) == {}
    assert getattr(present, field) == {}


@pytest.mark.parametrize(
    "condition",
    [None, [], [1], "", "bad", 0, 3, False, True],
)
def test_condition_entries_must_be_objects(condition):
    with pytest.raises(
        ValueError, match=r"field 'conditions'.*entry.*object"
    ) as excinfo:
        ba.WorkflowBuilder().from_dict(_config(conditions={"sqrt": condition}))

    assert type(condition).__name__ in str(excinfo.value)


@pytest.mark.parametrize(
    "condition",
    [{}, {"type": "simple", "task_id": "sqrt"}],
)
def test_valid_condition_entries_still_load(condition):
    workflow = ba.WorkflowBuilder().from_dict(
        _config(conditions={"sqrt": condition})
    )

    assert workflow.conditions == {"sqrt": condition}


@pytest.mark.parametrize(
    "payload",
    [
        '{"id": "w", "tasks": null}',
        '{"id": "w", "tasks": 3}',
        '{"id": "w", "tasks": {}}',
        '{"id": "w", "tasks": ""}',
    ],
)
def test_json_loader_uses_the_same_tasks_collection_validation(tmp_path, payload):
    path = tmp_path / "workflow.json"
    path.write_text(payload, encoding="utf-8")

    with pytest.raises(ValueError, match=r"field 'tasks'.*array"):
        ba.WorkflowBuilder().from_json(str(path))


def test_json_loader_still_accepts_a_valid_tasks_array(tmp_path):
    path = tmp_path / "workflow.json"
    path.write_text(json.dumps(_config()), encoding="utf-8")

    workflow = ba.WorkflowBuilder().from_json(str(path))

    assert len(workflow.tasks) == 1
    assert workflow.tasks[0].id == "sqrt"
