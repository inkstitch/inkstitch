"""Experimental medial-axis conversion, coordinates in millimetres."""
import numpy as np
from collections import defaultdict

def raster(rings, step, nonzero=False):
    p=np.concatenate(rings); origin=p.min(0)-3*step
    w,h=np.ceil((p.max(0)-origin)/step).astype(int)+4
    if w*h>4_000_000: raise ValueError('Object too large for raster resolution')
    m=np.zeros((h,w),bool)
    xs=origin[0]+np.arange(w)*step
    events=[[] for _ in range(h)]; directions=[[] for _ in range(h)]
    for r in rings:
        for a,b in zip(r,np.roll(r,-1,axis=0)):
            if a[1]==b[1]: continue
            y0=max(0,int(np.ceil((min(a[1],b[1])-origin[1])/step)))
            y1=min(h,int(np.ceil((max(a[1],b[1])-origin[1])/step)))
            for y in range(y0,y1):
                yy=origin[1]+y*step
                if (a[1]>yy)==(b[1]>yy): continue
                events[y].append(a[0]+(yy-a[1])*(b[0]-a[0])/(b[1]-a[1])); directions[y].append(1 if b[1]>a[1] else -1)
    for y,(hits,signs) in enumerate(zip(events,directions)):
        if nonzero:
            order=np.argsort(hits); winding=np.r_[0,np.cumsum(np.asarray(signs)[order])]; m[y]=winding[np.searchsorted(np.asarray(hits)[order],xs,side='right')]!=0
        else: m[y]=np.searchsorted(sorted(hits),xs,side='right')%2==1
    return m,origin

def thin(m):
    m=m.copy()
    while True:
        changed=False
        for k in (0,1):
            p=[np.roll(np.roll(m,-dy,0),-dx,1) for dy,dx in [(-1,0),(-1,1),(0,1),(1,1),(1,0),(1,-1),(0,-1),(-1,-1)]]
            n=sum(x.astype(np.uint8) for x in p); t=sum((~p[i]&p[(i+1)%8]).astype(np.uint8) for i in range(8))
            a,b,c,d,e,f,g,h=p
            cond=~(a&c&e)&~(c&e&g) if k==0 else ~(a&c&g)&~(a&e&g)
            kill=m&(n>=2)&(n<=6)&(t==1)&cond
            if kill.any(): m[kill]=False; changed=True
        if not changed: return m

def graph(m):
    pts=set(map(tuple,np.argwhere(m))); g={}
    for y,x in pts:
        v=[]
        for dy in (-1,0,1):
            for dx in (-1,0,1):
                if not (dy or dx) or (y+dy,x+dx) not in pts: continue
                if dy and dx and ((y+dy,x) in pts or (y,x+dx) in pts): continue
                v.append((y+dy,x+dx))
        g[y,x]=v
    return g

def chains(g):
    seen=set(); result=[]
    def walk(a,b):
        q=[a,b]; seen.add(frozenset((a,b)))
        while len(g[b])==2:
            c=next(x for x in g[b] if x!=a); edge=frozenset((b,c))
            if edge in seen: break
            seen.add(edge); q.append(c); a,b=b,c
        return q
    for a in list(g):
        if len(g[a])!=2:
            for b in g[a]:
                if frozenset((a,b)) not in seen: result.append(walk(a,b))
    for a in g:
        for b in g[a]:
            if frozenset((a,b)) not in seen: result.append(walk(a,b))
    return result

def reconstruct_chains(g, step, paths=None):
    """Pair incident branches by continuation angle, retaining every original edge.
    Look beyond pixel stair steps; allow V-shaped bends but not hairpins.
    """
    paths=chains(g) if paths is None else paths
    ports=defaultdict(list)
    for i,c in enumerate(paths):
        if c[0]==c[-1]: continue
        for end in (0,1):
            q=np.asarray(c if end==0 else c[::-1],float)
            v=q[min(len(q)-1,max(2,int(.45/step)))]-q[0]
            norm=np.linalg.norm(v)
            if norm>0: ports[c[0] if end==0 else c[-1]].append((i,end,v/norm))
    paired={}
    for node,items in ports.items():
        choices=[]
        for k,(i,e,u) in enumerate(items):
            for j,f,v in items[k+1:]:
                if i==j: continue
                score=-float(np.dot(u,v))
                if score>=.15: choices.append((score,(i,e),(j,f)))
        for _,a,b in sorted(choices,reverse=True):
            if a not in paired and b not in paired: paired[a]=b; paired[b]=a
    used=set(); result=[]
    starts=[(i,e) for i in range(len(paths)) for e in (0,1) if (i,e) not in paired]
    starts += [(i,0) for i in range(len(paths))]
    for i,e in starts:
        if i in used: continue
        chain=[]
        while i not in used:
            used.add(i); q=paths[i] if e==0 else paths[i][::-1]
            chain.extend(q if not chain else q[1:])
            nxt=paired.get((i,1-e))
            if nxt is None: break
            i,e=nxt
        result.append(chain)
    return result

def resample(p, spacing):
    d=np.r_[0,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))]; t=np.linspace(0,d[-1],max(5,int(np.ceil(d[-1]/spacing))+1)); return np.column_stack([np.interp(t,d,p[:,i]) for i in range(2)])

