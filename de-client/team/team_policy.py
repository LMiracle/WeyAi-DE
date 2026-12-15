"""Fail-closed addressing for a fixed two-role, whole-week pilot. No model decides access."""
import re

ROLES={'A-sales':('销售','sales','销售额'),'A-finance':('财务','refunds','退款额')}
AUDIENCE={'A-backup':'human','A-peer':'human',**{e:'agent' for e in ROLES}}
CLARIFY='这项工作需要销售还是财务处理？请指定一位。'
ASK=r'(?:(?:请你?|麻烦你?|帮我|帮忙|分别|各自|一起|来)\s*)*(?:核对|核算|统计|汇总|查看|确认|查询|检查|报一下|算一下|复核|查一下|查|给我|告诉我)'
BOTH=r'(?:@A-sales|销售)(?:和|与|、|及|\s+)(?:@A-finance|财务)|(?:@A-finance|财务)(?:和|与|、|及|\s+)(?:@A-sales|销售)'


def decide(emp,text):
    if emp not in ROLES or not isinstance(text,str) or not 0<len(text)<=800:return 'yield'
    if re.search(r'[“”「」『』"`]|更正|改为|作废|停止|取消|不要|不必|别查|不用|暂停|明细|净额|区域|上周|下周|上期|昨日|私聊|附件',text):return 'yield'
    mine=False
    for clause in re.split('[;；\n]',text):
        clause=clause.strip()
        if re.match(r'^(?:运营[，,:：、\s]+|你们谁|谁来|哪位)(?:来|能|可以)?'+ASK,clause):
            return 'clarify' if emp=='A-sales' else 'yield'
        m=re.fullmatch(r'('+BOTH+r'|@A-sales|@A-finance|销售|财务)(?:[\s,，:：、]+|(?=[\u4e00-\u9fff]))(.+)',clause)
        if not m:continue
        target,task=m.groups()
        if '@' in task or not re.search('本周|这周',task):continue
        if not (re.match(ASK,task) or re.search(r'(多少|几元|是啥)[？?。!！]*$',task)):continue
        alias,metric,_=ROLES[emp]
        if target not in (alias,'@'+emp) and not re.fullmatch(BOTH,target):continue
        if ('销售' if metric=='sales' else '退款') in task:mine=True
    return 'work' if mine else 'yield'


def render(emp,result):
    _,metric,label=ROLES[emp]
    other='refunds' if metric=='sales' else 'sales'
    if not (type(result) is dict and set(result)=={'sales','refunds','net'} and
            all(type(v) is int for v in result.values()) and result[other]==0 and
            result[metric]>=0 and result['net']==result['sales']-result['refunds']):
        raise ValueError('WRONG_DISCLOSURE')
    return f'本周{label}{result[metric]}元。'
