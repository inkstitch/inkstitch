"""Vector-only quality selection. All candidates retain original rail vertices.
Angle scores are arclength-weighted geometric proxies, not needle simulation.
"""
import numpy as np
from .boundary_pairing import arclen, interp, _sample_pair, _cells_ok, _guides, _nearest_positions, signed_area


def guide_pair(l,r,g):
    sl,sr=arclen(l),arclen(r)
    u=_nearest_positions([a for a,b in g],l,sl); v=_nearest_positions([b for a,b in g],r,sr)
    order=np.argsort(u); u=np.r_[0.,u[order],sl[-1]];v=np.r_[0.,v[order],sr[-1]]
    if np.any(np.diff(u)<=1e-8) or np.any(np.diff(v)<=1e-8): return None
    return _sample_pair(l,r,(u,v))


def score(l,r):
    # Evaluate at cell midpoints, not vertex count (flattening is nonuniform).
    dl=np.diff(l,axis=0); dr=np.diff(r,axis=0)
    nl=np.linalg.norm(dl,axis=1); nr=np.linalg.norm(dr,axis=1)
    tangent=dl/np.maximum(nl[:,None],1e-15)+dr/np.maximum(nr[:,None],1e-15)
    w=(r[1:]+r[:-1]-l[1:]-l[:-1])/2
    c=abs(np.sum(tangent*w,axis=1))/np.maximum(np.linalg.norm(tangent,axis=1)*np.linalg.norm(w,axis=1),1e-15)
    ang=np.degrees(np.arcsin(np.clip(c,0,1))); weight=(nl+nr)/2
    # Penalize sustained shear, especially large deviations; do not demand
    # right angles at mitered corners where that is geometrically impossible.
    return float(np.average(ang**2,weights=weight)**.5),float(np.average(ang>30,weights=weight)*100)


def quality(z):
    l,r,g,*_=z; p=guide_pair(l,r,g) if g else None
    return score(*(p if p is not None else (l,r)))


def normal_map(l,r):
    """Monotone dynamic programming alignment on a bounded sample grid.
    Match unit tangents, penalize shear and very short/long relative steps.
    Strictly increasing correspondence is enforced, no boundary is moved.
    """
    sl,sr=arclen(l),arclen(r)
    n=max(12,min(90,int(np.ceil(max(sl[-1],sr[-1])/.45))+1)); m=3*n
    u=np.linspace(0,sl[-1],n); v=np.linspace(0,sr[-1],m)
    a=interp(l,sl,u); b=interp(r,sr,v)
    def tangent(p,s,t):
        h=min(.15,s[-1]/100); d=interp(p,s,np.minimum(s[-1],t+h))-interp(p,s,np.maximum(0,t-h))
        return d/np.maximum(np.linalg.norm(d,axis=1)[:,None],1e-12)
    ta=tangent(l,sl,u); tb=tangent(r,sr,v)
    w=b[None,:,:]-a[:,None,:]; width=np.linalg.norm(w,axis=2); unit=w/np.maximum(width[:,:,None],1e-12)
    cost=(np.sum(unit*ta[:,None,:],axis=2)**2+np.sum(unit*tb[None,:,:],axis=2)**2)/2
    cost+=.12*(1-np.sum(ta[:,None,:]*tb[None,:,:],axis=2))
    # Weak regularizer towards the existing valid mapping.
    old=np.interp(u,sl,sr); cost+=.02*((v[None,:]-old[:,None])/np.maximum(width,.3))**2
    dp=np.full(m,np.inf); dp[0]=0.; back=np.full((n,m),-1,int)
    for i in range(1,n):
        nxt=np.full(m,np.inf)
        for k in range(1, min(m,22)):
            cand=dp[:-k]+.006*(k-3)**2
            take=cand<nxt[k:]; nxt[k:][take]=cand[take]; back[i,k:][take]=np.arange(m-k)[take]
        dp=nxt+cost[i]
    if not np.isfinite(dp[-1]): return None
    js=[m-1]
    for i in range(n-1,0,-1): js.append(back[i,js[-1]])
    return u,v[np.array(js[::-1])]


def improve(z,minimum,maximum,try_seams=True):
    l,r,g,closed,target,actual=z
    base=guide_pair(l,r,g)
    if base is None: return z
    best=z; best_score=score(*base)[0]
    if best_score<7: return z
    sl,sr=arclen(l),arclen(r)
    maps=[]
    u=np.linspace(0,sl[-1],max(12,min(90,int(sl[-1]/.35)+1)))
    v=_nearest_positions(interp(l,sl,u),r,sr);v[0]=0;v[-1]=sr[-1];maps.append((u,v))
    v=np.linspace(0,sr[-1],len(u));u=_nearest_positions(interp(r,sr,v),l,sl);u[0]=0;u[-1]=sl[-1];maps.append((u,v))
    dp=normal_map(l,r)
    if dp is not None: maps.append(dp)
    # Blend projections with the proven pairing to avoid nonmonotone folds.
    candidates=[]
    for u,v in maps:
        t=np.linspace(0,sl[-1],len(u))
        if np.any(np.diff(u)<=1e-8): continue
        alt=np.interp(t,u,v); old=np.interp(t,sl,sr)
        for mix in (1.,.65,.35):
            q=(1-mix)*old+mix*alt
            trial=_sample_pair(l,r,(t,q))
            if trial is None or not _cells_ok(*trial,minimum,maximum): continue
            sc=score(*trial)[0]
            if sc<best_score-.25: candidates.append((sc,trial))
    # Also retain the original pairing with more strategic guides if its
    # proxy is better than the arclength interpolation currently exported.
    if score(l,r)[0]<best_score-.25: candidates.append((score(l,r)[0],(l,r)))
    for _,(a,b) in sorted(candidates,key=lambda x:x[0])[:4]:
        if abs(abs(signed_area(np.vstack([a,b[::-1]])))-target)>max(1e-7,target*1e-8): continue
        guides=_guides(a,b,minimum,maximum)
        if guides is None: continue
        pair=guide_pair(a,b,guides)
        if pair is None or not _cells_ok(*pair,minimum,maximum): continue
        sc=score(*pair)[0]
        if sc<best_score-.25:
            best=(a,b,guides,closed,target,actual);best_score=sc
    # A poor start seam can force skew all the way around a closed ring.
    # Retry a few distributed seams on the actual polygon, not the sampled
    # correspondence. Accept only if the final interpolated score improves.
    if try_seams and closed and best_score>20:
        from .boundary_pairing import _cut, _try_pair, collinear_vertices
        a=collinear_vertices(l[:-1]); b=collinear_vertices(r[:-1]); va=np.roll(a,-1,axis=0)-a; vb=np.roll(b,-1,axis=0)-b
        cumulative=np.cumsum(np.linalg.norm(va,axis=1)); vv=np.sum(vb*vb,axis=1)
        for i in np.unique(np.searchsorted(cumulative,cumulative[-1]*np.array([.15,.35,.55,.75,.9]))):
            q=a[i]+.5*va[i]; t=np.clip(np.sum((q-b)*vb,axis=1)/np.maximum(vv,1e-24),0,1)
            d=np.linalg.norm(q-b-t[:,None]*vb,axis=1); j=int(np.argmin(d))
            if not minimum<=d[j]<=maximum: continue
            alt=_try_pair(_cut(a,int(i),.5),_cut(b,j,t[j]),True,target,minimum,maximum)
            if alt is None: continue
            alt=improve(alt,minimum,maximum,False)
            sc=quality(alt)[0]
            if sc<best_score-.25:
                best=alt; best_score=sc
            if best_score<8: break
    return best
