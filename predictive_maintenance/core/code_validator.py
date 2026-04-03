"""
core/code_validator.py — AST-based Python code safety validator.

Replaces the text-search-based `_reject_unsafe_code` in legacy.py with a
proper AST visitor that cannot be bypassed by string obfuscation.

Blocked patterns:
- Import of dangerous modules (os, subprocess, sys, socket, shutil, ...)
- Use of dangerous builtins (__import__, exec, eval, compile, open, ...)
- Attribute access that could escape the sandbox (__class__, __bases__, ...)

Usage:
    from predictive_maintenance.core.code_validator import validate_code

    reason = validate_code(user_code)
    if reason:
        raise HTTPException(status_code=400, detail=f"Unsafe code: {reason}")
"""

from __future__ import annotations

import ast
from typing import Optional

# ---------------------------------------------------------------------------
# Blocklists
# ---------------------------------------------------------------------------

_BLOCKED_IMPORTS = frozenset(
    {
        "os",
        "sys",
        "subprocess",
        "socket",
        "shutil",
        "pathlib",
        "glob",
        "importlib",
        "builtins",
        "ctypes",
        "_thread",
        "threading",
        "multiprocessing",
        "signal",
        "resource",
        "pty",
        "tty",
        "termios",
        "fcntl",
        "mmap",
        "sysconfig",
        "distutils",
        "pkg_resources",
        "setuptools",
        "pip",
    }
)

_BLOCKED_BUILTINS = frozenset(
    {
        "__import__",
        "exec",
        "eval",
        "compile",
        "open",
        "input",
        "print",   # allow only via stdout capture — stripped in prelude
        "breakpoint",
        "memoryview",
        "vars",
        "dir",
        "globals",
        "locals",
        "getattr",
        "setattr",
        "delattr",
        "hasattr",
    }
)

_BLOCKED_DUNDER_ATTRS = frozenset(
    {
        "__class__",
        "__bases__",
        "__subclasses__",
        "__mro__",
        "__dict__",
        "__globals__",
        "__code__",
        "__closure__",
        "__builtins__",
        "__loader__",
        "__spec__",
        "__file__",
        "__module__",
    }
)


# ---------------------------------------------------------------------------
# AST Visitor
# ---------------------------------------------------------------------------


class _SafetyVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.violation: Optional[str] = None

    def _flag(self, reason: str, node: ast.AST) -> None:
        if self.violation is None:
            lineno = getattr(node, "lineno", "?")
            self.violation = f"{reason} (line {lineno})"

    # -- Import checks -------------------------------------------------------
    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            root = alias.name.split(".")[0]
            if root in _BLOCKED_IMPORTS:
                self._flag(f"Import of blocked module '{alias.name}'", node)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        root = module.split(".")[0]
        if root in _BLOCKED_IMPORTS:
            self._flag(f"Import from blocked module '{module}'", node)
        self.generic_visit(node)

    # -- Call checks ---------------------------------------------------------
    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        # Direct builtin call: eval(...), exec(...)
        if isinstance(func, ast.Name) and func.id in _BLOCKED_BUILTINS:
            self._flag(f"Use of blocked builtin '{func.id}'", node)
        # Attribute call: something.__import__(...)
        if isinstance(func, ast.Attribute) and func.attr in _BLOCKED_DUNDER_ATTRS:
            self._flag(f"Access to blocked attribute '{func.attr}'", node)
        self.generic_visit(node)

    # -- Attribute access checks ---------------------------------------------
    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr in _BLOCKED_DUNDER_ATTRS:
            self._flag(f"Access to blocked dunder attribute '{node.attr}'", node)
        self.generic_visit(node)

    # -- Name checks (accessing blocked builtins as values) ------------------
    def visit_Name(self, node: ast.Name) -> None:
        if node.id in _BLOCKED_BUILTINS and isinstance(node.ctx, ast.Load):
            # Allow 'print' as a name — callers decide whether to block it
            if node.id != "print":
                self._flag(f"Reference to blocked name '{node.id}'", node)
        self.generic_visit(node)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def validate_code(code: str) -> Optional[str]:
    """
    Validate user-supplied Python code via AST analysis.

    Returns:
        None  — code is safe to execute.
        str   — human-readable rejection reason if unsafe.
    """
    if not code or not code.strip():
        return "Empty code submitted."

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"Syntax error in submitted code: {exc}"

    visitor = _SafetyVisitor()
    visitor.visit(tree)
    return visitor.violation
