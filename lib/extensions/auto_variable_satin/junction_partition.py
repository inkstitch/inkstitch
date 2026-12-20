"""Conservative vector partition of a connected band with two holes.

A separating line intersects the exterior exactly twice, never a hole. Each
half is a single-hole band. A monotone zipper aligns the two exact polygonal
boundaries. Strategic guides are accepted only after validating their actual
piecewise-arclength cell model. No raster or additional runtime dependency.
Unsuccessful, wide or complex inputs go back to the existing engine.
"""
import numpy as np
from .geometry_first import clean
from .boundary_pairing import (signed_area, simple, boundary_contact, winding,
    arclen, interp, cross, _cut, _sample_pair, _cells_ok)
from .angle_pairing import score
from .satin_core import _rung_ok, _hits


def clip_half(p, axis, cut, side):
    out=[]
    for a,b in zip(p,np.roll(p,-1,axis=0)):
        x=side*(a@axis-cut); y=side*(b@axis-cut)
        if x>=0: out.append(a)
        if (x>=0)!=(y>=0): out.append(a+(b-a)*x/(x-y))
    return clean(np.asarray(out)) if len(out)>=3 else None


def _separators(p,a,b):
    delta=b.mean(0)-a.mean(0)
    if np.linalg.norm(delta)<1e-8: return []
    base=np.arctan2(delta[1],delta[0]); candidates=[]
    # Deterministic bounded orientation and position search. The shortest
    # valid cut is preferred: splitting through a lobe creates an artificial
    # corner and makes the subsequent correspondence unnecessarily difficult.
    angles=np.arange(round((base-.5)*100),round((base+.5)*100)+1)/100
    q=np.roll(p,-1,axis=0)
    for theta in angles:
        axis=np.array([np.cos(theta),np.sin(theta)])
        aa,bb=a@axis,b@axis
        lo,hi=aa.max(),bb.min()
        if hi-lo<.005: continue
        for f in np.arange(1,20)/20:
            cut=lo+f*(hi-lo); proj=p@axis-cut; pn=np.roll(proj,-1)
            if np.min(abs(proj))<1e-10: continue
            ids=np.flatnonzero((proj>=0)!=(pn>=0))
            if len(ids)!=2: continue
            ends=p[ids]+(q[ids]-p[ids])*(proj[ids]/(proj[ids]-pn[ids]))[:,None]
            length=float(np.linalg.norm(ends[1]-ends[0]))
            if length>1e-6: candidates.append((length,axis,cut,ends))
    # Limit expensive attempts; do not retry near-identical cuts.
    chosen=[]
    for candidate in sorted(candidates,key=lambda x:x[0]):
        if all(np.linalg.norm(candidate[3]-x[3])>.12 for x in chosen):
            chosen.append(candidate)
            if len(chosen)>=3: break
    return chosen


