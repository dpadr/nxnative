import re
def readback(log):
    samples={1:{},2:{}}
    for m in re.findall(r'T349 p7 audit (\d+) (\d+) (\d+)',log):
        n,i,v=map(int,m)
        if i in samples[n]: raise ValueError('duplicate readback')
        samples[n][i]=v
    x=samples[1]
    if set(x)!=set(range(42)) or x!=samples[2]:raise ValueError('incomplete or changing GPU counters')
    errors=[]
    for i in range(6):
        label=('fragment','vertex')[i//3]+' '+('group','vector','word')[i%3]
        vals=[x[i*7+j] for j in range(7)]
        print(label,'sample counts',vals[:3],'violation flags (heap, unmapped, delta, split)',vals[3:])
        if not all(vals[:3]) or any(vals[3:]):errors.append(label)
    if errors: raise ValueError('direct run blocked by '+str(errors))
