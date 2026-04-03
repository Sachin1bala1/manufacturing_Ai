import glob
import os
import re

def fix_imports(content):
    content = content.replace('from ..core.legacy import', 'from core.legacy import')
    content = content.replace('from .core.legacy import', 'from core.legacy import')
    content = content.replace('from .api.routes import', 'from api.routes import')
    
    # In legacy.py, remove the initial dot from module imports
    modules = ['ingestion', 'baseline', 'rules', 'risk_scoring', 'reports', 'copilot', 'agent', 'policy', 'time_intelligence', 'config', 'comparison', 'analysis_engine', 'agents', 'doe', 'models']
    for mod in modules:
        content = re.sub(rf'^from \.{mod}(?=\.|\s)', rf'from {mod}', content, flags=re.MULTILINE)
        
    return content

# Fix all route files
for filepath in glob.glob('api/routes/*.py'):
    with open(filepath, 'r', encoding='utf-8') as f:
        text = fix_imports(f.read())
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(text)

# Fix legacy.py
with open('core/legacy.py', 'r', encoding='utf-8') as f:
    text = fix_imports(f.read())
with open('core/legacy.py', 'w', encoding='utf-8') as f:
    f.write(text)

# Fix main.py
with open('main.py', 'r', encoding='utf-8') as f:
    text = fix_imports(f.read())
    
# Add sys.path insertion to ensure predictive_maintenance is top-level
path_inserter = "import sys\nimport os\nsys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\n"
if 'sys.path.insert' not in text:
    text = path_inserter + text

with open('main.py', 'w', encoding='utf-8') as f:
    f.write(text)

print('Done converting to absolute imports')