def _zipper(l,r,minimum,maximum):
    """Ordered alignment on original vertices plus a physical-length grid.

    Cross-sections must point into the strip at both incident edges of each
    boundary. Monotone grid transitions allow different sampling densities.
    All accepted output is subsequently checked with continuous interpolation.
    """
    sl,sr=arclen(l),arclen(r)
    def grid(p,s):
        u=np.sort(np.r_[s,np.linspace(0,s[-1],int(np.ceil(s[-1]/.12))+1)])
        u=u[np.r_[True,np.diff(u)>1e-8]];u[-1]=s[-1]
        return interp(p,s,u),u
    if max(sl[-1],sr[-1])>160: return None
    a,u=grid(l,sl);b,v=grid(r,sr)
    if len(a)*len(b)>3_000_000: return None
    da=np.diff(a,axis=0); db=np.diff(b,axis=0)
    da/=np.maximum(np.linalg.norm(da,axis=1)[:,None],1e-15)
    db/=np.maximum(np.linalg.norm(db,axis=1)[:,None],1e-15)
    ap=np.vstack([da[0],da]);an=np.vstack([da,da[-1]])
    bp=np.vstack([db[0],db]);bn=np.vstack([db,db[-1]])
    # Work in rows to limit memory use on the Inkscape Python runtime.
    n,m=len(a),len(b); dp=np.full((n,m),np.inf);back=np.zeros((n,m),np.uint8)
    sign=np.sign(signed_area(np.vstack([l,r[::-1]])))
    for i in range(n):
        w=b-a[i];width=np.linalg.norm(w,axis=1);unit=w/np.maximum(width[:,None],1e-15)
        c1=sign*cross(ap[i],unit);c2=sign*cross(an[i],unit)
        c3=sign*cross(bp,unit);c4=sign*cross(bn,unit)
        valid=(width>=minimum-1e-8)&(width<=maximum+1e-8)&(np.minimum(np.minimum(c1,c2),np.minimum(c3,c4))>1e-6)
        cost=(4-c1-c2-c3-c4)*.5+.025*width**2
        if i==0:
            if not valid[0]: return None
            dp[0,0]=0.
        for j in np.flatnonzero(valid):
            if i==0 and j==0:continue
            best=np.inf;k=0
            if i:
                x=dp[i-1,j]+(u[i]-u[i-1])*(cost[j]+.03)
                if x<best:best=x;k=1
            if j:
                x=dp[i,j-1]+(v[j]-v[j-1])*(cost[j]+.03)
                if x<best:best=x;k=2
            if i and j:
                x=dp[i-1,j-1]+(u[i]-u[i-1]+v[j]-v[j-1])*cost[j]
                if x<best:best=x;k=3
            dp[i,j]=best;back[i,j]=k
        if not np.any(np.isfinite(dp[i])):return None
    if not np.isfinite(dp[-1,-1]):return None
    i,j=n-1,m-1;points=[(u[i],v[j])]
    while i or j:
        k=back[i,j]
        if not k:return None
        i-=bool(k&1);j-=bool(k&2);points.append((u[i],v[j]))
    uv=np.array(points[::-1]);return uv


def _regularize(l,r,uv,minimum,maximum):
    sl,sr=arclen(l),arclen(r); t=(uv[:,0]/sl[-1]+uv[:,1]/sr[-1])/2
    for mix in (.001,.003,.01,.03,.06):
        a=(1-mix)*uv[:,0]+mix*t*sl[-1];b=(1-mix)*uv[:,1]+mix*t*sr[-1]
        p=_sample_pair(l,r,(a,b))
        if p is not None and _cells_ok(*p,minimum,maximum):return p
    return None


def _plan_guides(l,r,minimum,maximum):
    """Farthest valid span first, with bounded backtracking.

    Unlike a nearest-point error test, every span is checked on its exact
    interpolated rails, with a local angle-quality limit. This avoids copying
    every tiny staircase step of the internal alignment into exported rungs.
    """
    sl,sr=arclen(l),arclen(r);mid=(sl+sr)/2
    idx=np.unique(np.r_[0,np.searchsorted(mid,np.arange(.08,mid[-1],.08)),len(l)-1])
    ids=np.array([0]+[int(i) for i in idx[1:-1] if _rung_ok(l[i],r[i],l,r,[])]+[len(l)-1])
    if len(ids)<5:return None
    def span(i,j):
        s=sl[i:j+1]-sl[i];t=sr[i:j+1]-sr[i]
        if min(s[-1],t[-1])<=1e-8:return False
        u=np.sort(np.r_[s/s[-1],t/t[-1]]);u=u[np.r_[True,np.diff(u)>1e-10]];u[-1]=1.
        a=interp(l[i:j+1],s,u*s[-1]);b=interp(r[i:j+1],t,u*t[-1]);
        return _cells_ok(a,b,minimum,maximum) and score(a,b)[0]<=24.
    n=len(ids);failed=set();visits=0
    def dfs(k,path):
        nonlocal visits
        if len(path)>64 or visits>=6000:return None
        if k==n-1:return path if len(path)>=5 else None
        if k in failed:return None
        i=ids[k];end=min(n-1,np.searchsorted(mid[ids],mid[i]+5.,side='right')-1)
        if end<=k:end=k+1
        for h in range(end,k,-1):
            j=ids[h];visits+=1
            if visits>6000:return None
            if h<n-1 and not _rung_ok(l[j],r[j],l,r,[(l[ids[x]],r[ids[x]]) for x in path[1:]]):continue
            if not span(i,j):continue
            ans=dfs(h,path+[h])
            if ans is not None:return ans
        # A failed state is only a conservative pruning; a missed solution
        # falls back to the established engine, never to incomplete output.
        failed.add(k);return None
    path=dfs(0,[0])
    if path is None:return None
    sel=ids[path];g=[(l[k],r[k]) for k in sel[1:-1]]
    if len(g)<3:return None
    pair=_sample_pair(l,r,(sl[sel],sr[sel]))
    if pair is None or not _cells_ok(*pair,minimum,maximum):return None
    # The same 10%-extended guides are used by the SVG exporter.
    if any(not _rung_ok(a,b,l,r,g[:i]) for i,(a,b) in enumerate(g)):return None
    return pair[0],pair[1],g


