from dataclasses import asdict, is_dataclass


def dataclass_to_dict(obj):
    """
    JSON serializable

    Examples:
        ```python
        from dataclasses import dataclass

        @dataclass
        class A:
            texts: list[str]

        print(json.dumps(dataclass_to_dict(A(texts=['a', 'b', 'c']))))
        ```
    """

    # If the object has a built-in `to_dict` method, use it first.
    if hasattr(obj, "to_dict") and callable(obj.to_dict):
        return obj.to_dict()

    # If it is a dataclass, process its fields recursively.
    if is_dataclass(obj):
        return {k: dataclass_to_dict(v) for k, v in asdict(obj).items()}

    # If it's a list or tuple, iterate through it.
    if isinstance(obj, (list, tuple)):
        return [dataclass_to_dict(item) for item in obj]

    # other type
    return obj
