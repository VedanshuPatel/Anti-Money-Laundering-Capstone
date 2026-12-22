"""The import rule: which package may import which (docs/architecture.md section 2).

Run it with `python -m repo_checks.import_rule`. It exits 1 and lists every breach.
"""

import ast
import sys
from pathlib import Path

ROOT_PACKAGE = "aml_agent"
SRC = Path(__file__).resolve().parents[1] / "src"

_LAYERS_1_TO_3 = frozenset(
    {"contracts", "ports", "policy", "graph", "prompts", "guardrails", "resilience", "observability"}
)
_LAYERS_1_TO_5 = _LAYERS_1_TO_3 | {"agents", "pipeline"}

# The table in docs/architecture.md section 2. A package may always import from itself.
ALLOWED: dict[str, frozenset[str]] = {
    "contracts": frozenset(),
    "ports": frozenset({"contracts"}),
    "policy": frozenset({"contracts"}),
    "graph": frozenset({"contracts"}),
    "prompts": frozenset({"contracts"}),
    "guardrails": frozenset({"contracts"}),
    "resilience": frozenset({"contracts", "ports"}),
    "observability": frozenset({"contracts", "ports"}),
    "agents": _LAYERS_1_TO_3,
    "pipeline": _LAYERS_1_TO_3 | {"agents"},
    "runtime": _LAYERS_1_TO_5,
    "adapters": frozenset({"contracts", "ports", "resilience"}),
    "app": _LAYERS_1_TO_5 | {"runtime", "adapters"},
    "__main__": frozenset({"app"}),
    "": frozenset(),
}

# Libraries that belong to one package. The model SDKs in use are anthropic and boto3 (ADR 0002).
LIBRARY_HOME: dict[str, str] = {
    "httpx": "adapters",
    "sqlite3": "adapters",
    "boto3": "adapters",
    "botocore": "adapters",
    "anthropic": "adapters",
    "openai": "adapters",
    "azure": "adapters",
    "networkx": "graph",
}


def _package(module: str) -> str:
    """The package under `aml_agent` that a module belongs to, or "" for `aml_agent` itself."""
    parts = module.split(".")
    return parts[1] if len(parts) > 1 else ""


def _imported(node: ast.AST, module: str, is_package: bool) -> list[str]:
    """The full names a statement imports, with relative imports resolved."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    base = node.module or ""
    if node.level:
        parts = module.split(".")
        keep = len(parts) - node.level + (1 if is_package else 0)
        base = ".".join([*parts[:keep], *([base] if base else [])])
    if base == ROOT_PACKAGE:
        return [f"{base}.{alias.name}" for alias in node.names]
    return [base]


def check_source(source: str, module: str, *, is_package: bool = False) -> list[str]:
    """Every breach in one module, as `module:line: what is wrong`."""
    package = _package(module)
    if package not in ALLOWED:
        return [f"{module}: package {package!r} is not in the layer table"]
    problems = []
    for node in ast.walk(ast.parse(source)):
        for name in _imported(node, module, is_package):
            top = name.split(".")[0]
            where = f"{module}:{getattr(node, 'lineno', 0)}"
            if top == ROOT_PACKAGE:
                target = _package(name)
                if target != package and target not in ALLOWED[package]:
                    problems.append(f"{where}: {package or ROOT_PACKAGE} may not import {name}")
            elif LIBRARY_HOME.get(top, package) != package:
                problems.append(f"{where}: {top} may be imported only under {LIBRARY_HOME[top]}/")
    return problems


def check_tree(src: Path) -> list[str]:
    """Every breach under `src`."""
    problems = []
    for path in sorted((src / ROOT_PACKAGE).rglob("*.py")):
        parts = path.relative_to(src).with_suffix("").parts
        is_package = parts[-1] == "__init__"
        module = ".".join(parts[:-1] if is_package else parts)
        problems += check_source(path.read_text(encoding="utf-8"), module, is_package=is_package)
    return problems


def main() -> int:
    problems = check_tree(SRC)
    print("\n".join(problems) if problems else "import rule: ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
