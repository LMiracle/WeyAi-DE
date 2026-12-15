"""Isolated, stdlib-only fixed-schema aggregation. Do not mount a workspace or give it credentials."""
import csv,hashlib,io,json,os,re,sys
from datetime import datetime,timedelta
from pathlib import Path
NAMES=('sales.csv','refunds.csv');START='2026-11-30T00:00:00+08:00';END='2026-12-07T00:00:00+08:00'
def need(condition,code):
 if not condition:raise ValueError(code)
def inside(s):
 need(re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+08:00',s) is not None,'TIMESTAMP');dt=datetime.fromisoformat(s);return datetime.fromisoformat(START)<=dt<datetime.fromisoformat(END)
def rows(blob,columns):
 need(len(blob)<64000,'SIZE');dr=csv.DictReader(io.StringIO(blob.decode('utf-8-sig')));need(dr.fieldnames==columns.split(','),'SCHEMA')
 for r in dr:
  need(None not in r and all(isinstance(v,str) and v for v in r.values()),'BAD_ROW');need(re.fullmatch(r'[0-9]{1,9}',r['cny']) is not None,'MONEY');yield r

def aggregate(data,stage):
 need(stage in ('total','region') and set(data)==set(NAMES),'SCOPE');orders={};refunds=set();report={}
 def add(region,k,n):
  v=report.setdefault(region,dict(sales=0,refunds=0,net=0));v[k]+=n;v['net']=v['sales']-v['refunds']
 for r in rows(data['sales.csv'],'order,sold_at,region,cny'):
  o=r['order'];region=r['region'];need(re.fullmatch('O[0-9]+',o) and o not in orders and region in ('华东','华南'),'INVALID_ORDER');orders[o]=region
  if inside(r['sold_at']):add(region,'sales',int(r['cny']))
 for r in rows(data['refunds.csv'],'refund,order,refunded_at,cny'):
  ident=r['refund'];need(re.fullmatch('R[0-9]+',ident) and ident not in refunds and r['order'] in orders,'INVALID_REFUND');refunds.add(ident)
  if inside(r['refunded_at']):add(orders[r['order']],'refunds',int(r['cny']))
 return {k:sum(v[k] for v in report.values()) for k in ('sales','refunds','net')} if stage=='total' else dict(sorted(report.items()))

def main(stage):
 root=Path('/tables');files=sorted(p.name for p in root.iterdir());need(files==sorted(NAMES) and os.geteuid()==65534,'ISOLATION');data={};dig={}
 for name in NAMES:
  p=root/name;need(p.is_file() and not p.is_symlink() and bool(os.statvfs(p).f_flag & os.ST_RDONLY),'MOUNT_NOT_READONLY');data[name]=p.read_bytes();dig[name]=hashlib.sha256(data[name]).hexdigest()
 payload=aggregate(data,stage);return dict(payload=payload,audit=dict(uid=os.geteuid(),files=files,readOnly=True,sha256=dig,window=[START,END],basis='refund_at_in_window',currency='CNY'))
if __name__=='__main__':print(json.dumps(main(sys.argv[1]),ensure_ascii=True))
