"""Stage the pinned WeyAi 3 Host artifact, never its source or desktop account."""
import hashlib,sys,shutil
from pathlib import Path
root=Path(__file__).resolve().parents[2]
src=Path(sys.argv[1]) if len(sys.argv)>1 else root.parent/'WeyAi-Dsh/packages/memory'
out=root/'dist/dsh16/memory'
files={'lib/index.js':'570493ac7246b4c61c7c0135b1124161241a1cd42ee8f7b929e8db64f23b9453',
       'NOTICES.txt':'8bcdad6c968e2b1c15af879d06de45a74d50ccefd92e63fbe4c49526f89797a1',
       'vendor/LICENSE-MemOS.txt':'154f9be8df2d55ceddcd4646c8d8d4206d48867ae1da2b81ce2ab86b51a5f075'}
for name,digest in files.items():
    if hashlib.sha256((src/name).read_bytes()).hexdigest()!=digest:raise ValueError(name)
out.mkdir(parents=True,exist_ok=True)
for name in files:shutil.copyfile(src/name,out/('index.mjs' if name=='lib/index.js' else Path(name).name))
print(out)
