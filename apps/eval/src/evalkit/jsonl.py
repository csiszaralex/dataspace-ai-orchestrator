"""JSON-lines files of pydantic models: UTF-8, LF, one model per line."""

from pathlib import Path

from pydantic import BaseModel, ValidationError


def read_models[M: BaseModel](path: Path, model: type[M]) -> list[M]:
    """Every non-blank line of `path` as `model`; [] when the file does not exist.

    A line that does not parse (for example a half-written last line) raises ValueError
    naming the file and the line number: nothing is dropped silently, and the file is
    left as it is for the user to inspect.
    """
    if not path.exists():
        return []
    items: list[M] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            items.append(model.model_validate_json(line))
        except ValidationError as exc:
            raise ValueError(
                f"{path}: line {number} is not a valid {model.__name__}: {exc}"
            ) from exc
    return items


def append_model(path: Path, item: BaseModel) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(item.model_dump_json() + "\n")