def convert(rings, minimum=.7, maximum=7, step=.12, spacing=.6):
    # Bound raster size without changing the physical rail coordinates.
    extent=np.ptp(np.concatenate(rings),axis=0)
    while np.prod(np.ceil(extent/step)+9)>3_000_000: step*=1.25
    if step>minimum/3: return [],f'Object too large for safe sampling ({step:.3f} mm)'
    m,o=raster(rings,step); g=graph(thin(m)); paths=chains(g)
    # Remove short terminal spurs caused by corners; never remove a whole component.
    for _ in range(12):
        spurs=[c for c in chains(g) if len(c)*step <= max(1.0, minimum*2.5) and ((len(g[c[0]])==1 and len(g[c[-1]])>2) or (len(g[c[-1]])==1 and len(g[c[0]])>2))]
        if not spurs: break
        for c in spurs:
            if len(g.get(c[0],[]))>2: c=c[::-1]
            for k in c[:-1]:
                for j in g.get(k,[])[:]: g[j].remove(k)
                g.pop(k,None)
    paths=chains(g)
    if any(len(v)>2 for v in g.values()): return [],'branching skeleton'
    a=np.concatenate(rings); b=np.concatenate([np.roll(r,-1,axis=0) for r in rings]); v=b-a
    def cross(u,v): return u[...,0]*v[...,1]-u[...,1]*v[...,0]
    def section(p,n):
        den=cross(n,v); valid=abs(den)>1e-10; q=a-p
        t=np.divide(cross(q,v),den,out=np.zeros_like(den),where=valid); u=np.divide(cross(q,n),den,out=np.zeros_like(den),where=valid)
        t=t[valid&(u>=-1e-8)&(u<=1+1e-8)]; lo=t[t< -1e-6]; hi=t[t>1e-6]
        if not len(lo) or not len(hi): raise ValueError('No opposing edges')
        return p+n*lo.max(),p+n*hi.min()
    output=[]
    for chain in paths:
        if len(chain)<5: continue
        p=np.array(chain)[:,::-1]*step+o; loop=chain[0]==chain[-1]
        if loop:
            # Split closed rings into open columns at opposite points.
            mid=len(p)//2; pieces=[p[:mid+1],p[mid:]]
        else: pieces=[p]
        for p in pieces:
            if len(p)<5: return [],'short segment'
            # Smooth grid stair-steps without moving endpoints.
            for _ in range(3): p[1:-1]=(p[:-2]+2*p[1:-1]+p[2:])/4
            p=resample(p,spacing)
            if not loop:
                # Extend open axes towards end caps to reduce lost end coverage.
                for idx,other in [(0,1),(-1,-2)]:
                    direction=p[idx]-p[other]; direction/=np.linalg.norm(direction)
                    try:
                        _,end=section(p[idx],direction)
                        distance=np.linalg.norm(end-p[idx]); advance=max(0,distance-step*.35)
                        if advance>step: p[idx]+=direction*advance
                    except ValueError: pass
                p=resample(p,spacing)
            tangent=np.gradient(p,axis=0); norm=np.linalg.norm(tangent,axis=1)
            if np.any(norm<1e-9): return [],'degenerate axis'
            n=np.column_stack([-tangent[:,1],tangent[:,0]])/norm[:,None]
            try: lr=np.array([section(q,z) for q,z in zip(p,n)])
            except ValueError as e: return [],str(e)
            widths=np.linalg.norm(lr[:,1]-lr[:,0],axis=1)
            good=(widths>=minimum)&(widths<=maximum)
            ids=np.flatnonzero(good)
            if len(ids)<5 or not good[ids[0]:ids[-1]+1].all(): return [],'width outside limits'
            # Terminal samples may hit a sloping cap rather than both sides.
            lr=lr[ids[0]:ids[-1]+1]
            output.append((lr[:,0],lr[:,1]))
    if not output: return [],'no usable axis'
    # Reject large gaps or spill; compare raster footprint to original.
    cover=np.zeros_like(m); xs=o[0]+np.arange(m.shape[1])*step
    for l,r in output:
        poly=np.concatenate([l,r[::-1]]); a=poly; b=np.roll(poly,-1,axis=0)
        for y in range(m.shape[0]):
            yy=o[1]+y*step; sel=(a[:,1]>yy)!=(b[:,1]>yy); aa=a[sel]; bb=b[sel]
            hits=aa[:,0]+(yy-aa[:,1])*(bb[:,0]-aa[:,0])/(bb[:,1]-aa[:,1])
            cover[y]|=np.searchsorted(np.sort(hits),xs,side='right')%2==1
    if (m&~cover).sum()/max(1,m.sum())>.10 or (cover&~m).sum()/max(1,m.sum())>.06: return [],'coverage check failed'
    return output,'OK'


def safe_runs(q, minimum_points=3):
    """Split at folded or excessively skewed rail cells; leave rejected area for fill."""
    def cross(a,b): return a[0]*b[1]-a[1]*b[0]
    start=0
    for i in range(len(q)-1):
        a,b=q[i]; d,c=q[i+1]; w=b-a; z=c-d
        # All four corners must have consistent orientation (convex cell).
        poly=[a,b,c,d]; signs=[cross(poly[(j+1)%4]-poly[j],poly[(j+2)%4]-poly[(j+1)%4]) for j in range(4)]
        folded=min(signs)<-1e-8 and max(signs)>1e-8
        turn=np.dot(w,z)/max(1e-12,np.linalg.norm(w)*np.linalg.norm(z))
        if folded or turn<.35:
            if i+1-start>=minimum_points: yield q[start:i+1]
            start=i+1
    if len(q)-start>=minimum_points: yield q[start:]

def valid_column(l,r):
    q=np.stack([l,r],axis=1)
    runs=list(safe_runs(q,2))
    return len(runs)==1 and len(runs[0])==len(q)

def polygon_footprint(poly, origin, step, shape):
    """Rasterize a polygon only inside its grid bounding box (even-odd rule)."""
    bound=np.array(shape[::-1]); o=origin
    lo=np.clip(np.floor((poly.min(0)-o)/step).astype(int),0,bound)
    hi=np.clip(np.ceil((poly.max(0)-o)/step).astype(int)+1,lo,bound)
    x0,y0=lo; x1,y1=hi
    aa=poly; bb=np.roll(poly,-1,axis=0); xs=o[0]+np.arange(x0,x1)*step
    out=np.zeros((y1-y0,x1-x0),bool)
    for i,y in enumerate(range(y0,y1)):
        yy=o[1]+y*step; sel=(aa[:,1]>yy)!=(bb[:,1]>yy); x=aa[sel]; z=bb[sel]
        hits=x[:,0]+(yy-x[:,1])*(z[:,0]-x[:,0])/(z[:,1]-x[:,1]); out[i]=np.searchsorted(np.sort(hits),xs,side='right')%2==1
    return out,np.s_[y0:y1,x0:x1]


