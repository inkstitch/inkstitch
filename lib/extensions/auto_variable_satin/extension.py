import time
import inkex
from ..base import InkstitchExtension
import numpy as np
from .satin_core import convert, smart_overlap, convert_multipass, valid_column, join_and_route, residual_components, local_fill_route, route_distance, JunctionGuard, stitch_profile, simplify_rungs, unsafe_travel, raster, PreparedOverlapTargets, raw_rungs, polygon_footprint
from .geometry_first import direct_column
from .hybrid_geometry import hybrid_partition, route_hybrid
NS='{http://inkstitch.org/namespace}'
def supported_shape(n):
    return isinstance(n,inkex.PathElement) or (isinstance(n.tag,str) and n.tag.rsplit('}',1)[-1] in ('rect','circle','ellipse') and hasattr(n,'path'))
def flatten(csp, tol):
    def bez(a,b,c,d,depth=0):
        # Control polygon excess + distance from chord.
        chord=d-a; ln=np.linalg.norm(chord)
        err=max(np.linalg.norm(b-a),np.linalg.norm(c-a)) if ln<1e-10 else max(abs(chord[0]*(b-a)[1]-chord[1]*(b-a)[0]),abs(chord[0]*(c-a)[1]-chord[1]*(c-a)[0]))/ln
        if depth>=14 or (err<tol and np.linalg.norm(b-a)+np.linalg.norm(c-b)+np.linalg.norm(d-c)-ln<tol): return [d]
        e=(a+b)/2; f=(b+c)/2; g=(c+d)/2; h=(e+f)/2; i=(f+g)/2; j=(h+i)/2
        return bez(a,e,h,j,depth+1)+bez(j,i,g,d,depth+1)
    rings=[]
    for sub in csp:
        if len(sub)<2: continue
        pts=[np.array(sub[0][1])]
        for a,b in zip(sub,sub[1:]): pts+=bez(*map(np.array,(a[1],a[2],b[0],b[1])))
        if np.linalg.norm(pts[0]-pts[-1])<tol: pts.pop()
        if len(pts)>=3: rings.append(np.array(pts))
    return rings
