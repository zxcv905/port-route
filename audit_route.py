"""Reconstruct the generated orthogonal paths and their actual shape anchors."""
from collections import defaultdict
import math,re
from quality import check,save,need
from lib.route import FLOW_STYLE

def legend_keys(ir):
    return list(dict.fromkeys([(f['kind'],f['directed']) for f in ir.get('flows',[])]
                          +[(f['kind'],True) for f in ir.get('step_relations',[])]))

def plan(ir,out):
    from lib.route import _topological_generations
    steps=ir.get('steps',[])
    edges=ir.get('step_relations',[])
    if not steps and not edges:return
    seq=[e for e in edges if e['kind']=='sequence']
    layers,cycle=_topological_generations(steps,seq)
    need(not cycle,'A sequence cannot contain a cycle. Check the supplied directions and feedback.')
    previous=defaultdict(list)
    following=defaultdict(list)
    numbers={}
    for s in steps:
        if 'number' in s:
            number=str(s['number']).strip()
            need(isinstance(s['number'],(str,int)) and type(s['number'])!=bool and number and number not in numbers,'missing or duplicate step number '+number)
            numbers[number]=s['id']
    for e in seq:
        a,b=e['source_step'],e['target_step']
        previous[b].append(a)
        following[a].append(b)
    ancestors={}
    for layer in layers:
        for k in layer:
            ancestors[k]=set(previous[k])
            for p in previous[k]:ancestors[k].update(ancestors[p])
    loops=[]
    for e in edges:
        if e['kind']!='feedback':continue
        a,b=e['source_step'],e['target_step']
        loops.append(dict(id=e['id'],condition=e.get('condition'),source=a,target=b,
                     closes_sequence=(a==b or b in ancestors[a]),evidence=e['evidence_ids']))
    save(out/'order.json',dict(levels=layers,numbers=numbers,feedback=loops,
        predecessors=previous,successors=following,
        joins={k:sorted(set(v)) for k,v in previous.items() if len(set(v))>1},
        branches={k:sorted(set(v)) for k,v in following.items() if len(set(v))>1},
        interpretation='Levels are layout ranks. Confirm concurrency and join rules against the source.'))
    for entry in loops:
        need(entry['closes_sequence'],'Feedback does not return to a predecessor. Recheck '+entry['id'])

def points(node):
    d=node.get('d','').strip()
    num=r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?'
    pair=num+r'[\s,]+'+num
    need(not node.get('transform') and re.fullmatch(r'M\s*'+pair+r'(?:\s*L\s*'+pair+r')+',d),
         'Require local absolute M/L path for '+node.get('id',''))
    vals=list(map(float,re.findall(num,d)))
    need(all(map(math.isfinite,vals)),'Nonfinite path')
    pts=list(zip(vals[::2],vals[1::2]))
    need(all((a[0]==b[0])!=(a[1]==b[1]) for a,b in zip(pts,pts[1:])),'Nonorthogonal or empty segment')
    return pts

def box(node):
    need(not node.get('transform'),'Transformed shape needs a manual geometry check')
    if node.tag.endswith('polygon'):
        nums=list(map(float,node.get('points').replace(',',' ').split()))
        x,y=nums[::2],nums[1::2]
        bounds=(min(x),min(y),max(x)-min(x),max(y)-min(y))
        need(len(x)==len(y)==4 and all(math.dist(pt,anchor(bounds,side))<.02 for pt,side in zip(zip(x,y),'NESW')),'Changed diamond geometry')
        return bounds
    need(node.tag.endswith('rect'),'Unsupported shape')
    return tuple(float(node.get(k)) for k in ['x','y','width','height'])

def anchor(bounds,side):
    x,y,w,h=bounds
    return {'N':(x+w/2,y),'S':(x+w/2,y+h),'E':(x+w,y+h/2),'W':(x,y+h/2)}[side]

def attached(pts,boxes,r):
    a,b=r['source_step'],r['target_step']
    src,dst=('S','N') if r['kind']=='sequence' else ('E','N' if a==b else 'E')
    gaps=(math.dist(pts[0],anchor(boxes[a],src)),math.dist(pts[-1],anchor(boxes[b],dst)))
    return check('actual step endpoints '+r['id'],max(gaps)<.02,dict(sides=src+dst,gaps=gaps))

def visible_style(node,kind,directed):
    style=FLOW_STYLE[kind]
    return (node.get('marker-end')==('url(#arrow-'+kind+')' if directed else None)
        and node.get('marker-start') is None and node.get('stroke')==style['stroke']
        and node.get('stroke-dasharray')==(style['dash'] or None))

def styles(ir,nodes):
    checks=[]
    for i,(kind,directed) in enumerate(legend_keys(ir)):
        n=nodes['legend-symbol-'+str(i)]
        checks.append(check('actual legend arrow and dash '+str(i),visible_style(n,kind,directed)))
    for rel in ir.get('flows',[])+ir.get('step_relations',[]):
        node=nodes[rel['id']]
        checks.append(check('actual line style '+rel['id'],visible_style(node,rel['kind'],rel.get('directed',True))))
    for step in ir.get('steps',[]):
        k='step-'+step['id']
        text=''.join(nodes[k+'-label'].itertext())
        clean=lambda s:''.join(s.split())
        want=(str(step['number'])+' ' if 'number' in step else '')+step['label']
        checks.append(check('visible step identity '+step['id'],clean(text)==clean(want)))
    return checks
