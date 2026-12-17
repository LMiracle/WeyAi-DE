import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
if __name__=='__main__':
    op=input('WeyAi DE v1.3  ·  1 团队工作台（群聊、私聊、文件）  2 旧版独立调试  0 退出 > ').strip()
    if op=='1':
        from team_start import main
        main()
    elif op=='2':
        import runpy
        runpy.run_path(str(Path(__file__).with_name('start.py')),run_name='__main__')
    elif op!='0':raise SystemExit(2)