class AutoFillToVariableSatin(InkstitchExtension):
    DEVELOPMENT_ONLY = True

    def add_arguments(self,p):
        for key,val in [('minimum',.7),('maximum',7.),('resolution',.12),('spacing',.3),('overlap',.4),('compensation',.15)]: p.add_argument('--'+key,type=float,default=val)
        p.add_argument('--mode', default='balanced', choices=['quality','balanced','coverage'])
        p.add_argument('--cleanup',type=inkex.Boolean,default=False)
        p.add_argument('--pitch',type=float,default=.4)
        p.add_argument('--underlay',type=inkex.Boolean,default=True)
        p.add_argument('--rungmode',default='minimal',choices=['adaptive','minimal','dense'])
        p.add_argument('--traveltrim',type=inkex.Boolean,default=False)
        p.add_argument('--debug',type=inkex.Boolean,default=False)
        p.add_argument('--passes',type=int,default=3)
        p.add_argument('--keep',type=inkex.Boolean,default=False)
        p.add_argument('--panel',default='basic')
    def effect(self):
        warnings=[]
        s=self.options; count=0; skipped=[]; started=time.perf_counter()
        from collections import defaultdict
        timings=defaultdict(float)
        tick=time.perf_counter()
        if not (0<s.minimum<s.maximum and s.resolution>0 and s.spacing>0): raise inkex.AbortExtension('Invalid settings')
        scale=self.svg.viewport_to_unit('1mm')
        nodes=[]
        for el in self.svg.selection.values():
            for n in el.iter():
                if supported_shape(n) and n not in nodes: nodes.append(n)
        # Snapshot all filled paths before modifying any selection.
        geometry=[]
        for n in self.svg.iter():
            if not supported_shape(n): continue
            try:
                st=n.specified_style(); fill=st.get('fill','black')
                if fill=='none' or str(fill).startswith('url(') or n.get('clip-path') or n.get('mask'): continue
                if any(a.tag.rsplit('}',1)[-1] in ('defs','clipPath','mask','symbol') or a.specified_style().get('display')=='none' for a in n.iterancestors() if isinstance(a,inkex.BaseElement)): continue
                rr=flatten(n.path.transform(n.composed_transform()).to_superpath(),min(s.resolution/3,.015)*scale)
                if rr: geometry.append((n,str(inkex.Color(fill)),[q/scale for q in rr],st.get('fill-rule','nonzero')!='evenodd'))
            except Exception: continue
        timings["SVG snapshot"]+=time.perf_counter()-tick
        for el in nodes:
            try:
                style=el.specified_style(); color=style.get('fill','black')
                if color=='none' or str(color).startswith('url(') or el.get(NS+'satin_column')=='true': continue
                if style.get('stroke','none')!='none': raise ValueError('Object also has a stroke')
                if el.get('clip-path') or el.get('mask'): raise ValueError('Clip or mask')
                if style.get('fill-rule','nonzero')!='evenodd':
                    # Reject overlapping/nested same-direction rings below.
                    pass
                tr=el.composed_transform(); path=el.path.transform(tr); rings=flatten(path.to_superpath(),min(s.resolution/3,.015)*scale); rings=[r/scale for r in rings]
                if not rings: continue
                # Geometry-first fast path: only complete, validated simple objects.
                # Refine curve flattening independently of the raster resolution.
                # No guard, reconstruction, overlap or residual fill is needed.
                if len(rings)<=2:
                    tick=time.perf_counter()
                    fine=[q/scale for q in flatten(path.to_superpath(),.001*scale)]
                    direct=direct_column(fine,s.minimum,s.maximum,style.get('fill-rule','nonzero')!='evenodd')
                    timings['vector classification']+=time.perf_counter()-tick
                    if direct is not None:
                        l,r,guides,closed,target,actual=direct
                        parent=el.getparent(); inv=-parent.composed_transform()
                        def vline(points):
                            p=[inv.apply_to_point(tuple(q*scale)) for q in points]
                            return 'M '+' L '.join(f'{v[0]:.10f},{v[1]:.10f}' for v in p)
                        d=[vline(l),vline(r)]
                        for a,b in guides:
                            v=b-a; d.append(vline([a-.10*v,b+.10*v]))
                        n=inkex.PathElement(); n.set('id',self.svg.get_unique_id('auto-satin-vector'))
                        n.set('d',' '.join(d)); n.style={'fill':'none','stroke':str(color),'stroke-width':str(scale*.15)}
                        n.set(NS+'satin_column','true')
                        n.set(NS+'pull_compensation_mm',str(min(s.compensation,.20*float(np.percentile(np.linalg.norm(r-l,axis=1),10)))))
                        params,_,_=stitch_profile(l,r,s.pitch,s.underlay)
                        for key,value in params.items(): n.set(NS+key,value)
                        parent.insert(parent.index(el)+1,n)
                        if not s.keep: parent.remove(el)
                        skipped.append(f'{el.get("id","?")}: vector fast path; {"ring" if closed else "strip"}; 1 column; {len(guides)} guides; coverage {actual/target:.4%} (vector polygon area); 0 residual fill; area error {abs(actual-target):.8f} mm2')
                        if s.debug:
                            from .angle_pairing import quality
                            rms,bad=quality(direct)
                            skipped.append(f'vector angle proxy: RMS {rms:.2f} deg; rail length >30 deg {bad:.2f}% (not actual stitches)')
                        count+=1
                        continue
                # Classify independent compound-path components before rasterization.
                direct_parts=[]; partial_remainders=[]; original_rings=rings; source_ids=list(range(len(rings)))
                local=el.path.to_superpath()
                if len(rings)>1 and len(local)==len(rings):
                    tick=time.perf_counter()
                    fine=[q/scale for q in flatten(path.to_superpath(),.001*scale)]
                    if len(fine)==len(rings):
                        direct_parts,source_ids=hybrid_partition(fine,s.minimum,s.maximum,style.get('fill-rule','nonzero')!='evenodd',max(.04,s.resolution),partial_remainders)
                        if direct_parts: rings=[rings[i] for i in source_ids]
                    timings['hybrid classification']+=time.perf_counter()-tick
                # Split only provably separate subpaths (disjoint bounding boxes).
                # Preserve compound paths with holes as a whole.
                local=el.path.to_superpath()
                separate=bool(rings) and len(local)==len(original_rings) and all(not (np.all(r.min(0)<=q.max(0)) and np.all(q.min(0)<=r.max(0))) for i,r in enumerate(rings) for q in rings[:i])
                parts=[([r],i) for i,r in enumerate(rings)] if separate else ([(rings,None)] if rings else [])
                parts.extend((rr,None) for _,rr in partial_remainders if rr)
                successes=[]; failures=[]; residual=[]; overlap_rings=[]; ratios=[]; stats={}; coverage_metrics=[]
                tick=time.perf_counter()
                for rr,idx in parts:
                    nonzero=style.get('fill-rule','nonzero')!='evenodd'
                    complex_fill=False
                    if len(rr)>1 and nonzero:
                        areas=[np.sum(r[:,0]*np.roll(r[:,1],-1)-r[:,1]*np.roll(r[:,0],-1)) for r in rr]
                        complex_fill=len(rr)>2 or areas[0]*areas[1]>=0
                    try: cols,reason=([], 'Complex nonzero fill') if complex_fill else convert(rr,s.minimum,s.maximum,s.resolution,s.spacing)
                    except Exception as exc: cols,reason=[],str(exc)
                    if cols and not all(valid_column(l,r) for l,r in cols): cols=[]
                    part_metrics={}
                    if not cols:
                        try:
                            cols,rest,ratio=convert_multipass(rr,s.minimum,s.maximum,s.resolution,s.spacing,nonzero,s.passes,stats if s.debug or s.cleanup else None,s.cleanup and not s.keep,s.compensation,metrics=part_metrics if direct_parts or s.cleanup else None)
                            if cols:
                                residual.extend(rest)
                                overlap_rings.extend(part_metrics.pop("overlap_rings",rest))
                                ratios.append(ratio)
                        except Exception as exc: reason=str(exc)
                    if direct_parts:
                        if not part_metrics:
                            # The legacy simple raster route has no area metric.
                            # Measure its actual base-column footprint on a bounded grid.
                            try:
                                step=max(.035,s.resolution/(1.6**(max(1,min(5,s.passes))-1)))
                                extent=np.ptp(np.concatenate(rr),axis=0)
                                while np.prod(np.ceil(extent/step)+9)>3_000_000: step*=1.25
                                m,o=raster(rr,step,nonzero); cover=np.zeros_like(m)
                                for a,b in cols:
                                    mask,sl=polygon_footprint(np.concatenate([a,b[::-1]]),o,step,m.shape);cover[sl]|=mask
                                part_metrics=dict(input_area_mm2=float(m.sum()*step*step),covered_area_mm2=float((cover&m).sum()*step*step))
                            except Exception: part_metrics=None
                        if part_metrics and not cols: part_metrics["covered_area_mm2"]=0.
                        coverage_metrics.append(part_metrics)
                    if cols: successes.extend(cols)
                    else: failures.append((idx,reason))
                timings["conversion"]+=time.perf_counter()-tick
                if not successes and not direct_parts: raise ValueError('; '.join(str(i)+': '+reason for i,reason in failures))
                if direct_parts and any(i is None for i,_ in failures):
                    raise ValueError("Hybrid fallback failed; original object retained")
                cols=successes
                tick=time.perf_counter()
                cols,merged=join_and_route(cols,s.mode)
                vector_guides={}
                if direct_parts:
                    combined=route_hybrid(cols,direct_parts)
                    cols=[(l,r) for l,r,g in combined]
                    vector_guides={i:g for i,(_,_,g) in enumerate(combined) if g is not None}
                    skipped.append(f'{el.get("id","?")}: hybrid; {len(direct_parts)} vector columns; {len(cols)-len(direct_parts)} skeleton columns; {len(source_ids)+sum(len(rr) for _,rr in partial_remainders)} fallback subpaths; vector area {sum(z[4] for _,z in direct_parts):.4f} mm2; vector coverage 100% (polygon model)')
                    split_groups={tuple(ids) for ids,_ in direct_parts if len(ids)==3}
                    if split_groups:
                        skipped.append(f'{el.get("id","?")}: vector junction partition: {len(split_groups)} two-hole bands -> {2*len(split_groups)} satin columns; no raster conversion for those bands')
                    if partial_remainders:
                        multi_ids={tuple(ids) for ids,_ in partial_remainders}
                        n_open=sum(tuple(ids) in multi_ids and not z[3] for ids,z in direct_parts)
                        if n_open: skipped.append(f"Vector branches: {n_open} open columns")
                        n_multi=sum(tuple(ids) in multi_ids for ids,_ in direct_parts)
                        skipped.append(f'{el.get("id","?")}: local multi-hole partition: {len(partial_remainders)} bands; {n_multi} vector columns; {sum(len(rr) for _,rr in partial_remainders)} remainder subpaths')
                    if not parts:
                        skipped.append(f'{el.get("id","?")}: all-vector conversion; no residual fill; 100% polygon coverage')
                    if s.debug:
                        from .angle_pairing import quality
                        qs=np.array([quality(z) for _,z in direct_parts]); weights=np.array([z[4] for _,z in direct_parts])
                        skipped.append(f'vector angle proxy: area-weighted RMS {np.sqrt(np.average(qs[:,0]**2,weights=weights)):.2f} deg; weighted length >30 deg {np.average(qs[:,1],weights=weights):.2f}%; worst column RMS {max(qs[:,0]):.2f} deg (not actual stitches)')
                if merged: skipped.append(f'{el.get("id","?")}: {merged} merged columns')
                timings["merge and route"]+=time.perf_counter()-tick
                tick=time.perf_counter()
                parent=el.getparent(); inv=-parent.composed_transform(); group=inkex.Group(); group.set('id',self.svg.get_unique_id('auto-satin'))
                def line(points):
                    p=[inv.apply_to_point(tuple(q*scale)) for q in points]; return 'M '+' L '.join(f'{v[0]:.7f},{v[1]:.7f}' for v in p)
                def append_fill(rr):
                    n=inkex.PathElement(); n.set('d',' '.join(line(q)+' Z' for q in rr)); n.style={'fill':str(color),'stroke':'none','fill-rule':'evenodd'}; group.append(n)
                local_before={}
                if residual and not s.keep:
                    components=residual_components(residual)
                    local_before,_=local_fill_route(cols,components)
                    skipped.append(f'{el.get("id","?")}: {len(components)} local residual fill components')
                    local_before={i:[[q for g in groups for q in g]] for i,groups in local_before.items()}
                    skipped.append(f'{el.get("id","?")}: {len(local_before)} local residual SVG paths after bundling')
                if s.cleanup:
                    if s.keep: skipped.append("Micro cleanup skipped: Keep original fill is enabled")
                    else:
                        skipped.append(f"Micro tatami removed: {stats.get('removed dots',0)} islands, {stats.get('removed area mm2',0):.4f} mm2. Remaining fill groups: {len(local_before)+len(failures)}")
                neighbors=[(rr,nz) for node,c,rr,nz in geometry if node is not el and c==str(inkex.Color(color))]
                if overlap_rings: neighbors.append((overlap_rings,False))
                if separate:
                    neighbors.extend(([rings[i]],False) for i,_ in failures if i is not None)
                # Other generated columns are valid same-color junction targets.
                overlaps=0; crowded_cols=0; crowded_cells=0; underlay_cols=0
                cap_history=[]
                trim_count=0
                guides_before=guides_after=simplification_fallback=node_columns=0
                travel_mask=None
                if s.traveltrim:
                    try:
                        travel_step=max(.06,s.resolution)
                        travel_mask,travel_origin=raster(original_rings,travel_step,style.get('fill-rule','nonzero')!='evenodd')
                    except ValueError: pass
                has_skeleton=len(vector_guides)<len(cols)
                guard=JunctionGuard(cols,step=max(.035,s.resolution/3),margin=max(2.,s.overlap+1.)) if has_skeleton else None
                base_target_count=len(neighbors)
                targets=PreparedOverlapTargets(neighbors+[([np.concatenate([a,b[::-1]])],False) for a,b in cols]) if has_skeleton else None
                timings["residual and guard setup"]+=time.perf_counter()-tick
                for ci,(l,r) in enumerate(cols):
                    tick=time.perf_counter()
                    for rr in local_before.get(ci,[]): append_fill(rr)
                    old_l,old_r=l,r
                    factor={'quality':.5,'balanced':.75,'coverage':1.}[s.mode]
                    l,r,added=(l,r,0) if ci in vector_guides else smart_overlap(l,r,targets,s.overlap*factor,s.resolution,exclude=base_target_count+ci)
                    # Reject duplicate extensions near an already extended junction.
                    for end in (0,-1):
                        a,b=l[end],r[end]; oa,ob=old_l[end],old_r[end]
                        if np.linalg.norm(a-oa)+np.linalg.norm(b-ob)<1e-8: continue
                        center=(a+b+oa+ob)/4; width=np.linalg.norm(a-b)
                        if any(np.linalg.norm(center-c)<min(.25,width*.35,w*.35) for c,w in cap_history):
                            if end==0: l,r=l[1:],r[1:]
                            else: l,r=l[:-1],r[:-1]
                            added-=1
                    if ci not in vector_guides: l,r,added=guard.limit(l,r,old_l,old_r)
                    for end in (0,-1):
                        a,b=l[end],r[end]; oa,ob=old_l[end],old_r[end]
                        if np.linalg.norm(a-oa)+np.linalg.norm(b-ob)>1e-8:
                            cap_history.append(((a+b+oa+ob)/4,np.linalg.norm(a-b)))
                    overlaps+=added
                    timings["overlaps"]+=time.perf_counter()-tick
                    tick=time.perf_counter()
                    d=[line(l),line(r)]
                    # At least three rungs, interior only, slightly extended beyond both rails.
                    guides=vector_guides[ci] if ci in vector_guides else raw_rungs(l,r)
                    timings["rung generation"]+=time.perf_counter()-tick
                    tick=time.perf_counter()
                    guides_before+=len(guides)
                    guides, restored=(guides,False) if ci in vector_guides else simplify_rungs(l,r,guides,s.rungmode)
                    guides_after+=len(guides); simplification_fallback+=int(restored); node_columns+=int(not guides)
                    timings["rung simplification"]+=time.perf_counter()-tick
                    tick=time.perf_counter()
                    for a,b in guides:
                        v=b-a; d.append(line([a-.10*v,b+.10*v]))
                    n=inkex.PathElement(); n.set('d',' '.join(d)); n.style={'fill':'none','stroke':str(color),'stroke-width':str(scale*.15)}; n.set(NS+'satin_column','true'); n.set(NS+'pull_compensation_mm',str(min(s.compensation,.20*float(np.percentile(np.linalg.norm(r-l,axis=1),10)))));
                    params, fraction, cells=stitch_profile(l,r,s.pitch,s.underlay)
                    crowded_cols+=int(cells>0); crowded_cells+=cells
                    underlay_cols+=int(any(params.get(k)=='true' for k in ('center_walk_underlay','contour_underlay','zigzag_underlay')))
                    for key,value in params.items(): n.set(NS+key,value)
                    # Only inspect adjacent satin objects; an intervening fill
                    # has an unknown actual entry/exit and must not be guessed.
                    if travel_mask is not None and ci+1<len(cols) and not local_before.get(ci+1):
                        nl,nr=cols[ci+1]
                        if unsafe_travel((l[-1]+r[-1])/2,(nl[0]+nr[0])/2,travel_mask,travel_origin,travel_step):
                            n.set(NS+'trim_after','true'); trim_count+=1
                    group.append(n)
                    timings["export and stitch parameters"]+=time.perf_counter()-tick
                if failures and not s.keep:
                    import copy
                    for idx,reason in failures:
                        if idx is None: raise ValueError('Cannot preserve compound remainder safely')
                        n=copy.deepcopy(el); n.set('id',self.svg.get_unique_id('auto-satin-fill'))
                        n.path=inkex.CubicSuperPath([local[source_ids[idx]]]).to_path()
                        group.append(n)
                parent.insert(parent.index(el)+1,group)
                if s.debug:
                    skipped.append(f'{el.get("id","?")}: {len(cols)} columns; candidate statistics: {stats}')
                    skipped.append(f'{el.get("id","?")}: satin cap-to-cap distance estimate {route_distance(cols):.1f} mm (excludes fill and actual stitch routing)')
                skipped.append(f'{el.get("id","?")}: rung mode {s.rungmode}; {guides_before} -> {guides_after} guides; {simplification_fallback} fallback columns; {node_columns} node-method columns')
                if s.traveltrim: skipped.append(f'{el.get("id","?")}: {trim_count} predicted exposed satin-to-satin trims (not actual routing)')
                if s.debug or s.underlay:
                    skipped.append(f'{el.get("id","?")}: rail crowding proxy: {crowded_cols} columns, {crowded_cells} cells; adaptive underlay: {underlay_cols} columns (not actual needle counts)')
                if guard is not None: skipped.append(f'{el.get("id","?")}: {guard.report()}')
                if overlaps: skipped.append(f'{el.get("id","?")}: {overlaps} smart end overlaps')
                if direct_parts:
                    va=sum(z[4] for _,z in direct_parts)
                    if len(coverage_metrics)==len(parts) and all(coverage_metrics):
                        total=va+sum(m['input_area_mm2'] for m in coverage_metrics)
                        covered=va+sum(m['covered_area_mm2'] for m in coverage_metrics)
                        model="polygon model" if not parts else "mixed polygon/raster estimate"
                        skipped.append(f'{el.get("id","?")}: combined base satin coverage {covered/total:.4%}; vector share {va/total:.2%}; input area {total:.4f} mm2 ({model}; before overlaps, cleanup and compensation)')
                    else: skipped.append(f'{el.get("id","?")}: combined coverage unavailable (fallback measurement incomplete)')
                if ratios: skipped.append(f'{el.get("id","?")}: branch mode; '+('fallback-only ' if direct_parts else '')+'satin coverage '+', '.join(f'{v:.2%}' for v in ratios)+'; remaining fill retained')
                if failures: skipped.append(f'{el.get("id","?")}: {len(failures)} subpaths kept as fill; {len(cols)} satin columns')
                if not s.keep: parent.remove(el)
                count+=1
                if failures: warnings.append(skipped[-1])
            except Exception as e: warnings.append(f'{el.get("id","?")}: {e}')
        if not s.debug and count and count==len(nodes) and not warnings and not (s.cleanup and s.keep):
            return
        skipped=warnings+skipped
        if s.debug: skipped.append('Stage timing (s): '+', '.join(f'{k}={v:.2f}' for k,v in timings.items()))
        inkex.errormsg(f'Auto Satin v0.30 ({time.perf_counter()-started:.1f} s): converted {count} object(s). Notes: {len(skipped)}.\n'+'\n'.join(skipped[:25]))