def limit_branch_section(left, right, step):
    """Bound a one-sided excursion along a crossing branch, in mm."""
    short = min(left, right)
    if max(left, right) <= max(1.05, 2.45*short, short+5*step):
        return left, right
    reach = short + max(.12, 1.5*step)
    return min(left, reach), min(right, reach)


def limit_width_spikes(sections, centers, step):
    """Use nearby sections from the same run to restrict flares at junctions."""
    if len(sections)<4: return sections
    vec = sections-centers[:,None,:]
    radii = np.linalg.norm(vec,axis=2)
    width = radii.sum(1)
    if width.max()<1.25: return sections
    result = sections.copy()
    for i in np.flatnonzero(width>=1.25):
        near = radii[max(0,i-4):i+5]
        typical = np.median(near,axis=0)
        if width[i] <= max(1.55*typical.sum(),typical.sum()+max(.48,4*step)):
            continue
        limits = typical + max(.1,step)
        factors = np.minimum(1., limits/np.maximum(radii[i],1e-10))
        result[i] = centers[i]+vec[i]*factors[:,None]
    return result


def convert_branching(rings, minimum=.7, maximum=7, step=.12, spacing=.6, nonzero=False, shorter=False, trace=True, stats=None, reconstruct=False):
    """Conservative branch conversion: retain unconverted pixels as fill."""
    m,o=raster(rings,step,nonzero); g=graph(thin(m))
    a=np.concatenate(rings); b=np.concatenate([np.roll(r,-1,axis=0) for r in rings]); v=b-a
    def cross(u,v): return u[...,0]*v[...,1]-u[...,1]*v[...,0]
    def section(p,n):
        den=cross(n,v); valid=abs(den)>1e-10; q=a-p
        t=np.divide(cross(q,v),den,out=np.zeros_like(den),where=valid); u=np.divide(cross(q,n),den,out=np.zeros_like(den),where=valid)
        t=t[valid&(u>=-1e-8)&(u<=1+1e-8)]; lo=t[t< -1e-6]; hi=t[t>1e-6]
        if not len(lo) or not len(hi): return None
        left, right = -lo.max(), hi.min()
        a1, b1 = limit_branch_section(left, right, step)
        if a1 < left or b1 < right:
            reject("limited branch sections")
        return np.array([p-n*a1,p+n*b1])
    def footprint(poly): return polygon_footprint(poly,o,step,m.shape)
    cover=np.zeros_like(m); cols=[]
    def reject(key):
        if stats is not None: stats[key]=stats.get(key,0)+1
    base=chains(g)
    paths=reconstruct_chains(g,step,base) if reconstruct else base
    if reconstruct and stats is not None: stats["reconstructed paths"] = stats.get("reconstructed paths",0)+max(0,len(base)-len(paths))
    for chain in sorted(paths,key=len,reverse=True):
        if len(chain)*step<(max(step*3, .25) if reconstruct else max(.65 if shorter else 2,spacing*3)):
            reject("short axis"); continue
        p=np.array(chain)[:,::-1]*step+o
        for _ in range(2 if reconstruct else 5):
            sm=(p[:-2]+2*p[1:-1]+p[2:])/4
            if reconstruct:
                u=p[1:-1]-p[:-2]; v2=p[2:]-p[1:-1]; sharp=(u*v2).sum(1)<.5*np.linalg.norm(u,axis=1)*np.linalg.norm(v2,axis=1); sm[sharp]=p[1:-1][sharp]
            p[1:-1]=sm
        p=resample(p,min(spacing,.30)); t=np.gradient(p,axis=0); norm=np.linalg.norm(t,axis=1); n=np.column_stack([-t[:,1],t[:,0]])/np.maximum(norm[:,None],1e-9)
        lr=[section(q,z) for q,z in zip(p,n)]; good=np.array([x is not None and minimum<=np.linalg.norm(x[1]-x[0])<=maximum for x in lr]); ids=np.flatnonzero(good)
        for run in np.split(ids,np.flatnonzero(np.diff(ids)>1)+1):
            if len(run)<(3 if reconstruct else 5):
                reject("short valid run"); continue
            raw = np.array([lr[i] for i in run])
            limited = limit_width_spikes(raw,p[run],step)
            too_small = np.linalg.norm(limited[:,1]-limited[:,0],axis=1)<minimum
            limited[too_small] = raw[too_small]
            segments=list(safe_runs(limited,3))
            if not segments: reject("folded rails")
            while segments:
                q=segments.pop(0)
                l,r=q[:,0],q[:,1]; mask,sl=footprint(np.concatenate([l,r[::-1]])); area=mask.sum()
                if reconstruct:
                    length=np.linalg.norm(np.diff((l+r)/2,axis=0),axis=1).sum()
                    if length<max(.20,.45*np.median(np.linalg.norm(r-l,axis=1))): reject("short relative to width"); continue
                if area<(4 if reconstruct else 5 if shorter else 10): reject("small area"); continue
                if (mask&~m[sl]).sum()>area*.025 and reconstruct:
                    # Locally contract only offending rail cells; keep the centreline.
                    original_q=q.copy(); fixed=q.copy()
                    bad=set()
                    for i in range(len(q)-1):
                        cell,cell_sl=footprint(np.array([q[i,0],q[i,1],q[i+1,1],q[i+1,0]]))
                        if (cell&~m[cell_sl]).any(): bad.update((i,i+1))
                    for factor in (.95,.85,.75):
                        fixed=original_q.copy()
                        for i in bad:
                            center=original_q[i].mean(axis=0)
                            fixed[i]=center+(original_q[i]-center)*factor
                        ll,rr=fixed[:,0],fixed[:,1]
                        if np.min(np.linalg.norm(rr-ll,axis=1))<minimum or not valid_column(ll,rr): continue
                        trial,trial_sl=footprint(np.concatenate([ll,rr[::-1]])); total=trial.sum()
                        if total and (trial&~m[trial_sl]).sum()<=total*.025 and total>=area*.75:
                            l,r,mask,area,sl=ll,rr,trial,total,trial_sl
                            reject("locally repaired candidates"); break
                if (mask&~m[sl]).sum()>area*.025:
                    reject("outside outline")
                    if reconstruct and len(q)>=5:
                        mid=len(q)//2; segments.extend([q[:mid+1],q[mid:]])
                    continue
                if (mask&cover[sl]).sum()>area*.08: reject("overlap"); continue
                cols.append((l,r)); cover[sl]|=mask
    if not cols: return [],[],0
    if not trace: return cols,[],float((cover&m).sum()/max(1,m.sum()))
    # Trace the exposed edges of remaining raster cells, in half-grid coordinates.
    rem=m&~cover; edges=defaultdict(list)
    for y,x in np.argwhere(rem):
        for dy,dx,start,end in [(-1,0,(x,y),(x+1,y)),(0,1,(x+1,y),(x+1,y+1)),(1,0,(x+1,y+1),(x,y+1)),(0,-1,(x,y+1),(x,y))]:
            if not rem[y+dy,x+dx]: edges[start].append(end)
    contours=[]
    while edges:
        start=next(iter(edges)); cur=start; pts=[start]
        while cur in edges:
            nxt=edges[cur].pop();
            if not edges[cur]: del edges[cur]
            cur=nxt
            if cur==start: break
            pts.append(cur)
        if cur==start and len(pts)>=4:
            q=np.array(pts); keep=np.any((q-np.roll(q,1,axis=0))!=(np.roll(q,-1,axis=0)-q),axis=1); contours.append((q[keep]-.5)*step+o)
    return cols,contours,float((cover&m).sum()/max(1,m.sum()))

