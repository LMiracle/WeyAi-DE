"""Only report our own allowlisted events, known dependency errors, and official TAP counts."""
import json,re,sys
from pathlib import Path
for l in Path(sys.argv[1]).read_text(errors='replace').splitlines():
 if l.startswith('T02 '):
  r=json.loads(l[4:]);print('T02 '+json.dumps(r,ensure_ascii=False));continue
 if re.search(r'(?:tests|pass|fail|cancelled|skipped|duration_ms) [\d.]+$',l) or ('/context enforces tenant and conversation membership' in l): print(l);continue
 for pat in [r'Missing required environment variable: [A-Z_]+',r'Cannot find (?:package|module) [\'\"]([^\'\"]+)[\'\"]',r'(ERR_[A-Z_]+)',r'(?i)(?:extension|relation|column|type) "([A-Za-z_0-9]+)" (?:is not available|does not exist)',r'(EACCES|ECONNREFUSED|ERR_MODULE_NOT_FOUND)',r'(?:error:|Error:) (Cannot read properties of [a-z]+|permission denied for [a-z ]+|duplicate key value violates unique constraint|syntax error at or near|Cannot use import statement outside a module|Cannot read file|not found in catalog)']:
  m=re.search(pat,l)
  if m: print('DIAG '+m[0][:240]);break
