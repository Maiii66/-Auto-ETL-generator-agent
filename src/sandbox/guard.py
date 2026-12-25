from __future__ import annotations

import ast

ALLOWED_IMPORTS = {
    "pandas",
    "numpy",
    "re",
    "datetime",
    "math",
    "json",
    "decimal",
    "string",
    "collections",
}

FORBIDDEN_NAMES = {
    "open",
    "eval",
    "exec",
    "compile",
    "__import__",
    "input",
    "globals",
    "locals",
    "vars",
    "setattr",
    "delattr",
    "breakpoint",
    "getattr",
    "hasattr",
    "type",
    "dir",
    "help",
    "memoryview",
    "bytearray",
}

ALLOWED_TO_ATTRS = {"to_datetime", "to_numeric", "to_dict", "to_list"}


def check_code(source: str) -> list[str]:
    violations: list[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"SyntaxError: {exc.msg} (line {exc.lineno})"]

    transform_funcs: list[ast.FunctionDef | ast.AsyncFunctionDef] = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root not in ALLOWED_IMPORTS:
                        violations.append(f"Forbidden import: {alias.name} (line {node.lineno})")
            else:
                module = node.module or ""
                root = module.split(".")[0] if module else ""
                if node.level and not module:
                    violations.append(f"Forbidden relative import (line {node.lineno})")
                elif root not in ALLOWED_IMPORTS:
                    violations.append(f"Forbidden import: from {module} (line {node.lineno})")
                for alias in node.names:
                    name_root = alias.name.split(".")[0]
                    # allow "from pandas import DataFrame" style when module is allowed
                    if module == "" and name_root not in ALLOWED_IMPORTS:
                        violations.append(f"Forbidden import: {alias.name} (line {node.lineno})")

        if isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            violations.append(f"Forbidden name: {node.id} (line {node.lineno})")

        if isinstance(node, ast.Attribute):
            attr = node.attr
            if attr.startswith("__"):
                violations.append(f"Forbidden dunder attribute: {attr} (line {node.lineno})")
            elif attr in {"eval", "query"}:
                violations.append(f"Forbidden attribute: {attr} (line {node.lineno})")
            elif attr.startswith("read_"):
                violations.append(f"Forbidden attribute: {attr} (line {node.lineno})")
            elif attr.startswith("to_") and attr not in ALLOWED_TO_ATTRS:
                violations.append(f"Forbidden attribute: {attr} (line {node.lineno})")

        if isinstance(node, ast.Call):
            # catch dynamic name-based calls like globals()['open']
            func = node.func
            if isinstance(func, ast.Name) and func.id in FORBIDDEN_NAMES:
                violations.append(f"Forbidden call: {func.id} (line {node.lineno})")
            # forbid calls that build attribute names dynamically (e.g. getattr(x, f"..."), getattr(x, "a"+"b"))
            if isinstance(func, ast.Name) and func.id in {"getattr", "hasattr", "setattr", "delattr"}:
                if len(node.args) >= 2:
                    name_arg = node.args[1]
                    if not (isinstance(name_arg, ast.Constant) and isinstance(name_arg.value, str)):
                        violations.append(
                            f"Forbidden dynamic attribute name in {func.id}() (line {node.lineno})"
                        )
            # also catch any call where a dynamically constructed string is passed as an attribute-name-like arg
            # to unknown callables via formatted/concatenated strings is risky; flag obvious dynamic name construction
            for arg in node.args:
                if isinstance(arg, (ast.JoinedStr, ast.BinOp)):
                    # only flag when it looks like attribute-name construction in sensitive contexts
                    if isinstance(func, ast.Name) and func.id in {"getattr", "hasattr", "setattr", "delattr", "type", "dir"}:
                        pass  # already handled above / forbidden by name
            # generic: disallow constructing names via eval-like indirection is already covered by forbidden names

        if isinstance(node, ast.Subscript):
            sl = node.slice
            # forbid subscripts that build attribute names dynamically (e.g. obj["__cla" + "ss__"], obj[f"{x}"])
            if isinstance(sl, (ast.JoinedStr, ast.BinOp)):
                violations.append(f"Forbidden dynamic subscript/attribute name construction (line {node.lineno})")
            # also block non-literal dynamic keys used to access dunder/private-like names via subscript
            if isinstance(sl, ast.Constant) and isinstance(sl.value, str) and sl.value.startswith("__"):
                violations.append(f"Forbidden dunder subscript key: {sl.value!r} (line {node.lineno})")

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name == "transform" and any(isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)) for p in [None]):
                pass
            # collect top-level only
        # detect top-level transform defs
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "transform":
            transform_funcs.append(node)

    if len(transform_funcs) == 0:
        violations.append("Missing required top-level function: transform(df, lookups)")
    else:
        for fn in transform_funcs:
            if isinstance(fn, ast.AsyncFunctionDef):
                violations.append("transform must be a synchronous function (not async)")
            args = fn.args
            total = len(args.posonlyargs) + len(args.args) + len(args.kwonlyargs)
            if total != 2 or args.vararg or args.kwarg or args.kwonlyargs or args.posonlyargs:
                violations.append("transform must take exactly 2 parameters: (df, lookups)")
            else:
                names = [a.arg for a in args.args]
                if names != ["df", "lookups"]:
                    # not a hard security issue, but enforce contract clarity
                    violations.append("transform parameters must be named (df, lookups) in that order")
        if len(transform_funcs) > 1:
            violations.append("Only one top-level transform function is allowed")

    # de-duplicate while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for v in violations:
        if v not in seen:
            unique.append(v)
            seen.add(v)
    return unique