class PreparedOverlapTargets:
    """Cache ring bounds once per selected object, preserving source order.

    This is only an acceleration of the old bounding-box filter: holes,
    winding rules and the exact cap validation are unchanged.
    """
    def __init__(self, neighbors):
        self.rings=[]; self.groups=[]; self.nonzero=[]
        for gi,(rings,nz) in enumerate(neighbors):
            self.nonzero.append(nz)
            for q in rings:
                self.rings.append(q); self.groups.append(gi)
        self.groups=np.asarray(self.groups,dtype=int)
        self.low=np.array([q.min(0) for q in self.rings]).reshape(-1,2)
        self.high=np.array([q.max(0) for q in self.rings]).reshape(-1,2)
    def __bool__(self): return bool(self.rings)
    def local(self, low, high, exclude=None):
        ok=np.all(self.high>=low,axis=1)&np.all(self.low<=high,axis=1)
        if exclude is not None: ok&=self.groups!=exclude
        groups={}
        for i in np.flatnonzero(ok):
            groups.setdefault(int(self.groups[i]),[]).append(self.rings[i])
        return [(rr,self.nonzero[gi]) for gi,rr in groups.items()]


def smart_overlap(l, r, neighbors, distance=.4, tolerance=.12, exclude=None):
    """Extend end caps only into same-color geometry. Neighbors are (rings, nonzero).
    Try a modest shear to fit oblique junctions; never change interior rails.
    """
    l,r=l.copy(),r.copy(); changed=0; limit=distance
    if distance<=0 or not neighbors: return l,r,changed
    if not isinstance(neighbors,PreparedOverlapTargets): neighbors=PreparedOverlapTargets(neighbors)
    for end,other in [(0,1),(-1,-2)]:
        a,b=l[end],r[end]; center=(a+b)/2
        distance=min(limit,.25*np.linalg.norm(b-a))
        if distance<.035: continue
        direction=center-(l[other]+r[other])/2
        norm=np.linalg.norm(direction)
        if norm<1e-8: continue
        direction/=norm
        # Crop neighbor geometry to local bounds, preserving holes/winding.
        low=np.minimum(a,b)-distance-tolerance; high=np.maximum(a,b)+distance+tolerance
        local=neighbors.local(low,high,exclude)
        if not local: continue
        def inside(points):
            result=np.zeros(len(points),bool)
            for rr,nz in local:
                winding=np.zeros(len(points),int)
                for q in rr:
                    x,y=q.T; X,Y=np.roll(q,-1,axis=0).T
                    px,py=points.T
                    sel=(y[None,:]>py[:,None])!=(Y[None,:]>py[:,None])
                    # Only compute intersections for edges actually crossing a scanline.
                    ii,jj=np.nonzero(sel)
                    hit=x[jj]+(py[ii]-y[jj])*(X[jj]-x[jj])/(Y[jj]-y[jj])>px[ii]
                    weights=np.sign(Y[jj[hit]]-y[jj[hit]]).astype(int) if nz else np.ones(int(hit.sum()),int)
                    np.add.at(winding,ii[hit],weights)
                result|=(winding!=0) if nz else (winding%2!=0)
            return result
        # Require actual support across the entire cap, not merely a nearby object.
        u=np.linspace(.05,.95,11)[:,None]; base=a+(b-a)*u
        best=None
        for shear in (0.,-.25,.25,-.5,.5):
            for d in np.linspace(distance,distance*.25,4):
                da=d*(1-shear); db=d*(1+shear)
                if max(da,db)>distance+1e-8: continue
                score=min(da,db)
                # The original algorithm only accepts strictly better scores.
                # Once a cap is supported, weaker candidates cannot win.
                if best is not None and score<=best[0]: continue
                delta=(da+(db-da)*u)*direction
                # Allow a small existing gap at the seam, but require support beyond it.
                probes=np.concatenate([base+delta*f for f in (.6,.8,1.)])
                if inside(probes).all():
                    score=min(da,db)
                    if best is None or score>best[0]: best=(score,a+da*direction,b+db*direction)
        if best:
            _,aa,bb=best
            if end==0: ll=np.vstack([aa,l]); rr=np.vstack([bb,r])
            else: ll=np.vstack([l,aa]); rr=np.vstack([r,bb])
            if valid_column(ll,rr): l,r=ll,rr; changed+=1
    return l,r,changed

