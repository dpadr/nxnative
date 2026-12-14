import csv,sys,re
rows={}
for g,f in (('OoT','ledger_oot.tsv'),('PRAG','ledger_pragmata.tsv')):
    for r in csv.DictReader(open(f),delimiter='\t'):
        d=rows.setdefault((g,r['key'][:8],r['stage']),{}); d[r['layer']]=r
def n(d,l,c='instr'):
    try: return int(d[l][c])
    except: return None
def kv(d,l,k):
    m=re.search(k+r'=(\d+)',d.get(l,{}).get('notes','') or ''); return int(m.group(1)) if m else 0
out=[]
for (g,k,st),d in rows.items():
    s=n(d,'SASS'); 
    if s is None or s<300: continue
    agx=n(d,'AGX'); air=n(d,'AIR'); fin=agx or air
    st_={'front(SASS>IR.opt)':n(d,'IR.opt')-s,'passes(IR.opt>final)':n(d,'IR.final')-n(d,'IR.opt'),
         'MSL codegen':n(d,'MSL')-n(d,'IR.final'),'inline(MSL>AIR)':air-n(d,'MSL'),'AGX backend':(agx-air) if agx else 0}
    top=max(st_,key=st_.get)
    calls=kv(d,'IR.final','call'); sb=kv(d,'IR.final','sbuf_ld')
    dl=(n(d,'IR.xform','live') or 0)-(n(d,'IR.opt','live') or 0)
    cause = 'raw-VA lookup' if calls>=50 and dl<10 else 'ShufflePass+lookup' if dl>=10 else 'sparse sbuf load' if sb>0 else 'other'
    out.append((fin-s,g,k,st,s,n(d,'SASS','regs'),n(d,'IR.opt'),n(d,'IR.final'),n(d,'MSL'),air,agx,n(d,'AGX','regs'),top,st_[top],cause,calls,sb,dl))
out.sort(reverse=True)
print('growth\tgame\tkey\tst\tSASS\tregs\tIR.opt\tIR.fin\tMSL\tAIR\tAGX\tAGXregs\ttop step\tstep+\tcause\tcalls\tsbuf\tdlive')
for o in out: print('\t'.join(map(str,o)))
