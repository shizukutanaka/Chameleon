"""Shape validation for individual workflow task definitions.

The workflow builder's input is user-supplied JSON/YAML/Python data. A task
entry with the wrong shape used to fail inside attribute or key access as a
raw AttributeError/KeyError/TypeError. These tests pin the boundary contract:
the builder rejects malformed entries with a ValueError that identifies the
entry, while valid minimal and complete workflows keep loading.
"""

import pytest

import batch_automation as ba


def _valid_task():
    return {
        "id": "sqrt",
        "function": {"type": "builtin", "module": "math", "name": "sqrt"},
        "inputs": {"x": 16},
    }


def _config(*tasks):
    return {"id": "workflow", "tasks": list(tasks)}


@pytest.mark.parametrize("task", ["bad", 3, None, [], True])
def test_non_object_task_entries_are_rejected_with_their_position(task):
    with pytest.raises(ValueError, match=r"tasks\[1\].*object") as excinfo:
        ba.WorkflowBuilder().from_dict(_config(_valid_task(), task))

    assert type(task).__name__ in str(excinfo.value)


@pytest.mark.parametrize(
    "task,missing",
    [
        ({"function": {"type": "builtin", "name": "sqrt"}}, "id"),
        ({"id": "t"}, "function"),
    ],
)
def test_task_entries_missing_required_keys_are_rejected(task, missing):
    with pytest.raises(ValueError, match=rf"tasks\[0\].*{missing}"):
        ba.WorkflowBuilder().from_dict(_config(task))


@pytest.mark.parametrize(
    "field,value",
    [
        ("id", None),
        ("id", 3),
        ("id", []),
        ("name", None),
        ("name", 3),
        ("inputs", None),
        ("inputs", "bad"),
        ("inputs", []),
        ("dependencies", None),
        ("dependencies", "bad"),
        ("dependencies", {}),
        ("retry_count", None),
        ("retry_count", "3"),
        ("retry_count", True),
        ("timeout", "1"),
        ("timeout", True),
        ("timeout", []),
        ("priority", "0"),
        ("priority", True),
        ("tags", None),
        ("tags", "bad"),
        ("tags", {}),
    ],
)
def test_task_fields_with_wrong_types_are_rejected(field, value):
    task = _valid_task()
    task[field] = value

    with pytest.raises(ValueError, match=rf"tasks\[0\].*{field}"):
        ba.WorkflowBuilder().from_dict(_config(task))


@pytest.mark.parametrize("dependencies", [[3], ["dep", None], [True]])
def test_task_dependency_entries_must_be_strings(dependencies):
    task = _valid_task()
    task["dependencies"] = dependencies

    with pytest.raises(ValueError, match=r"tasks\[0\].*dependencies"):
        ba.WorkflowBuilder().from_dict(_config(task))


@pytest.mark.parametrize("tags", [[3], ["tag", None], [True]])
def test_task_tag_entries_must_be_strings(tags):
    task = _valid_task()
    task["tags"] = tags

    with pytest.raises(ValueError, match=r"tasks\[0\].*tags"):
        ba.WorkflowBuilder().from_dict(_config(task))


def test_task_input_keys_must_be_strings():
    task = _valid_task()
    task["inputs"] = {3: "bad"}

    with pytest.raises(ValueError, match=r"tasks\[0\].*inputs"):
        ba.WorkflowBuilder().from_dict(_config(task))


@pytest.mark.parametrize("function", [None, "bad", 3, [], True])
def test_task_function_must_be_an_object(function):
    task = _valid_task()
    task["function"] = function

    with pytest.raises(ValueError, match=r"tasks\[0\].*function.*object"):
        ba.WorkflowBuilder().from_dict(_config(task))


@pytest.mark.parametrize(
    "function,key",
    [
        ({"type": "builtin"}, "name"),
        ({"type": "builtin", "module": 3, "name": "sqrt"}, "module"),
        ({"type": "builtin", "module": "math", "name": 3}, "name"),
        ({"type": "lambda"}, "expression"),
        ({"type": "lambda", "expression": 3}, "expression"),
        ({"type": "script"}, "path"),
        ({"type": "script", "path": 3}, "path"),
        ({"type": 3, "name": "sqrt"}, "type"),
    ],
)
def test_function_required_fields_and_types_are_validated(function, key):
    task = _valid_task()
    task["function"] = function

    with pytest.raises(ValueError, match=rf"tasks\[0\].*function.*{key}"):
        ba.WorkflowBuilder().from_dict(_config(task))


def test_json_loader_uses_the_same_task_shape_validation(tmp_path):
    path = tmp_path / "workflow.json"
    path.write_text('{"id": "w", "tasks": ["bad"]}')

    with pytest.raises(ValueError, match=r"tasks\[0\].*object"):
        ba.WorkflowBuilder().from_json(str(path))


def test_minimal_task_shape_still_loads_with_documented_defaults():
    workflow = ba.WorkflowBuilder().from_dict(_config(_valid_task()))

    task = workflow.tasks[0]
    assert task.id == "sqrt"
    assert task.name == "sqrt"
    assert task.inputs == {"x": 16}
    assert task.dependencies == []
    assert task.retry_count == 3
    assert task.timeout is None
    assert task.priority == 0
    assert task.tags == []


def test_complete_valid_task_shape_still_loads():
    valid = _valid_task()
    valid.update(
        {
            "name": "Square root",
            "dependencies": [],
            "retry_count": 1,
            "timeout": 2.5,
            "priority": 2,
            "tags": ["math"],
        }
    )

    workflow = ba.WorkflowBuilder().from_dict(_config(valid))

    task = workflow.tasks[0]
    assert task.name == "Square root"
    assert task.retry_count == 1
    assert task.timeout == 2.5
    assert task.priority == 2
    assert task.tags == ["math"]