# v0.6.1: NumPy-only multipass, fixed fine reference grid.
def trace_mask(rem, o, step):
    edges=defaultdict(list)
    for y,x in np.argwhere(rem):
        for dy,dx,start,end in [(-1,0,(x,y),(x+1,y)),(0,1,(x+1,y),(x+1,y+1)),(1,0,(x+1,y+1),(x,y+1)),(0,-1,(x,y+1),(x,y))]:
            if not (0<=y+dy<rem.shape[0] and 0<=x+dx<rem.shape[1]) or not rem[y+dy,x+dx]: edges[start].append(end)
    contours=[]
    while edges:
        start=next(iter(edges)); cur=start; pts=[start]
        while cur in edges:
            nxt=edges[cur].pop()
            if not edges[cur]: del edges[cur]
            cur=nxt
            if cur==start: break
            pts.append(cur)
        if cur==start and len(pts)>=4:
            q=np.array(pts); keep=np.any((q-np.roll(q,1,axis=0))!=(np.roll(q,-1,axis=0)-q),axis=1)
            if keep.sum()>=3: contours.append((q[keep]-.5)*step+o)
    return contours

def convert_multipass(rings, minimum=.7, maximum=7, step=.12, spacing=.6, nonzero=False, passes=3, stats=None, cleanup=False, compensation=0., metrics=None):
    passes=max(1,min(5,passes)); extent=np.ptp(np.concatenate(rings),axis=0)
    fine=max(.035,step/(1.6**(passes-1)))
    while np.prod(np.ceil(extent/fine)+9)>3_000_000: fine*=1.25
    original,o=raster(rings,fine,nonzero); remaining=original.copy(); cols=[]
    if metrics is not None: metrics.update(input_area_mm2=float(original.sum()*fine*fine), covered_area_mm2=0.)
    if not original.any(): return [],[],0
    def footprint(poly): return polygon_footprint(poly,o,fine,remaining.shape)
    rr=rings
    for k in range(passes+1):
        paired_pass=k==passes
        st=max(fine,step/(1.6**k)); sp=max(.18,spacing/(1.5**k))
        try: candidates,_,_=convert_branching(rr,minimum,maximum,st,sp,nonzero if k==0 else False,shorter=k>0,trace=False,stats=stats,reconstruct=paired_pass)
        except ValueError: candidates=[]
        gain=0
        for l,r in candidates:
            mask,sl=footprint(np.concatenate([l,r[::-1]])); area=mask.sum()
            if area*fine*fine<.025: continue
            if (mask&~original[sl]).sum()>area*.035: continue
            if (mask&~remaining[sl]).sum()>area*.08: continue
            gain+=int((mask&remaining[sl]).sum()); remaining[sl]&=~mask; cols.append((l,r))
        if not remaining.any(): break
        if paired_pass and stats is not None: stats["paired recovery pixels"] = int(gain)
        rr=trace_mask(remaining,o,fine) if cols else rings
        if not rr: break
    from .completion import complete_caps, snap_rails
    if cols and remaining.any():
        cols=complete_caps(cols,original,remaining,o,fine,rings,minimum,maximum,stats)
        cols=snap_rails(cols,original,remaining,o,fine,rings,minimum,maximum,stats)
        from .satin_patches import recover
        recover(cols,original,remaining,o,fine,minimum,maximum,stats)
        from .compact import compact_columns
        compact_columns(cols,original,remaining,o,fine,minimum,maximum,stats)
    ratio=1-remaining.sum()/original.sum()
    if metrics is not None: metrics["covered_area_mm2"]=float((original.sum()-remaining.sum())*fine*fine)
    if cleanup and cols and remaining.any():
        # Require a full 8-connected island, adjacent to satin on the same
        # input component. Limit both the diameter and uncovered depth.
        support=original & ~remaining
        for _ in range(int(.10/fine+1e-8)):
            pad=np.pad(support,1)
            support=original & (support | pad[:-2,1:-1] | pad[2:,1:-1] |
                                pad[1:-1,:-2] | pad[1:-1,2:])
        cleaned,n,pixels=remove_supported_islands(remaining,support,fine)
        if n and metrics is not None:
            metrics['overlap_rings']=trace_mask(remaining,o,fine)
        remaining=cleaned
        if stats is not None:
            stats['removed dots']=stats.get('removed dots',0)+n
            stats['removed area mm2']=round(stats.get('removed area mm2',0)+pixels*fine*fine,6)
    return cols,trace_mask(remaining,o,fine) if cols else [],ratio

def join_and_route(cols, mode='balanced'):
    """Merge only virtually coincident, aligned caps; preserve footprint."""
    cols=[(l.copy(),r.copy()) for l,r in cols]; merged=0
    gap={'quality':.025,'balanced':.045,'coverage':.065}[mode]
    def reverse(c): return c[1][::-1],c[0][::-1]
    while len(cols)>1:
        # Vectorized endpoint screening; identical candidate criteria and tie order.
        starts=np.array([[ [l[0],r[0]], [r[-1],l[-1]] ] for l,r in cols])
        ends=np.array([[ [l[-1],r[-1]], [r[0],l[0]] ] for l,r in cols])
        ii,jj=np.triu_indices(len(cols),1)
        ds=np.linalg.norm(ends[ii,:,None,:,:]-starts[jj,None,:,:,:],axis=-1).max(axis=-1)
        pairs,fl1,fl2=np.where(ds<=gap)
        order=np.argsort(ds[pairs,fl1,fl2],kind='stable')
        best=None
        for k in order:
            i,j=int(ii[pairs[k]]),int(jj[pairs[k]])
            a,b=reverse(cols[i]) if fl1[k] else cols[i]
            c,d=reverse(cols[j]) if fl2[k] else cols[j]
            v=a[-1]+b[-1]-a[-2]-b[-2]; w=c[1]+d[1]-c[0]-d[0]
            if np.dot(v,w)<.95*np.linalg.norm(v)*np.linalg.norm(w): continue
            ll=np.vstack([a[:-1],(a[-1]+c[0])/2,c[1:]]); rr=np.vstack([b[:-1],(b[-1]+d[0])/2,d[1:]])
            if valid_column(ll,rr): best=(i,j,ll,rr); break
        if best is None: break
        i,j,l,r=best; cols[i]=(l,r); cols.pop(j); merged+=1
    # Greedy endpoint routing; no connecting stitch is generated outside a column.
    if not cols: return [],merged
    ordered=[cols.pop(0)]
    while cols:
        end=(ordered[-1][0][-1]+ordered[-1][1][-1])/2
        _,j,flip=min((float(np.linalg.norm(end-(l[k]+r[k])/2)),j,k==-1) for j,(l,r) in enumerate(cols) for k in (0,-1))
        c=cols.pop(j); ordered.append(reverse(c) if flip else c)
    return ordered,merged


