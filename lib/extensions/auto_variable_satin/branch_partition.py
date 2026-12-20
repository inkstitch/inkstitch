"""Cut open vector branches between two nested contours in millimetres."""
import numpy as np
from .boundary_pairing import (arclen, interp, signed_area, simple, winding,
    boundary_contact, _nearest_positions, _sample_pair, _cells_ok)
from .angle_pairing import score


def arc(p,s,a,b):
    # Circular interval, retaining every original vertex.
    a,b=a%s[-1],a%s[-1]+(b-a)
    t=np.r_[s[:-1],s[:-1]+s[-1]]
    u=np.r_[a,t[(t>a+1e-8)&(t<b-1e-8)],b]
    return interp(p,s,u%s[-1])

def branches(rest,minimum,maximum):
    if not 2<=len(rest)<=8: return [],rest
    outer,*holes=rest
    inner=max(holes,key=lambda h:abs(signed_area(h)))
    others=[h for h in holes if h is not inner]
    # Called only on the simple, disjoint rings verified by peel_multi_hole.
    def loop(p):
        if signed_area(p)<0:p=p[::-1]
        p=np.vstack([p,p[0]])
        return p,arclen(p)
    p,s=loop(outer);q,t=loop(inner)
    if min(s[-1],t[-1])<2 or max(s[-1],t[-1])>220:return [],rest
    u=np.arange(0,s[-1],.09)
    a=interp(p,s,u);v=_nearest_positions(a,q,t)
    b=interp(q,t,v);w=np.linalg.norm(a-b,axis=1)
    back=_nearest_positions(b,p,s)
    ok=(w>=minimum)&(w<=maximum)&(np.minimum(abs(u-back),s[-1]-abs(u-back))<.10)
    # Opposing normals identify a branch. Break at reversals, tips or forks.
    du=np.diff(np.r_[u,u[0]+s[-1]])
    dv=np.diff(np.r_[v,v[0]])%t[-1]
    cuts=np.flatnonzero(~ok|~np.roll(ok,-1)|(dv<.08*du)|(dv>4*du))
    if not len(cuts):return [],rest
    runs=[]
    for i,j in zip(cuts,np.r_[cuts[1:],cuts[0]+len(u)]):
        if j-i<14:continue
        ix=np.arange(i+1,j+1)%len(u)
        x=np.r_[0,np.cumsum(du[ix[:-1]])];y=np.r_[0,np.cumsum(dv[ix[:-1]])]
        if min(x[-1],y[-1])<1.1:continue
        # Grow both ends to the last valid normal section. Junction material
        # stays in one residual polygon if no unambiguous owner exists.
        def fit(i0,i1):
            ix=np.arange(i0,i1+1)%len(u)
            x=np.r_[0,np.cumsum(du[ix[:-1]])];y=np.r_[0,np.cumsum(dv[ix[:-1]])]
            if np.any(np.diff(y)<1e-6) or np.any(np.diff(y)>.55):return None
            a0,b0=u[ix[0]],v[ix[0]]
            l=arc(p,s,a0,a0+x[-1])
            r=arc(q,t,b0,b0+y[-1])
            poly=np.vstack([l,r[::-1]])
            area=signed_area(poly)
            if area<.5 or not simple(poly):return None
            if any(boundary_contact(poly,h) or winding(poly,h[0]) for h in others):return None
            pair=_sample_pair(l,r,(x,y))
            if pair is None or not _cells_ok(*pair,minimum,maximum) or score(*pair)[0]>24:return None
            actual=signed_area(np.vstack([pair[0],pair[1][::-1]]))
            if abs(actual-area)>1e-7:return None
            return a0,b0,x[-1],y[-1],(*pair,[],False,area,actual)
        start,end=i+1,j
        best=fit(start,end)
        if best is None:continue
        for side in (-1,1):
            for step in (10,7,5,3,2,1):
                aa,bb=(start-step,end) if side<0 else (start,end+step)
                if np.any(ok[np.arange(aa,start)%len(u)]) or np.any(ok[np.arange(end+1,bb+1)%len(u)]):continue
                candidate=fit(aa,bb)
                if candidate is not None:
                    best=candidate
                    start,end=aa,bb
                    break
        runs.append(best)
    if not runs:return [],rest
    runs.sort(key=lambda z:z[0])
    gaps=[]; total=0.
    for (a,b,x,y,z),(c,d,*_) in zip(runs,runs[1:]+runs[:1]):
        dx=(c-a)%s[-1] if len(runs)>1 else s[-1]
        dy=(d-b)%t[-1] if len(runs)>1 else t[-1]
        total+=dy
        if dx<=x+1e-6 or dy<=y+1e-6:return [],rest
        g=np.vstack([arc(p,s,a+x,a+dx),arc(q,t,b+y,b+dy)[::-1]])
        if signed_area(g)<=0 or not simple(g):return [],rest
        gaps.append(g)
    if abs(total-t[-1])>1e-6:return [],rest
    for h in others:
        if sum(bool(winding(g,h[0])) for g in gaps)!=1:return [],rest
    cols=[z[-1] for z in runs]
    if abs(sum(z[4] for z in cols)+sum(map(signed_area,gaps))-abs(signed_area(outer))+abs(signed_area(inner)))>1e-7:return [],rest
    # Positive oriented pieces telescope to the source band. Preserve hole signs.
    return cols,gaps+[h if signed_area(h)<0 else h[::-1] for h in others]
