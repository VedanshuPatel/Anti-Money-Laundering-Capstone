"""Read the shapes and interfaces that docs/contracts.md declares, so tests can compare them with the code."""

import ast
import re
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACTS_DOC = REPO_ROOT / "docs" / "contracts.md"
OUTPUT_CONTRACT_DOC = REPO_ROOT / "docs" / "OUTPUT_CONTRACT.md"
EVALUATOR = REPO_ROOT / "tools" / "evaluate.py"

_OPENERS = {"[": "]", "{": "}", "(": ")"}
_SHAPE_NAME = re.compile(r"[A-Z][A-Za-z]*")
_FIELD_NAME = re.compile(r"[a-z_][a-z0-9_]*")
_METHOD = re.compile(r"`(\w+)\(([^)]*)\)`")


@dataclass(frozen=True)
class DocShape:
    """One line of a shape block: a model with its fields, or an enumeration with its values."""

    name: str
    fields: tuple[str, ...] = ()
    values: tuple[str, ...] = ()


@dataclass(frozen=True)
class DocMethod:
    name: str
    params: tuple[str, ...]
    is_async: bool | None = None


def fenced_blocks(text: str, language: str) -> list[str]:
    return re.findall(rf"```{language}\n(.*?)```", text, flags=re.DOTALL)


def split_top_level(text: str, separator: str) -> list[str]:
    """Split on a separator that is not inside brackets, braces or parentheses."""
    parts, depth, current = [], 0, []
    for char in text:
        if char in _OPENERS:
            depth += 1
        elif char in _OPENERS.values():
            depth -= 1
        if char == separator and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return [part.strip() for part in parts if part.strip()]


def _logical_lines(block: str) -> list[str]:
    """Join a line that ends with ',' or '|' to the line after it."""
    lines: list[str] = []
    for raw in block.splitlines():
        if not raw.strip():
            continue
        if lines and lines[-1].rstrip().endswith((",", "|")):
            lines[-1] = lines[-1].rstrip() + " " + raw.strip()
        else:
            lines.append(raw)
    return lines


def parse_shape_line(line: str) -> DocShape | None:
    head, _, rest = line.strip().partition(" ")
    if not _SHAPE_NAME.fullmatch(head) or not rest.strip():
        return None
    commas = split_top_level(rest, ",")
    bars = split_top_level(rest, "|")
    if len(commas) == 1 and len(bars) > 1:
        return DocShape(name=head, values=tuple(bars))
    names = []
    for part in commas:
        match = _FIELD_NAME.match(part)
        if match is None:
            raise ValueError(f"Can't read a field name in {part!r} of {head}")
        names.append(match.group())
    return DocShape(name=head, fields=tuple(names))


def doc_shapes(text: str) -> dict[str, DocShape]:
    """Every model and enumeration named in the document's text blocks."""
    shapes: dict[str, DocShape] = {}
    for block in fenced_blocks(text, "text"):
        for line in _logical_lines(block):
            shape = parse_shape_line(line)
            if shape is None:
                continue
            if shape.name in shapes:
                raise ValueError(f"{shape.name} is declared twice in the document")
            shapes[shape.name] = shape
    return shapes


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    following = text.find("\n### ", start + len(heading))
    following_major = text.find("\n## ", start + len(heading))
    ends = [end for end in (following, following_major) if end != -1]
    return text[start : min(ends) if ends else len(text)]


def table_methods(text: str, heading: str) -> list[DocMethod]:
    """Methods named in the first column of the tables under a heading, as `name(arg, arg)`."""
    methods = []
    for row in _section(text, heading).splitlines():
        if not row.startswith("| `"):
            continue
        first_cell = row.split("|")[1]
        for name, params in _METHOD.findall(first_cell):
            methods.append(DocMethod(name=name, params=tuple(p.strip() for p in params.split(",") if p.strip())))
    return methods


def protocol_methods(text: str) -> dict[str, list[DocMethod]]:
    """Methods of the Protocol classes written as python blocks, keyed by class name."""
    found: dict[str, list[DocMethod]] = {}
    for block in fenced_blocks(text, "python"):
        for node in ast.parse(block).body:
            if not isinstance(node, ast.ClassDef):
                continue
            found[node.name] = [
                DocMethod(
                    name=item.name,
                    params=tuple(arg.arg for arg in item.args.args if arg.arg != "self"),
                    is_async=isinstance(item, ast.AsyncFunctionDef),
                )
                for item in node.body
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
            ]
    return found


def documented_version(text: str) -> str:
    match = re.search(r"Contract version: \*\*(\d+\.\d+\.\d+)\*\*", text)
    if match is None:
        raise ValueError("The document states no contract version")
    return match.group(1)


def checker_fields(source: str) -> list[str]:
    """FIELDS from tools/evaluate.py, read without running the file."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "FIELDS" for t in node.targets):
            value = ast.literal_eval(node.value)
            return [str(item) for item in value]
    raise ValueError("tools/evaluate.py has no FIELDS")


def output_contract_values(text: str, field: str) -> list[str]:
    """The backticked values in a field's row of the output contract table, quotes removed."""
    for row in text.splitlines():
        cells = [cell.strip() for cell in row.split("|")]
        if len(cells) > 2 and cells[1] == f"`{field}`":
            values = re.findall(r"`([^`]+)`", " ".join(cells[2:]))
            return [value.strip('"') for value in values]
    raise ValueError(f"No row for {field}")


def output_contract_reason_codes(text: str) -> list[str]:
    for line in text.splitlines():
        if line.startswith("Reason codes:"):
            return re.findall(r"`([^`]+)`", line)
    raise ValueError("No reason-code line")
