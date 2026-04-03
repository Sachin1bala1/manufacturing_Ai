import ast
import os
import shutil

with open("router_map.json", "r") as f:
    import json
    ROUTER_MAP = json.load(f)

def build_inverted_map():
    inverted = {}
    for router_name, func_names in ROUTER_MAP.items():
        for f in func_names:
            inverted[f] = router_name
    return inverted

def run():
    src_path = "predictive_maintenance/main.py"
    with open(src_path, "r", encoding="utf-8", errors="replace") as f:
        src = f.read()
    
    tree = ast.parse(src)
    
    func_to_ast = {}
    for node in tree.body:
        if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
            func_to_ast[node.name] = node
    
    inverted = build_inverted_map()
    
    router_code = {k: [] for k in ROUTER_MAP.keys()}
    
    # Imports to prepend
    base_imports = """from fastapi import APIRouter, UploadFile, File, Form, HTTPException, BackgroundTasks, Body
from pydantic import BaseModel, Field
from fastapi.responses import JSONResponse, FileResponse
from typing import List, Dict, Any, Optional
import json
import tempfile
from pathlib import Path
import pandas as pd
import sys
import os
import shutil
import uuid
from datetime import datetime
from ..core.legacy import *

"""
    for r in router_code:
        router_code[r].append(base_imports)
        router_code[r].append(f"router = APIRouter(tags=['{r.capitalize()}'])\n\n")
    
    seen_funcs = set()
    
    for node in tree.body:
        if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
            name = node.name
            if name in inverted:
                router_name = inverted[name]
                seen_funcs.add(name)
                
                # Rewrite decorators
                new_decs = []
                for dec in node.decorator_list:
                    dec_src = ast.get_source_segment(src, dec)
                    if dec_src.startswith("app."):
                        dec_src = dec_src.replace("app.", "router.")
                    new_decs.append(f"@{dec_src}")
                
                # Remove decorators from node temporarily to get pure function body, then prepend rewritten decorators
                # Actually, easier to get source segment of the whole node without decorators?
                # Python 3.9+ ast.unparse
                # Since comments might be lost, we can get the segment of the node, but that INCLUDES the decorators.
                
                # We can find the line number of `def` or `async def` and grab the lines from there
                func_start_line = node.lineno
                for dec in node.decorator_list:
                    func_start_line = max(func_start_line, dec.end_lineno + 1)
                
                lines = src.splitlines()
                # Find the 'def' line precisely
                def_line_idx = -1
                for i in range(node.lineno - 1, node.end_lineno):
                    line = lines[i].strip()
                    if line.startswith("def ") or line.startswith("async def "):
                        def_line_idx = i
                        break
                
                if def_line_idx != -1:
                    body_lines = lines[def_line_idx : node.end_lineno]
                    body_src = "\n".join(body_lines)
                else:
                    body_src = ast.unparse(node)  # Fallback
                    if "@app." in body_src:
                        body_src = body_src.replace("@app.", "@router.")
                        new_decs = [] 
                
                if new_decs:
                    router_code[router_name].append("\n".join(new_decs))
                router_code[router_name].append(body_src)
                router_code[router_name].append("\n\n")
    
    out_dir = "predictive_maintenance/api/routes"
    os.makedirs(out_dir, exist_ok=True)
    
    for r, code_list in router_code.items():
        with open(os.path.join(out_dir, f"{r}.py"), "w", encoding="utf-8") as f:
            f.write("\n".join(code_list))

    print(f"Extracted {len(seen_funcs)} functions securely using AST bounds.")

if __name__ == "__main__":
    run()
