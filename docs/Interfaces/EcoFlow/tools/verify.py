import json, sys
def uv(h):
  b=bytes.fromhex(h); out=[];r=s=0
  for c in b:
    r|=(c&0x7f)<<s; s+=7
    if c<0x80: out.append(r); r=s=0
  return out
hm=lambda m:f'{m//60:02d}:{m%60:02d}'
def rows(lst, u):
  lst=lst if isinstance(lst,list) else [lst]; o=[]
  for x in lst:
    g=(lambda n:x.get(str({1:2,2:3,3:4,7:10,8:11,9:12}[n]))) if u else (lambda n:x.get(str(n)))
    v=g(7); tt=uv(v) if isinstance(v,str) else [v or 0]
    c=g(8)
    task=f"chg {c['3'].get('2')}% {c['3'].get('3','-')}W" if isinstance(c,dict) and isinstance(c.get('3'),dict) else 'dsg'
    o.append(f"#{g(2)} on={g(3) or 0} {hm(tt[0]&0xffff)}-{hm(tt[0]>>16)} {task}")
  return o
since=sys.argv[2]; prev={}
for line in open(sys.argv[1],encoding='utf-8'):
  try: r=json.loads(line)
  except Exception: continue
  if r.get('t','')<since: continue
  if 'sent' in r: print(r['t'],'SENT',r['sent']); continue
  tp=r.get('topic','')
  for h in r.get('headers',[]):
    t=h.get('pdata_tree') or {}
    if not isinstance(t,dict): continue
    if 'set_reply' in tp and h.get('cmd_id') in (17,18,38) and t.get('1')!=23 and ('595' in json.dumps(t) or t.get('1')==39 or h.get('cmd_id')==18):
      print(r['t'],'REPLY', 'ultra' if 'ultra' in tp else 'es', h.get('cmd_id'), json.dumps(t)[:200])
    for dev,key,u in (('ultra','584',True),('es','40',False)):
      if dev in tp and key in t and h.get('cmd_id') in (21,39):
        cur=rows(t[key]['1'],u)
        if cur!=prev.get(dev): print(r['t'],dev.upper(),cur); prev[dev]=cur
