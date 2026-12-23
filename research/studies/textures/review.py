import sys,statistics,math
def review(lines):
    times={}; ok=set()
    for line in lines:
        a=line.split()
        if not a:continue
        if a[0]=='time':
            f,w,r,i=map(int,a[1:5]);v=float(a[5]);k=f,w,r,i
            if k in times or not (0<v<math.inf):raise ValueError(line)
            times[k]=v
        if a[0]=='verified':
            ok.add(tuple(map(int,a[1:3])))
    expected={(f,w) for f in (70,92) for w in (480,640,1440)}
    if ok!=expected or len(times)!=216:raise ValueError(('incomplete',ok,len(times)))
    for f,w in sorted(ok):
        p,b,c=[[times[f,w,r,i] for r in range(12)] for i in range(3)]
        print(f,w,'direct vs private %+.2f%%, repeat absolute median %.2f%%'%tuple(statistics.median([100*fn(y/x-1) for x,y in zip(p,a)]) for a,fn in [(b,float),(c,abs)]))
        paired=[100*(2*y/(x+z)-1) for x,y,z in zip(p,b,c)]
        repeat=[100*abs(z/x-1) for x,z in zip(p,c)]
        slower=sum(y>max(x,z) for x,y,z in zip(p,b,c))
        print('  median us private/linear/repeat %.4f %.4f %.4f; vs mean of controls %+.2f%%; max repeat %.2f%%; slower than both %d/12' %
              (statistics.median(p),statistics.median(b),statistics.median(c),statistics.median(paired),max(repeat),slower))
if sys.argv[1]=='smoke':
    rows=[f'verified {f} {w}' for f in [70,92] for w in [480,640,1440]]
    rows.extend(f'time {f} {w} {r} {i} {100+i}' for f in [70,92] for w in [480,640,1440] for r in range(12) for i in range(3))
    review(rows)
    try:review(rows[:-1])
    except ValueError:pass
    else:raise AssertionError('accepted partial')
else:review(open(sys.argv[1]))
