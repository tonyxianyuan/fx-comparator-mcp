"""Static guarantees that the calculator never touches binary floating point."""

from __future__ import annotations

import ast
from pathlib import Path

CALCULATOR_PATH = Path(__file__).resolve().parents[1] / "src" / "fx_comparator_mcp" / "calculator.py"

ALLOWED_MODULES = {
    "__future__",
    "dataclasses",
    "decimal",
    "typing",
    "fx_comparator_mcp.models",
}


def _parse() -> ast.Module:
    return ast.parse(CALCULATOR_PATH.read_text(encoding="utf-8"), filename=str(CALCULATOR_PATH))


def test_calculator_contains_no_float_literals_or_calls() -> None:
    tree = _parse()
    offenders: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (float, complex)):
                offenders.append(f"line {node.lineno}: literal {node.value!r}")
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in {"float", "complex", "round"}:
                offenders.append(f"line {node.lineno}: call to {func.id}()")
            if isinstance(func, ast.Attribute) and func.attr in {"from_float", "float"}:
                offenders.append(f"line {node.lineno}: attribute call .{func.attr}()")
        elif isinstance(node, (ast.BinOp, ast.AugAssign)) and isinstance(node.op, ast.Div):
            # Dividing two plain int literals would produce a float; only Decimal operands are allowed.
            left = getattr(node, "left", None)
            right = getattr(node, "right", None)
            if isinstance(left, ast.Constant) and isinstance(right, ast.Constant):
                offenders.append(f"line {node.lineno}: constant true division")
    assert offenders == [], "float usage found in calculator:\n" + "\n".join(offenders)


def test_calculator_imports_only_pure_modules() -> None:
    tree = _parse()
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            # Resolve relative imports against the package name.
            if node.level:
                imports.add(f"fx_comparator_mcp.{node.module}")
            else:
                imports.add(node.module)
    for module in imports:
        root = module.split(".")[0]
        if root == "fx_comparator_mcp":
            assert module == "fx_comparator_mcp.models", f"calculator imports non-pure module {module}"
        else:
            assert root in ALLOWED_MODULES, f"calculator imports forbidden module {module}"
    assert "fx_comparator_mcp.models" in imports
    forbidden = {"mcp", "mcp_types", "json", "pathlib", "os", "math", "random"}
    assert not any(root in forbidden for root in imports)


def test_ast_has_no_decimal_from_float_or_unsafe_context_mutation() -> None:
    source = CALCULATOR_PATH.read_text(encoding="utf-8")
    assert "from_float" not in source
    assert "float(" not in source
    assert "getcontext()" not in source
    assert "setcontext" not in source