def _pair_ring(outer,inner,minimum,maximum):
    a,b=outer,inner
    if signed_area(a)<0:a=a[::-1]
    if signed_area(b)<0:b=b[::-1]
    target=abs(signed_area(a))-abs(signed_area(b))
    if target<=0:return None
    va=np.roll(a,-1,axis=0)-a;vb=np.roll(b,-1,axis=0)-b
    ids=np.unique(np.r_[np.linspace(0,len(a)-1,6,dtype=int),np.argsort(np.linalg.norm(va,axis=1))[-3:]])
    for i in ids[:5]:
        q=a[i]+.5*va[i]; t=np.clip(np.sum((q-b)*vb,axis=1)/np.maximum(np.sum(vb*vb,axis=1),1e-24),0,1)
        d=np.linalg.norm(q-b-t[:,None]*vb,axis=1);j=int(np.argmin(d))
        if not minimum<=d[j]<=maximum:continue
        l,r=_cut(a,int(i),.5),_cut(b,j,float(t[j]))
        uv=_zipper(l,r,minimum,maximum)
        if uv is None:continue
        pair=_regularize(l,r,uv,minimum,maximum)
        if pair is None:continue
        planned=_plan_guides(*pair,minimum,maximum)
        if planned is None:continue
        l,r,g=planned; actual=abs(signed_area(np.vstack([l,r[::-1]])))
        if abs(actual-target)>max(1e-7,target*1e-8):continue
        if any(not _rung_ok(x,y,l,r,g[:k]) for k,(x,y) in enumerate(g)):continue
        return l,r,g,True,target,actual
    return None


def split_two_holes(rings,minimum,maximum,nonzero):
    """Return two validated vector columns or None (atomic fallback)."""
    if len(rings)!=3:return None
    p,a,b=map(clean,rings)
    if sum(map(len,(p,a,b)))>3600 or min(map(len,(p,a,b)))<3:return None
    if not all(simple(q) for q in (p,a,b)):return None
    if not all(winding(p,q[0]) for q in (a,b)):return None
    if winding(a,b[0]) or winding(b,a[0]):return None
    if any(boundary_contact(x,y) for x,y in ((p,a),(p,b),(a,b))):return None
    if nonzero and any(signed_area(p)*signed_area(q)>=0 for q in (a,b)):return None
    target=abs(signed_area(p))-abs(signed_area(a))-abs(signed_area(b))
    for _,axis,cut,_ in _separators(p,a,b):
        l=clip_half(p,axis,cut,-1);r=clip_half(p,axis,cut,1)
        if l is None or r is None or not simple(l) or not simple(r):continue
        if abs(abs(signed_area(l))+abs(signed_area(r))-abs(signed_area(p)))>1e-7:continue
        zl=_pair_ring(l,a,minimum,maximum)
        if zl is None:continue
        zr=_pair_ring(r,b,minimum,maximum)
        if zr is not None and abs(zl[5]+zr[5]-target)<=max(1e-7,target*1e-8):return [zl,zr]
    return None
