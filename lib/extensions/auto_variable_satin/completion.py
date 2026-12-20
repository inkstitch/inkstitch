"""Conservative endpoint completion on the existing coverage grid."""
import numpy as np

def complete_caps(cols, original, remaining, origin, step, rings, minimum, maximum, stats=None):
    from .satin_core import polygon_footprint, valid_column
    a=np.concatenate(rings); b=np.concatenate([np.roll(q,-1,axis=0) for q in rings]); v=b-a
    def cross(x,y): return x[...,0]*y[...,1]-x[...,1]*y[...,0]
    result=[]; added=0; pixels=0
    for l,r in cols:
        for reverse in (False,True):
            if reverse: l,r=l[::-1].copy(),r[::-1].copy()
            center=(l[-1]+r[-1])/2; prev=(l[-2]+r[-2])/2
            tangent=center-prev; length=np.linalg.norm(tangent)
            if length<1e-8: continue
            tangent/=length; n=r[-1]-l[-1]; width=np.linalg.norm(n); n/=max(width,1e-10)
            if abs(np.dot(tangent,n))>.65: continue
            den=cross(n,v); good=abs(den)>1e-10
            best=None
            old,os=polygon_footprint(np.concatenate([l,r[::-1]]),origin,step,original.shape)
            for dist in np.arange(step,max(step*2,min(.8,width*.8))+step*.1,step):
                p=center+tangent*dist; q=a-p
                t=np.divide(cross(q,v),den,out=np.zeros_like(den),where=good); u=np.divide(cross(q,n),den,out=np.zeros_like(den),where=good)
                hits=t[good&(u>=0)&(u<=1)]; lo=hits[hits<0]; hi=hits[hits>0]
                if not len(lo) or not len(hi): break
                x,y=p+n*lo.max(),p+n*hi.min(); w=np.linalg.norm(y-x)
                if not minimum<=w<=maximum or not .55*width<=w<=1.5*width: break
                poly=np.array([l[-1],r[-1],y,x]); mask,sl=polygon_footprint(poly,origin,step,original.shape); area=mask.sum()
                if not area: continue
                gain=int((mask&remaining[sl]).sum())
                # Existing cap pixels may be shared with its own rail footprint only.
                occupied=mask&~remaining[sl]
                yy,xx=np.nonzero(occupied); yy+=sl[0].start; xx+=sl[1].start
                own=(yy>=os[0].start)&(yy<os[0].stop)&(xx>=os[1].start)&(xx<os[1].stop)
                if (mask&~original[sl]).any() or not own.all() or not old[yy-os[0].start,xx-os[1].start].all(): break
                if gain<2: continue
                ll=np.vstack([l,x]); rr=np.vstack([r,y]);
                if not valid_column(ll,rr): break
                best=(ll,rr,mask,sl,gain)
            if best is not None:
                l,r,mask,sl,gain=best; remaining[sl]&=~mask; added+=1; pixels+=gain
        result.append((l[::-1].copy(),r[::-1].copy()))
    if stats is not None: stats.update({'completed caps':added,'completion pixels':pixels,'completion area mm2':round(pixels*step*step,6)})
    return result

def snap_rails(cols,original,remaining,origin,step,rings,minimum,maximum,stats=None):
    """Expand locally shortened rails toward the source boundary, never inward.
    Validate the full candidate on the same grid before committing it."""
    from .satin_core import polygon_footprint, valid_column
    a=np.concatenate(rings); b=np.concatenate([np.roll(q,-1,axis=0) for q in rings]); v=b-a
    def cross(x,y): return x[...,0]*y[...,1]-x[...,1]*y[...,0]
    result=[]; count=0; pixels=0
    for l,r in cols:
        ll=l.copy(); rr=r.copy()
        for i in range(len(l)):
            p=(l[i]+r[i])/2; d=r[i]-l[i]; w=np.linalg.norm(d)
            if w<minimum: continue
            n=d/w; den=cross(n,v); good=abs(den)>1e-10; q=a-p
            t=np.divide(cross(q,v),den,out=np.zeros_like(den),where=good); u=np.divide(cross(q,n),den,out=np.zeros_like(den),where=good)
            hits=t[good&(u>=0)&(u<=1)]; lo=hits[hits<0]; hi=hits[hits>0]
            if not len(lo) or not len(hi): continue
            x,y=lo.max(),hi.min(); limit=min(.25,w*.35)
            if y-x>maximum: continue
            if 1e-8 < -w/2-x <=limit: ll[i]=p+n*x
            if 1e-8 < y-w/2 <=limit: rr[i]=p+n*y
        if np.array_equal(ll,l) and np.array_equal(rr,r): result.append((l,r)); continue
        old,os=polygon_footprint(np.concatenate([l,r[::-1]]),origin,step,original.shape)
        accepted=False
        for f in (1.,.75,.5,.25):
            x=l+(ll-l)*f; y=r+(rr-r)*f
            if not valid_column(x,y): continue
            new,ns=polygon_footprint(np.concatenate([x,y[::-1]]),origin,step,original.shape)
            # Outward-only modifications; compare old and new in a shared local box.
            y0=min(os[0].start,ns[0].start); y1=max(os[0].stop,ns[0].stop); x0=min(os[1].start,ns[1].start); x1=max(os[1].stop,ns[1].stop)
            sl=np.s_[y0:y1,x0:x1]; oldbox=np.zeros((y1-y0,x1-x0),bool); newbox=oldbox.copy()
            oldbox[os[0].start-y0:os[0].stop-y0,os[1].start-x0:os[1].stop-x0]=old
            newbox[ns[0].start-y0:ns[0].stop-y0,ns[1].start-x0:ns[1].stop-x0]=new
            gain=newbox&~oldbox
            if (oldbox&~newbox&original[sl]).any() or (gain&~remaining[sl]).any() or not gain.any(): continue
            remaining[sl]&=~gain; result.append((x,y)); pixels+=int(gain.sum()); count+=1; accepted=True; break
        if not accepted: result.append((l,r))
    if stats is not None: stats.update({'boundary snapped columns':count,'boundary snap pixels':pixels,'boundary snap area mm2':round(pixels*step*step,6)})
    return result
