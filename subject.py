"""Validate explicitly supplied roles and audit physical line clearance."""
import re
from quality import check,save,need
from router import hits
import audit_route as audit

def inspect_plan(ir,out):
    if ir['mode'] in ('edit','custom_svg'):return []
    audit.plan(ir,out)
    ports={p['id']:p for c in ir.get('components',[]) for p in c.get('ports',[])}
    occupied_slots={}
    for obj in ir.get('components',[]):
        for port in obj.get('ports',[]):
            key=obj['id'],{'left':'W','right':'E','top':'N','bottom':'S'}.get(port.get('side'),port.get('side')),round(float(port.get('offset',.5)),6)
            need(key not in occupied_slots,'coincident ports '+port['id']+' and '+str(occupied_slots.get(key)))
            occupied_slots[key]=port['id']
    graph=[];usage={k:[] for k in ports}
    for f in ir.get('flows',[]):
        need(type(f.get('directed')) is bool,'state flow direction as a boolean')
        for side in ('source','target'):
            p=ports[f[side+'_port']]
            need(0<=float(p.get('offset',.5))<=1,'port offset '+p['id'])
            if f.get('directed',True):
                need(p.get('polarity','unknown') in ('unknown','both','out' if side=='source' else 'in'),'port direction conflict '+p['id'])
            if f.get('kind') not in ('unknown',None) and p.get('kind') not in (None,'unknown','generic','in','out','input','output','both'):
                need(f['kind']==p['kind'] or f['kind'] in p.get('accepts',[]),'port flow type conflict '+p['id'])
            usage[p['id']].append(f['id'])
        graph.append(dict(id=f['id'],kind=f['kind'],ends=[f['source_port'],f['target_port']],sources=f['evidence_ids']))
    for k,p in ports.items():
        if 'capacity' in p:need(type(p['capacity']) is int and len(usage[k])<=p['capacity'],'port capacity exceeded '+k)
    save(out/'interfaces.json',dict(links=graph,usage=usage,unconnected=[k for k in ports if not usage[k]],shared=[k for k in ports if len(usage[k])>1]))
    return [check('declared port direction, capacity and flow types',True)]

def inspect_svg(ir,nodes,out):
    if ir['mode']=='custom_svg':return []
    boxes={k:tuple(float(x.get('data-'+z)) for z in ['x','y','width','height']) for k,x in nodes.items() if x.get('data-component-id') and x.get('data-width')}
    generated=ir['mode']!='edit'
    if generated:
        boxes={c['id']:audit.box(nodes[c['id']+'-body']) for c in ir.get('components',[])}
    checks=audit.styles(ir,nodes) if generated else []
    rows=[]
    for f in ir.get('flows',[]):
        n=nodes[f['id']]
        pts=audit.points(n)
        if generated:
            import math
            for loc,pt in [('source_port',pts[0]),('target_port',pts[-1])]:
                port=nodes[f[loc]]
                gap=math.dist(pt,(float(port.get('cx')),float(port.get('cy'))))
                checks.append(check('port and path coincide '+f['id']+' '+loc,gap<.02,gap))
        bad=[k for k,box in boxes.items() if any(hits(a,b,box,-.005) for a,b in zip(pts,pts[1:]))]
        checks.append(check('flow avoids bodies '+f['id'],len(pts)>1 and not bad,bad))
        rows.append(dict(id=f['id'],points=pts,intersects=bad))
    steps={s['id']:audit.box(nodes['step-'+s['id']+'-body']) for s in ir.get('steps',[])}
    for rel in ir.get('step_relations',[]):
        k=rel['id'];n=nodes[k]
        pts=audit.points(n)
        checks.append(audit.attached(pts,steps,rel))
        bad=[key for key,box in steps.items() if any(hits(a,b,box,-.005) for a,b in zip(pts,pts[1:]))]
        checks.append(check('unobstructed step link '+k,len(pts)>1 and not bad and n.get('marker-end')=='url(#arrow-'+rel['kind']+')' and n.get('data-source-step')==rel['source_step'] and n.get('data-target-step')==rel['target_step'],bad))
        if rel.get('condition'):
            label=nodes.get(k+'-condition')
            checks.append(check('visible step condition '+k,label is not None and ''.join(label.itertext())==rel['condition']))
        rows.append(dict(id=k,points=pts,intersects=bad))
    if rows:save(out/'clearance.json',rows)
    return checks
