"""Chat presentation, never a tool or authorization decision."""
import re

VOICE = ('这是即时聊天，不是写报告。像熟悉业务的同事一样接着对方的话说，用对方的语言，按你的岗位和性格自然回答。'
         '先说对方最关心的结果，通常一两句就够，默认总共不超过100字。需要补充时用空行分成两三条短消息，每条只说一件事。'
         '例如“查到了，是昨天那批少了两箱。\n\n要我把明细发你吗？” 不要机械套用例句。'
         '不寒暄铺垫，不复述问题，不写标题、项目符号、表格、加粗或汇报式总结，不要每次都追问。'
         '连发的几句话按时间顺序一起理解，后一句可能补充或纠正前一句。只缺一个关键信息时直接问它，不列问卷。用 SOUL 的语气和 AGENT 的岗位习惯，不强行卖萌、不虚构进度、经历或他人答复。普通讨论、分析和总结直接在聊天里答，别自动生成或发送文档。'
         '对方明确要文件、详细内容、代码或指定格式时按要求交付。')
GROUP = '群里回答更短，通常一句话；多人被点名时只说自己负责的内容，不复读别人，不主动发文件。'
SEP='⟪de:next⟫'


def deliverable(question):
    if re.search(r'(?:不用|不要|别|无需|禁止|不需要).{0,12}(?:文件|附件|文档|报告|生成|发我|导出|md)|只(?:在群里|在聊天里|说|回)|\b(?:no files?|do not (?:send|create))\b',question,re.I):return False
    return bool(re.search(r'(?:生成|做成|写成|整理成|创建|新建|给我|发我|发给我|输出|导出|保存|下载|回传|提供).{0,24}(?:文件|文档|附件|简报|报告|表格|markdown|\.md\b|\.txt\b|文本档)|(?:文件|文档|报告|\.md\b|\.txt\b).{0,10}(?:发我|发给我|回传|导出|下载)|\b(?:export|create|send|generate)\b.{0,32}\b(?:file|document|report|markdown|txt|md)\b',question,re.I))


def bubbles(question,answer):
    text=answer.strip()
    if not text or re.search(r'原文|逐字|原样|只回复|严格|不要拆|一条消息|详细|全文|代码|markdown|json|verbatim|exactly',question,re.I) or re.search(r'```|~~~|^\s*[{\[]|^\s*\|.*\|',text,re.M):return [text]
    clean=re.sub(r'\*\*([^*\n]+)\*\*',r'\1',text)
    clean=re.sub(r'^#{1,6}\s*(?:进展|结论|回复|总结|建议|回答|分析结果)[:：]?\s*\n','',clean)
    clean=re.sub(r'^[ \t]*(?:#{1,6}|[-*•])[ \t]+','',clean,flags=re.M).strip() or text
    chunks=[p.strip() for p in re.split(r'\n\s*\n',clean) if p.strip()]
    if len(chunks)==1 and len(clean)>78:
        chunks=re.split(r'(?<=[。！？])\s*',clean);chunks=[x for x in chunks if x]
    parts=chunks[:2]+([' '.join(chunks[2:])] if len(chunks)>2 else [])
    if not parts or any(x.startswith('-') or SEP in x for x in parts):return [text]
    return parts


def follow_up(text):
    text=text.strip()
    return len(text)<=96 and '@' not in text and bool(re.match(
        r'^(?:那|所以|然后|还有呢|继续|再说|详细点|为什么|怎么回事|具体呢|你觉得|刚才|上面|这个|这件事|what about\b|and then\b|why\b)',text,re.I))


def burst(rows,owner):
    """Only combine contiguous, short plain owner messages. Never absorb a command or file."""
    from datetime import datetime
    group=[]
    for row in rows[:4]:
        body=(row.get('body') or '').strip()
        if (row.get('author_id')!=owner or row.get('kind')!='text' or not body or len(body)>160
            or row.get('attachment') or row.get('attachments') or row.get('quoted_message_id')
            or body.startswith(('[附件]','查知识库','知识库检索','知识库操作','在线：','/','@')) or deliverable(body)
            or re.search(r'删除|清空|转账|付款|发送给|执行命令|覆盖|撤销|取消|停止',body)):break
        try:stamp=datetime.fromisoformat(row['created_at'].replace('Z','+00:00')).timestamp()
        except (KeyError,ValueError,AttributeError):break
        if group and (row['sequence']!=group[-1]['sequence']+1 or not 0<=stamp-last<=1.4 or stamp-start>3):break
        if not group:start=stamp
        last=stamp;group.append(row)
    return group or rows[:1]


def room_style(profile):
    # Only allow style tags into a group; never send a private profile, fact or instruction.
    source=' '.join(str(profile.get(k,'')) for k in ('soul','agent','role'))
    tags=[word for word in ('沉稳','严谨','直爽','活泼','幽默','温和','简练','耐心','务实','细致','主动') if word in source]
    return '表达风格：'+'、'.join(tags[:3])+'。' if tags else ''