def residual_components(rings):
    """Group raster-derived contours into outer rings and their holes.
    Ambiguous nesting stays grouped rather than risking filling holes."""
    def contains(poly, pt):
        x,y=pt; a=poly; b=np.roll(poly,-1,axis=0); sel=(a[:,1]>y)!=(b[:,1]>y); a=a[sel]; b=b[sel]
        return bool(np.count_nonzero(a[:,0]+(y-a[:,1])*(b[:,0]-a[:,0])/(b[:,1]-a[:,1])>x)%2)
    if not rings: return []
    areas=[abs(np.sum(q[:,0]*np.roll(q[:,1],-1)-q[:,1]*np.roll(q[:,0],-1))) for q in rings]
    bounds=[(q.min(0),q.max(0)) for q in rings]; parents=[]
    lower=np.array([b[0] for b in bounds]); upper=np.array([b[1] for b in bounds]); aa=np.array(areas)
    for i,q in enumerate(rings):
        pt=q[0]; candidates=[j for j in np.flatnonzero((aa>aa[i]+1e-10)&np.all(lower<=lower[i],axis=1)&np.all(upper>=upper[i],axis=1)) if contains(rings[j],pt)]
        parents.append(min(candidates,key=lambda j:areas[j]) if candidates else None)
    groups={}
    for i,q in enumerate(rings):
        root=i
        while parents[root] is not None: root=parents[root]
        groups.setdefault(root,[]).append(q)
    return list(groups.values())


def local_fill_route(cols, fills):
    """Keep satin order; assign each residual component before its first nearby
    satin. Distances are geometric proxies, not actual Ink/Stitch jump lengths."""
    if not cols: return {},fills
    before=defaultdict(list)
    mids=[(l+r)/2 for l,r in cols]; points=np.concatenate(mids); starts=np.r_[0,np.cumsum([len(m) for m in mids])[:-1]]
    for group in fills:
        pts=np.concatenate(group); lo,hi=pts.min(0),pts.max(0)
        delta=np.maximum(np.maximum(lo-points,points-hi),0)
        distances=np.sqrt(np.minimum.reduceat(np.sum(delta*delta,axis=1),starts))
        best=distances.min(); idx=int(np.flatnonzero(distances<=best+.15)[0])
        before[idx].append(group)
    return before,[]


def route_distance(cols):
    return sum(float(np.linalg.norm((a[-1]+b[-1]-c[0]-d[0])/2)) for (a,b),(c,d) in zip(cols,cols[1:]))


def remove_supported_islands(remaining,supported,step,max_area=.025):
    """8-connected islands; never delete an island with any unsupported pixel."""
    out=remaining.copy(); seen=np.zeros_like(out); count=pixels=0
    limit=int(max_area/(step*step)+1e-9)
    if limit<1: return out,count,pixels
    h,w=out.shape
    for y,x in np.argwhere(out):
        if seen[y,x]: continue
        seen[y,x]=True; todo=[(y,x)]; island=[]; safe=True; size=0
        while todo:
            a,b=todo.pop(); size+=1
            if size<=limit: island.append((a,b))
            if not supported[a,b]: safe=False
            for dy in (-1,0,1):
                for dx in (-1,0,1):
                    yy,xx=a+dy,b+dx
                    if 0<=yy<h and 0<=xx<w and out[yy,xx] and not seen[yy,xx]:
                        seen[yy,xx]=True; todo.append((yy,xx))
        if safe and size<=limit and np.linalg.norm(np.ptp(island,axis=0)+1)*step<=.32:
            for a,b in island: out[a,b]=False
            count+=1; pixels+=size
    return out,count,pixels

class JunctionGuard:
    """Shared geometric occupancy of satin footprints, excluding underlay and pull.
    Only optional cap extensions are changed; original rails remain intact.
    """
    def __init__(self, cols, step=.04, margin=2.):
        pts=np.concatenate([q for c in cols for q in c]); self.o=pts.min(0)-margin
        extent=pts.max(0)-self.o+margin
        self.step=max(step, float(np.sqrt(np.prod(extent)/2_000_000)))
        w,h=np.ceil(extent/self.step).astype(int)+2
        self.count=np.zeros((h,w),np.uint16)
        for l,r in cols:
            mask,sl=self.footprint(np.concatenate([l,r[::-1]])); self.count[sl]+=mask
        self.base_double=int(np.count_nonzero(self.count>=2)); self.base_triple=int(np.count_nonzero(self.count>=3))
        self.trimmed=0; self.rejected=0
    def footprint(self, poly): return polygon_footprint(poly,self.o,self.step,self.count.shape)
    def limit(self, l,r, old_l,old_r):
        # smart_overlap inserts one new rung at each extended end. Start from
        # untouched rails so rejecting a cap never subtracts the base footprint.
        ll,rr=old_l.copy(),old_r.copy(); added=0
        own,osl=self.footprint(np.concatenate([old_l,old_r[::-1]]))
        for end in (0,-1):
            a,b=old_l[end],old_r[end]; aa,bb=l[end],r[end]
            if np.linalg.norm(aa-a)+np.linalg.norm(bb-b)<1e-8: continue
            chosen=None
            for f in (1.,.75,.5,.25):
                x=a+f*(aa-a); y=b+f*(bb-b)
                if max(np.linalg.norm(x-a),np.linalg.norm(y-b))<.035: continue
                mask,sl=self.footprint(np.array([a,b,y,x]))
                # No new third layer. Ignore the shared seam by omitting the
                # original column's own footprint from the extension mask.
                yy0=max(sl[0].start,osl[0].start); yy1=min(sl[0].stop,osl[0].stop)
                xx0=max(sl[1].start,osl[1].start); xx1=min(sl[1].stop,osl[1].stop)
                if yy1>yy0 and xx1>xx0:
                    mask[yy0-sl[0].start:yy1-sl[0].start,xx0-sl[1].start:xx1-sl[1].start]&=~own[yy0-osl[0].start:yy1-osl[0].start,xx0-osl[1].start:xx1-osl[1].start]
                if not mask.any() or np.any(mask & (self.count[sl]>=2)): continue
                L=np.vstack([x,ll]) if end==0 else np.vstack([ll,x]); R=np.vstack([y,rr]) if end==0 else np.vstack([rr,y])
                if not valid_column(L,R): continue
                chosen=(L,R,mask,sl,f); break
            if chosen is None: self.rejected+=1; continue
            ll,rr,mask,sl,f=chosen; self.count[sl]+=mask; added+=1
            self.trimmed+=int(f<1.)
        return ll,rr,added
    def report(self):
        a=self.step**2
        return (f'junction guard: {self.trimmed} shortened, {self.rejected} blocked caps; '
                f'base >=2 satin layers {self.base_double*a:.3f} mm2; '
                f'base >=3 {self.base_triple*a:.3f} mm2; final >=3 {np.count_nonzero(self.count>=3)*a:.3f} mm2 (geometric proxy)')


