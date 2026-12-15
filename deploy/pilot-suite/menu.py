"""One verified local entry point; no browser-controlled launcher arguments."""
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
MODES={'1': 'pilot', '2': 'team', '3': 'pilot'}


def main(args):
    if args not in ([], ['--smoke'], ['--team-smoke']):
        print('不支持的启动参数。请直接双击 Start.cmd。')
        return 2
    if args:
        choice='2' if args==['--team-smoke'] else '1'
    else:
        print('\nWeyAi-DE  v1.0  ·  数字员工试用')
        print('  [1] 本机 Qwen：销售对话、样例查表、维护和离职（默认）')
        print('  [2] 本机 Qwen：销售与财务协作，群聊查样例表，销售私聊仅问候')
        print('  [3] 在线 gpt-6.2-sol：销售自由对话、文本任务、离职。无需 Ollama，不接样例表。')
        print('      选 3 表示同意将负责人私聊和最近 4 轮发往 api.weytoken.com，最多 4 次，可能计费。')
        print('      请勿输入密钥、真实客户资料等敏感信息。仅发消息时调用，失败不重试。')
        print('  [0] 退出。每次启动是一场独立试用，请勿同时开两场。')
        try:
            choice=input('请选择模式，直接回车进入 1：').strip() or '1'
        except EOFError:
            return 2
        if choice=='0':
            return 0
        if choice not in MODES:
            print('请输入 1、2 或 3。没有启动服务。')
            return 2
    mode=MODES[choice]
    print('MODE:',mode,flush=True)
    cmd=[sys.executable,'-IB','-X','utf8',str(ROOT/'de-server'/mode/'launch.py')]
    if choice=='3':cmd.append('--online')
    if args:
        cmd.append('--smoke')
    return subprocess.call(cmd,cwd=ROOT)


if __name__=='__main__':
    sys.exit(main(sys.argv[1:]))
