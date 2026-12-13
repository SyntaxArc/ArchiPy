"""Check documented ArchiPy calls without executing tutorial code. Requires all extras."""

import ast
import inspect
import logging
from importlib import import_module
from pathlib import Path
from textwrap import dedent

from pydantic import BaseModel

from smoke_docs import PYTHON_FENCES

logger = logging.getLogger(__name__)


def check_block(tree: ast.Module, location: str, offset: int) -> tuple[int, int, int]:
    """Resolve imports and direct constructors, functions and instance calls in a snippet."""
    symbols = {}
    instances = {}
    errors = imports = calls = 0
    nodes = sorted(ast.walk(tree), key=lambda node: getattr(node, "lineno", 0))
    for node in nodes:
        try:
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("archipy."):
                module = import_module(node.module)
                for alias in node.names:
                    symbols[alias.asname or alias.name] = getattr(module, alias.name)
                    imports += 1
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                constructor = symbols.get(ast.unparse(node.value.func)) if isinstance(node.value, ast.Call) else None
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    key = ast.unparse(target)
                    instances.pop(key, None)
                    if inspect.isclass(constructor):
                        instances[key] = constructor
            if isinstance(node, ast.arg) and node.annotation:
                annotation = symbols.get(ast.unparse(node.annotation))
                if inspect.isclass(annotation):
                    instances[node.arg] = annotation
            if not isinstance(node, ast.Call):
                continue
            function = symbols.get(ast.unparse(node.func))
            args = [None] * len(node.args)
            if isinstance(node.func, ast.Attribute):
                key = ast.unparse(node.func.value)
                owner = instances.get(key) or symbols.get(key)
                if isinstance(node.func.value, ast.Call):
                    owner = symbols.get(ast.unparse(node.func.value.func))
                    if not inspect.isclass(owner):
                        continue
                if owner is None:
                    continue
                function = getattr(owner, node.func.attr)
                if key not in symbols and next(iter(inspect.signature(function).parameters), None) == "self":
                    args.insert(0, None)
            if function is None:
                continue
            if any(isinstance(arg, ast.Starred) for arg in node.args) or any(k.arg is None for k in node.keywords):
                continue
            signature = inspect.signature(function)
            keywords = {k.arg: None for k in node.keywords}
            if inspect.isclass(function) and issubclass(function, BaseModel):
                # Generated signatures can omit fields whose wire aliases are not Python identifiers.
                for name, field in function.model_fields.items():
                    if name in keywords and name not in signature.parameters:
                        if field.alias in signature.parameters:
                            keywords[field.alias] = keywords.pop(name)
                        elif not signature.parameters:
                            keywords.pop(name)
            signature.bind(*args, **keywords)
            calls += 1
        except (AttributeError, ImportError, TypeError, ValueError) as error:
            logger.error("%s:%d: %s", location, offset + node.lineno, error)
            errors += 1
    return imports, calls, errors


def main() -> None:
    """Check all current Markdown examples, excluding historical release notes."""
    blocks = imports = calls = errors = 0
    for page in sorted(Path("docs").rglob("*.md")):
        if "changelog" in page.parts:
            continue
        source = page.read_text(encoding="utf-8")
        for match in PYTHON_FENCES.finditer(source):
            offset = source.count("\n", 0, match.start()) + 1
            tree = ast.parse(dedent(match[1]), filename=str(page))
            count, bound, failed = check_block(tree, str(page), offset)
            blocks += 1
            imports += count
            calls += bound
            errors += failed
    logger.info("%d Python blocks, %d imported symbols, %d bound calls, %d errors", blocks, imports, calls, errors)
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
