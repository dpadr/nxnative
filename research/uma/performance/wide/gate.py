import re
def select(log,ok):
    assert re.findall(r'T349 p9 snapshot (\d+)',log)==['1','2']
    snapshots=[{},{}]
    for a,x,total in re.findall(r'T349 p7 audit (\d+) (\d+) (\d+)',log):
        snapshots[int(a)-1][int(x)]=int(total)
    assert snapshots[0]==snapshots[1] and snapshots[0],'incomplete or changing audit'
    bound=set(re.findall(r'T349 p9 bind \d+ (\w{16})_b alt=1',log))
    keep=[]
    for key,j in ok.items():
        counts=[sum(snapshots[0].get(21*j+7*k+b,0) for k in range(3)) for b in range(7)]
        valid=key in bound and min(counts[:3])>0 and not any(counts[3:])
        print(key,counts,'direct' if valid else 'stock')
        if valid:keep.append(key)
    assert keep
    return keep
