import sys
import json
import re
import os

os.makedirs('api/routes', exist_ok=True)
os.makedirs('core', exist_ok=True)

with open('main.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

with open('routes_ast.json', 'r', encoding='utf-8') as f:
    routes = json.load(f)

routes.sort(key=lambda x: x['line'])

def get_route_group(path):
    if '/upload' in path: return 'upload'
    if '/doe' in path: return 'doe'
    if '/twin' in path: return 'twin'
    if '/industrial' in path: return 'industrial'
    if '/copilot' in path: return 'copilot'
    if '/compare' in path: return 'compare'
    if '/agent' in path: return 'agent'
    if any(k in path for k in ['/analysis', '/analyze', '/session', '/formula', '/grounded-insight']): return 'analytics'
    return 'common'

for i in range(len(routes)):
    if i < len(routes) - 1:
        routes[i]['end_line'] = routes[i+1]['line'] - 1
    else:
        end_idx = len(lines)
        for j in range(routes[i]['line'], len(lines)):
            if 'if __name__' in lines[j] or 'def _determine_asset_type' in lines[j] or 'async def update_risk_assessments' in lines[j]:
                end_idx = j
                break
        routes[i]['end_line'] = end_idx

groups = {}
for r in routes:
    g = get_route_group(r['path'])
    if g not in groups:
        groups[g] = []
    groups[g].append(r)

for group, endpoints in groups.items():
    code = "from fastapi import APIRouter, UploadFile, File, Form, HTTPException, BackgroundTasks\n"
    code += "from pydantic import BaseModel, Field\n"
    code += "from fastapi.responses import JSONResponse, FileResponse\n"
    code += "from typing import List, Dict, Any, Optional\n"
    code += "import json\n"
    code += "import tempfile\n"
    code += "from pathlib import Path\n"
    code += "import pandas as pd\n"
    code += "import sys\n"
    code += "from core.legacy import *\n\n"
    code += f"router = APIRouter(tags=['{group.title()}'])\n\n"
    
    for ep in endpoints:
        start = ep['line'] - 1
        decorator_start = start
        while decorator_start > 0 and not lines[decorator_start-1].strip().startswith('@app.'):
            decorator_start -= 1
            if decorator_start < start - 5:
                decorator_start = start
                break
                
        chunk = "".join(lines[decorator_start:ep['end_line']])
        chunk = re.sub(r'@app\.(get|post|put|delete|patch)', r'@router.\1', chunk)
        code += chunk + "\n"
        
    with open(f"api/routes/{group}.py", "w", encoding='utf-8') as f:
        f.write(code)

legacy_blocks = []
current_line = 0
for ep in routes:
    decorator_start = ep['line'] - 1
    while decorator_start > current_line and not lines[decorator_start-1].strip().startswith('@app.'):
        decorator_start -= 1
        if decorator_start <= current_line:
            decorator_start = ep['line'] - 1
            break
            
    if decorator_start > current_line:
        legacy_blocks.append("".join(lines[current_line:decorator_start]))
    current_line = ep['end_line']

if current_line < len(lines):
    legacy_blocks.append("".join(lines[current_line:]))

legacy_content = "".join(legacy_blocks)
# Strip out the app = FastAPI(...) instantiation in legacy to prevent errors, or just let it be.
# It's better to remove it.
legacy_content = re.sub(r'app = FastAPI\([\s\S]*?\n\)', '# app instantiated in main.py', legacy_content)

with open("core/legacy.py", "w", encoding="utf-8") as f:
    f.write(legacy_content)

new_main = """
import uvicorn
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from core.legacy import load_environment, validate_gemini_key
from api.routes import upload, doe, twin, industrial, copilot, compare, agent, analytics, common
# Re-import from knowledge twin route
import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from knowledge_twin.api.routes import router as knowledge_router

logger = logging.getLogger(__name__)
load_environment()

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        validate_gemini_key()
    except Exception as e:
        logger.error(str(e))
    logger.info("Starting Refactored Predictive Maintenance API")
    yield
    logger.info("Shutting down")

app = FastAPI(title="Predictive Maintenance API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(upload.router)
app.include_router(doe.router)
app.include_router(twin.router)
app.include_router(industrial.router)
app.include_router(copilot.router)
app.include_router(compare.router)
app.include_router(agent.router)
app.include_router(analytics.router)
app.include_router(common.router)
app.include_router(knowledge_router)

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
"""

with open("main.py", "w", encoding="utf-8") as f:
    f.write(new_main.strip() + "\\n")

with open("api/routes/__init__.py", "w") as f:
    f.write("")