def stitch_profile(l,r,pitch=.4,underlay=True):
    """Estimate rail crowding using paired rail samples, not actual machine stitches.
    No geometry mutation. Return native Ink/Stitch parameters and diagnostics.
    """
    l,r=np.asarray(l),np.asarray(r)
    widths=np.linalg.norm(r-l,axis=1)
    dl=np.linalg.norm(np.diff(l,axis=0),axis=1); dr=np.linalg.norm(np.diff(r,axis=0),axis=1)
    mean=(dl+dr)/2
    ratio=np.divide(np.minimum(dl,dr),mean,out=np.ones_like(mean),where=mean>1e-8)
    crowded=(ratio<.55)&(mean>1e-8)
    fraction=float(mean[crowded].sum()/max(mean.sum(),1e-9))
    params={"zigzag_spacing_mm":f"{pitch:.3f}"}
    width=float(np.percentile(widths,20)); length=float(mean.sum())
    if underlay:
        center=width>=.8 and length>=1.2 and width<2.2
        contour=width>=2.2 and length>=2.5
        zigzag=width>=4.0 and length>=4.0 and fraction<.35
        params.update(center_walk_underlay=str(center).lower(),contour_underlay=str(contour).lower(),zigzag_underlay=str(zigzag).lower())
        if center: params['center_walk_underlay_stitch_length_mm']='1.8'
        if contour: params.update(contour_underlay_inset_mm='0.4',contour_underlay_stitch_length_mm='2.0')
        if zigzag: params.update(zigzag_underlay_inset_mm='0.6',zigzag_underlay_spacing_mm='1.8',zigzag_underlay_max_stitch_length_mm='4.0')
    return params, fraction, int(crowded.sum())


def _cross2(a,b):
    return a[...,0]*b[...,1]-a[...,1]*b[...,0]


def _hits(a,b,rail):
    """Unique transverse intersections of a segment with a polyline."""
    c=rail[:-1]; v=np.diff(rail,axis=0); u=b-a
    den=_cross2(u,v); good=np.abs(den)>1e-10
    t=np.divide(_cross2(c-a,v),den,out=np.zeros_like(den),where=good)
    q=np.divide(_cross2(c-a,u),den,out=np.zeros_like(den),where=good)
    hits=np.sort(t[good&(t>=-1e-8)&(t<=1+1e-8)&(q>=-1e-8)&(q<=1+1e-8)])
    return hits[np.r_[True,np.diff(hits)>1e-6]] if len(hits) else hits


def _rung_ok(a,b,l,r,previous):
    # Ink/Stitch needs a guide to cross each rail exactly once. Use the actual
    # extended segment (not only the portion inside the satin).
    v=b-a; x=a-.10*v; y=b+.10*v
    for rail,expected in ((l,1/12),(r,11/12)):
        h=_hits(x,y,rail)
        if len(h)!=1 or abs(h[0]-expected)>1e-5: return False
    for c,d in previous:
        w=d-c
        if len(_hits(x,y,np.array([c-.10*w,d+.10*w]))): return False
    return True


def rung_indices(l,r):
    n=len(l); w=r-l
    turns=np.abs(np.diff(np.unwrap(np.arctan2(w[:,1],w[:,0]))))
    ids=set(np.linspace(1,n-2,min(7,max(0,n-2)),dtype=int))
    ids.update(i for i in range(1,n-1) if turns[i-1]>.22 or turns[i]>.22)
    return sorted(ids)


def raw_rungs(l,r): return [(l[i],r[i]) for i in rung_indices(l,r)]


def unsafe_travel(a,b,mask,origin,step,min_gap=.8):
    """Estimate exposed straight travel; never claims actual stitch routing."""
    length=float(np.linalg.norm(b-a))
    if length<min_gap: return False
    # Exclude tiny boundary discretization errors; require sustained exposure.
    count=max(2,int(np.ceil(length/(step*.5)))+1)
    pts=np.linspace(a,b,count); ij=np.rint((pts-origin)/step).astype(int)
    x,y=ij.T; inside=(x>=0)&(y>=0)&(x<mask.shape[1])&(y<mask.shape[0]); covered=np.zeros(count,bool)
    covered[inside]=mask[y[inside],x[inside]]
    longest=run=0
    for ok in covered:
        run=0 if ok else run+1; longest=max(longest,run)
    return longest*length/(count-1)>=min_gap


def _arc_lengths(rail):
    return np.r_[0., np.cumsum(np.linalg.norm(np.diff(rail,axis=0),axis=1))]


