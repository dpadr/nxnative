# CPU samples of the NVN queue replay thread from a time-profile export (2026-11-09). usage: replayprof.py <time-profile.xml> [top]
# The xml is `xcrun xctrace export --xpath '/trace-toc/run/data/table[@schema="time-profile"]'` of a Time Profiler trace of dmhost.
import sys, collections, xml.etree.ElementTree as ET
root=ET.parse(sys.argv[1]).getroot(); ids={}
for e in root.iter():
    if 'id' in e.attrib: ids[e.attrib['id']]=e
R=lambda e: ids[e.attrib['ref']] if 'ref' in e.attrib else e
leaf=collections.Counter(); host=collections.Counter(); incl=collections.Counter(); n=0; drv=0
for row in root.iter('row'):
    th=row.find('thread')
    if th is None: continue
    th=R(th)
    if 'NVN queue replay' not in th.get('fmt',''): continue
    st=row.find('thread-state')
    if st is not None and R(st).get('fmt','Running')!='Running': continue
    bt=row.find('tagged-backtrace') or row.find('backtrace')
    if bt is None: continue
    bt=R(bt); fr=[R(f) for f in bt.findall('frame')]
    names=[f.get('name','?') for f in fr]
    bins=[]
    for f in fr:
        b=f.find('binary'); bins.append(R(b).get('name','') if b is not None else '')
    n+=1
    leaf[(names[0][:60],bins[0])]+=1
    # innermost dmhost frame, and whether a system frame is below it
    k=next((i for i,b in enumerate(bins) if b=='dmhost'),None)
    if k is None: host[('(no dmhost frame)',)] +=1; continue
    sysb=bins[0] if k>0 else ''
    host[(names[k][:40], 'sys:'+sysb[:24] if sysb else 'own')]+=1
    for nm in set(names[k:]):
        incl[nm[:40]]+=1
top=int(sys.argv[2]) if len(sys.argv)>2 else 40
print(f'replay samples running: {n}')
print('\n# innermost dmhost function (and the system library below it)')
for k,v in host.most_common(top): print(f'{100*v/n:5.1f}%  {k}')
print('\n# inclusive (dmhost functions on the stack)')
for k,v in incl.most_common(top): print(f'{100*v/n:5.1f}%  {k}')

# Option (a) split (issue #2096): what could run ahead of an event without reading game memory or encoding Metal
B={'encode_args_','tex_by_id','pool_gpu','pool_entry','tex_mtl_','mtl_gpu_addr','pool_find','nvn_dirty_since_cached','img_binding','img_fit','treg_tex','tex_get','ubp_get','ub_shadow','um_overlay','ubc_push','tex_fast_rid','mtl_gva_fwd','gs_fwd','enc_r_vbuf','vis_snapshot'}
COMMIT={'mtl_sub_commit','mtl_sub_begin','mtl_prepare'}
PLAN={'fb_prepare','fb_tile_plan','rt_dims','pso_get_','pc_get','pso_get','fz_next','gw_put_in','rp_flush'}
SYSB=('AGX','Metal','IOGPU','libobjc','IOKit')
cat=collections.Counter()
for row in root.iter('row'):
    th=row.find('thread')
    if th is None or 'NVN queue replay' not in R(th).get('fmt',''): continue
    bt=row.find('tagged-backtrace')
    if bt is None: bt=row.find('backtrace')
    if bt is None: continue
    fr=[R(f) for f in R(bt).findall('frame')]; names=[f.get('name','') for f in fr]
    b0=fr[0].find('binary'); b0=R(b0).get('name','') if b0 is not None else ''
    s=set(names)
    if s&COMMIT: c='commit / command-buffer setup (at the gate)'
    elif s&B: c='binding resolution: reads game memory or live pool state (textures, handles, uniforms, addresses)'
    elif b0.startswith(SYSB) or any(n.startswith(('enc_','m4_','mtk_encode','rp_begin','blit_open','mtl_queue_activate')) for n in names[:4]): c='Metal encoding calls (driver, and our encoder open/close wrappers)'
    elif s&PLAN: c='planning and pipeline lookups (pure)'
    else: c='command parse and own state code (pure)'
    cat[c]+=1
t=sum(cat.values()); print('\n# option (a) split')
for k,v in cat.most_common(): print(f'{100*v/t:5.1f}%  {k}')
