"""Check the weekly report fields against independently computed SQL values (whole CNY)."""
import re
from decimal import Decimal

FIELD = re.compile(r'(净销售额|净额|退款金额|退款额|退款|销售金额|销售额|销售)'
                   r'(?:合计|为|共|：|:|\s)*([+-]?[0-9]+(?:\.[0-9]+)?)(?![0-9.])')


def matches(section, expected):
    values = {}
    for label, value in FIELD.findall(section):
        key = 'net' if label.startswith('净') else 'refunds' if label.startswith('退') else 'sales'
        if key in values:
            return False
        values[key] = Decimal(value)
    return values == expected


def check(total, regions, truth):
    if set(truth) != {'total', '华东', '华南'} or not matches(total, truth['total']):
        return False
    anchors = list(re.finditer(r'华东|华南', regions))
    if len(anchors) != 2 or len({a.group() for a in anchors}) != 2:
        return False
    return all(matches(regions[a.end():end], truth[a.group()])
               for a, end in zip(anchors, [anchors[1].start(), len(regions)]))
