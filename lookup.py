"""Locate an evidence quote, editable object or SVG ID in an existing build."""
from pathlib import Path
import argparse,json
from quality import read,save

def links(ir,nodes,items,ev,out):
    owners={}
    for i in ir.get('instances',[]):
        owners.setdefault(i['entity_id'],[]).append(i['id'])
    for s in ir.get('steps',[]):
        owners[s['id']]=['step-'+s['id']]
    for enc in ir.get('data_encodings',[]):
        owners[enc['id']]=[k for k in nodes if k.startswith('legend-data-'+enc['id']+'-')]
    by_svg={}
    by_ref={k:[] for k in ev}
    index={}
    for key,refs in items.items():
        targets=[]
        for root in owners.get(key,[key]):
            for suffix in ('','-body','-label','-condition','-qualifier','-modification'):
                k=root+suffix
                if k in nodes and k not in targets:
                    targets.append(k)
                    by_svg.setdefault(k,[]).append(key)
        for ref in set(refs):
            by_ref[ref].append(key)
        index[key]={'svg_ids':targets,'evidence_ids':refs}
    save(out/'index.json',dict(objects=index,by_svg=by_svg,by_evidence=by_ref,
        review_unmapped=[k for k,r in index.items() if not r['svg_ids']]))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    g=p.add_mutually_exclusive_group(required=True)
    for flag in ('object','evidence','svg'):
        g.add_argument('--'+flag)
    a=p.parse_args()
    ix=read(a.out/'index.json')
    trace=read(a.out/'trace.json')
    if a.evidence is not None:
        ids=ix['by_evidence'].get(a.evidence)
    elif a.svg is not None:
        ids=ix['by_svg'].get(a.svg)
    else:
        ids=[a.object] if a.object in ix['objects'] else None
    if ids is None:p.error('Unknown identifier. Use an exact ID from index.json.')
    objects={k:ix['objects'][k] for k in ids}
    refs={ref for row in objects.values() for ref in row['evidence_ids']}
    if a.evidence:refs.add(a.evidence)
    print(json.dumps(dict(objects=objects,evidence={e:trace['evidence'][e] for e in sorted(refs)}),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