def _arc_position(point,rail,arc):
    v=np.diff(rail,axis=0); d=np.sum(v*v,axis=1)
    t=np.clip(np.divide(np.sum((point-rail[:-1])*v,axis=1),d,out=np.zeros_like(d),where=d>1e-14),0,1)
    error=np.sum((rail[:-1]+t[:,None]*v-point)**2,axis=1); i=int(np.argmin(error))
    return float(arc[i]+t[i]*(arc[i+1]-arc[i]))


def _arc_at(rail,arc,t):
    return np.column_stack([np.interp(t,arc,rail[:,i]) for i in range(2)])


def simplify_rungs(l,r,guides,mode='adaptive'):
    """Reduce direction constraints, not rail vertices.

    Compare piecewise arclength correspondence to the dense guide reference.
    Endpoints are implicit anchors. Retain at least three actual rungs when
    available, and never emit two: use the equal-node rail method instead if
    a short column cannot support three validated guides. Dense is legacy.
    This is a geometry proxy, not the Ink/Stitch stitch planner.
    """
    if mode=='dense': return guides,False
    l,r=np.asarray(l),np.asarray(r); sl,sr=_arc_lengths(l),_arc_lengths(r)
    if min(sl[-1],sr[-1])<1e-8: return guides,True
    items=[]
    for a,b in guides:
        u,v=_arc_position(a,l,sl),_arc_position(b,r,sr)
        if 1e-7<u<sl[-1]-1e-7 and 1e-7<v<sr[-1]-1e-7:
            items.append((u,v,a,b))
    items.sort(key=lambda t:t[0]); ordered=[]
    for it in items:
        if ordered and (it[0]<=ordered[-1][0]+1e-7 or it[1]<=ordered[-1][1]+1e-7): continue
        if _rung_ok(it[2],it[3],l,r,[(x[2],x[3]) for x in ordered]): ordered.append(it)
    if len(ordered)<3:
        # For very short columns, equal-node rails preserve pairing without
        # ambiguous two-rung geometry; otherwise keep legacy as fallback.
        if len(l)==len(r) and valid_column(l,r): return [],False
        return guides,True
    anchors=[(0.,0.,l[0],r[0])]+ordered+[(sl[-1],sr[-1],l[-1],r[-1])]
    u=np.array([a[0] for a in anchors]); v=np.array([a[1] for a in anchors]); n=len(u)
    # Minimal allows looser interpolation; adaptive protects narrow details.
    width=float(np.median(np.linalg.norm(r-l,axis=1)))
    tol=min(.30,max(.08,width*.22)) if mode=='minimal' else min(.16,max(.035,width*.10))
    angle_tol=np.deg2rad(28 if mode=='minimal' else 15)
    keep={0,n-1}
    # On a straight or smoothly proportional arc the reference can already
    # be represented by the end anchors. Sharp asymmetric corners introduce
    # an arclength mismatch and are retained on either side as needed.
    pending=[(0,n-1)]
    while pending:
        i,j=pending.pop()
        if j-i<=1: continue
        uu=u[i+1:j]; vv=v[i+1:j]
        pred=v[i]+(uu-u[i])*(v[j]-v[i])/(u[j]-u[i])
        a=_arc_at(l,sl,uu); b=_arc_at(r,sr,vv); c=_arc_at(r,sr,pred)
        ab=b-a; ac=c-a
        cos=np.sum(ab*ac,axis=1)/np.maximum(1e-12,np.linalg.norm(ab,axis=1)*np.linalg.norm(ac,axis=1))
        err=np.maximum(np.abs(pred-vv)/tol,np.arccos(np.clip(cos,-1,1))/angle_tol)
        k=int(np.argmax(err))
        if err[k]>1:
            k+=i+1; keep.add(k); pending.extend([(i,k),(k,j)])
    # Minimum 3 guides, spread them in the largest remaining spans.
    while len(keep)-2<3:
        spans=[(u[j]-u[i],i,j) for i,j in zip(sorted(keep),sorted(keep)[1:]) if j-i>1]
        if not spans: break
        _,i,j=max(spans); k=i+1+int(np.argmin(abs(u[i+1:j]-(u[i]+u[j])/2))); keep.add(k)
    result=[(anchors[i][2],anchors[i][3]) for i in sorted(keep) if i not in (0,n-1)]
    # Validate interpolated sections between retained anchors against the
    # original two rails. If any crosses a rail twice, restore the dense
    # validated reference for this column. Sample at original guide positions
    # and additional midpoints; no claim of continuous stitch validation.
    def sharp_positions(rail,arc):
        d=np.diff(rail,axis=0); norm=np.linalg.norm(d,axis=1)
        cs=np.sum(d[:-1]*d[1:],axis=1)/np.maximum(1e-12,norm[:-1]*norm[1:])
        return arc[1:-1][(cs<np.cos(np.deg2rad(40)))&(norm[:-1]>1e-8)&(norm[1:]>1e-8)]
    corners_l=sharp_positions(l,sl); corners_r=sharp_positions(r,sr)
    sel=sorted(keep)
    for i,j in zip(sel,sel[1:]):
        if j-i<=1: continue
        # Test both sides of sharp rail corners, even if the dense guide
        # reference happens not to contain a guide at the corner itself.
        cl=corners_l[(corners_l>u[i])&(corners_l<u[j])]
        cr=corners_r[(corners_r>v[i])&(corners_r<v[j])]
        cr=u[i]+(cr-v[i])*(u[j]-u[i])/(v[j]-v[i])
        c=np.r_[cl,cr]; eps=min(.04,(u[j]-u[i])*.04)
        around=np.r_[c-eps,c+eps]; around=around[(around>u[i]+1e-7)&(around<u[j]-1e-7)]
        samples=np.unique(np.r_[u[i+1:j],(u[i:j]+u[i+1:j+1])/2,around])
        pred=v[i]+(samples-u[i])*(v[j]-v[i])/(u[j]-u[i])
        for a,b in zip(_arc_at(l,sl,samples),_arc_at(r,sr,pred)):
            if not _rung_ok(a,b,l,r,[]): return [(x[2],x[3]) for x in ordered],True
    return result,False
