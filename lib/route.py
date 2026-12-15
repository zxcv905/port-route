"""Apparatus / technical-route rendering, validation and source-preserving edits.

Deterministic engine only. The native Agent extracts semantics and writes the
evidence-linked IR; this module lays out components and steps, routes flows
between explicit ports, exports real SVG/PDF/PNG, validates port anchors and
direction against the actual SVG, and applies source-preserving edits.
"""
import copy
import json
import math
import re
import shutil
import subprocess
import warnings
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from .core import (check, dump, read, sha, inside, safe_svg, norm, canonical)

SVG = 'http://www.w3.org/2000/svg'
ET.register_namespace('', SVG)

UNITS_PER_MM = 4.0

FLOW_STYLE = {
    'material': {'stroke': '#155e75', 'dash': None, 'label': 'Material 物料'},
    'energy': {'stroke': '#b45309', 'dash': None, 'label': 'Energy 能量'},
    'information': {'stroke': '#0e7490', 'dash': '6 3', 'label': 'Information 信息'},
    'control': {'stroke': '#6d28d9', 'dash': '7 3 2 3', 'label': 'Control 控制'},
    'measurement': {'stroke': '#15803d', 'dash': '2 3', 'label': 'Measurement 测量'},
    'sequence': {'stroke': '#334155', 'dash': None, 'label': 'Sequence 顺序'},
    'feedback': {'stroke': '#c2410c', 'dash': '4 3', 'label': 'Feedback 反馈'},
    'unknown': {'stroke': '#64748b', 'dash': '4 4', 'label': 'Unknown 未知'},
}

SIDE_DIR = {'N': (0, -1), 'top': (0, -1), 'S': (0, 1), 'bottom': (0, 1),
            'E': (1, 0), 'right': (1, 0), 'W': (-1, 0), 'left': (-1, 0)}


def tag(name):
    return '{' + SVG + '}' + name


def local(name):
    return name.rsplit('}', 1)[-1]


def element(parent, name, **attrs):
    text = attrs.pop('_text', None)
    node = ET.SubElement(parent, tag(name),
                         {k.replace('_', '-'): str(v) for k, v in attrs.items() if v is not None})
    if text is not None:
        node.text = str(text)
    return node


def _font(text, requested='DejaVu Sans'):
    from matplotlib import font_manager
    from fontTools.ttLib import TTFont
    requested = requested.split(',')[0].strip(' \"\'')
    candidates = [requested, 'DejaVu Sans', 'Arial', 'Noto Sans CJK SC', 'Noto Sans CJK JP',
                  'Droid Sans Fallback', 'Microsoft YaHei', 'SimHei', 'SimSun',
                  'AR PL SungtiL GB', 'AR PL UMing CN', 'WenQuanYi Micro Hei']
    needs = {ord(c) for c in text if not c.isspace()}
    tried = []
    for family in dict.fromkeys(candidates):
        try:
            path = font_manager.findfont(font_manager.FontProperties(family=family),
                                         fallback_to_default=False)
            with TTFont(path, fontNumber=0, lazy=True) as font:
                cmap = font.getBestCmap() or {}
            missing = sorted(needs - set(cmap))
            tried.append({'family': family, 'path': path, 'missing_codepoints': missing})
            if not missing:
                return family, path, {'requested': requested, 'actual': family,
                                      'substituted': family != requested,
                                      'glyphs_checked': len(needs), 'missing_codepoints': []}
        except Exception:
            continue
    raise ValueError('No installed font covers all labels; font attempts: '
                     + json.dumps(tried, ensure_ascii=False))


def _wrap(text, width, size, font_path):
    from PIL import ImageFont
    font = ImageFont.truetype(font_path, size=100)
    lines = []
    for paragraph in str(text).split('\n'):
        line = ''
        tokens = paragraph.split(' ') if ' ' in paragraph else list(paragraph)
        spacer = ' ' if ' ' in paragraph else ''
        for token in tokens:
            if font.getlength(token) / 100 * size > width:
                if line:
                    lines.append(line + spacer)
                    line = ''
                piece = ''
                for char in token:
                    if piece and font.getlength(piece + char) / 100 * size > width:
                        lines.append(piece)
                        piece = char
                    else:
                        piece += char
                line = piece
                continue
            trial = line + (spacer if line else '') + token
            if line and font.getlength(trial) / 100 * size > width:
                lines.append(line + spacer)
                line = token
            else:
                line = trial
        lines.append(line)
    return [ln for ln in lines if ln != '']


def _path_points(data):
    tokens = re.findall(r'[A-Za-z]|[-+0-9.eE]+', data)
    points, current, op = [], [], 'M'
    for token in tokens:
        if re.fullmatch(r'[A-Za-z]', token):
            op = token
            continue
        current.append(float(token))
        if len(current) == 2:
            points.append((current[0], current[1]))
            current = []
    if not points:
        raise ValueError('Empty SVG path')
    return points


def _path_d(points):
    if not points:
        raise ValueError('Empty route')
    return 'M ' + ' L '.join(f'{x:g} {y:g}' for x, y in points)


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _seg_intersection(p1, p2, p3, p4):
    """Proper interior intersection of segments p1p2 and p3p4; None otherwise."""
    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    d1 = cross(p3, p4, p1)
    d2 = cross(p3, p4, p2)
    d3 = cross(p1, p2, p3)
    d4 = cross(p1, p2, p4)
    if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and \
       ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)):
        denom = (p1[0] - p2[0]) * (p3[1] - p4[1]) - (p1[1] - p2[1]) * (p3[0] - p4[0])
        if abs(denom) < 1e-12:
            return None
        t = ((p1[0] - p3[0]) * (p3[1] - p4[1]) - (p1[1] - p3[1]) * (p3[0] - p4[0])) / denom
        return (p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1]))
    return None


def _simplify(points):
    out = []
    for point in points:
        if len(out) >= 2:
            a, b = out[-2], out[-1]
            if abs(a[0] - b[0]) < 1e-6 and abs(b[0] - point[0]) < 1e-6:
                out[-1] = point
                continue
            if abs(a[1] - b[1]) < 1e-6 and abs(b[1] - point[1]) < 1e-6:
                out[-1] = point
                continue
        if not out or _dist(out[-1], point) > 1e-6:
            out.append(point)
    return out


def _seg_overlap(a, b):
    a_h = abs(a[1][0] - a[0][0]) > 1e-9
    b_h = abs(b[1][0] - b[0][0]) > 1e-9
    if a_h != b_h:
        return 0.0
    if a_h:
        if abs(a[0][1] - b[0][1]) > 1e-9:
            return 0.0
        lo = max(min(a[0][0], a[1][0]), min(b[0][0], b[1][0]))
        hi = min(max(a[0][0], a[1][0]), max(b[0][0], b[1][0]))
        return max(0.0, hi - lo)
    if abs(a[0][0] - b[0][0]) > 1e-9:
        return 0.0
    lo = max(min(a[0][1], a[1][1]), min(b[0][1], b[1][1]))
    hi = min(max(a[0][1], a[1][1]), max(b[0][1], b[1][1]))
    return max(0.0, hi - lo)


def _point_on_segment(p, a, b, eps=1e-6):
    cross = (b[1] - a[1]) * (p[0] - a[0]) - (b[0] - a[0]) * (p[1] - a[1])
    if abs(cross) > 1e-6:
        return False
    return (min(a[0], b[0]) - eps <= p[0] <= max(a[0], b[0]) + eps and
            min(a[1], b[1]) - eps <= p[1] <= max(a[1], b[1]) + eps)


def _route_score(points, occupied):
    score = 0.001 * _path_len(points)
    for i in range(len(points) - 1):
        s1 = (points[i], points[i + 1])
        for s2 in occupied:
            overlap = _seg_overlap(s1, s2)
            if overlap > 1e-6:
                score += 100.0 + overlap
            elif _seg_intersection(s1[0], s1[1], s2[0], s2[1]) is not None:
                score += 5.0
            else:
                for endpoint in (s1[0], s1[1]):
                    if _point_on_segment(endpoint, s2[0], s2[1]):
                        score += 20.0
    return score


def _path_len(points):
    return sum(_dist(a, b) for a, b in zip(points, points[1:]))


def orthogonal_route(s, t, s_dir, t_dir, occupied=(), stub=18.0):
    """Orthogonal polyline from port s to port t, leaving along s_dir and entering t_dir."""
    out = (s[0] + s_dir[0] * stub, s[1] + s_dir[1] * stub)
    inn = (t[0] + t_dir[0] * stub, t[1] + t_dir[1] * stub)
    candidates = []
    if abs(out[0] - inn[0]) < 1e-6 or abs(out[1] - inn[1]) < 1e-6:
        candidates.append([s, out, inn, t])
    else:
        candidates.append([s, out, (out[0], inn[1]), inn, t])
        candidates.append([s, out, (inn[0], out[1]), inn, t])
    simplified = [_simplify(p) for p in candidates]
    simplified.sort(key=lambda p: _route_score(p, list(occupied)))
    return simplified[0]


def port_position(box, side, offset=0.5):
    x, y, w, h = box
    if side in ('N', 'top'):
        return (x + offset * w, y)
    if side in ('S', 'bottom'):
        return (x + offset * w, y + h)
    if side in ('E', 'right'):
        return (x + w, y + offset * h)
    return (x, y + offset * h)


def _evidence_attr(obj):
    return ','.join(obj.get('evidence_ids', []))


def audit_ir(ir, root):
    """Structural and evidence checks for the route IR."""
    schema = read(Path(__file__).resolve().parent.parent / 'schema/route_ir.schema.json')
    from .core import contract_errors
    structural = contract_errors(schema, ir)
    checks = [check('IR schema', not structural, structural)]
    if structural:
        return checks
    sources = {s['id']: s for s in ir.get('sources', [])}
    checks.append(check('source ID uniqueness', len(sources) == len(ir.get('sources', []))))
    for source in sources.values():
        path = inside(root, source['path'])
        ok = source.get('sha256') == sha(path)
        checks.append(check('source hash: ' + source['id'], ok, source['path']))
    evidence = {e['id']: e for e in ir.get('evidence', [])}
    for e in evidence.values():
        source = sources.get(e.get('source_id'))
        if not source:
            checks.append(check('evidence: ' + e['id'], False, 'Unknown source'))
            continue
        path = inside(root, source['path'])
        loc = e.get('locator', {})
        ok, detail = False, 'Unsupported locator; needs native source review'
        if 'line_start' in loc:
            lines = path.read_text(encoding='utf-8-sig').splitlines()
            start, end = loc['line_start'], loc.get('line_end', loc['line_start'])
            ok = isinstance(start, int) and isinstance(end, int) and 1 <= start <= end <= len(lines)
            fragment = '\n'.join(lines[start - 1:end]) if ok else ''
            ok = ok and bool(norm(e.get('quote', ''))) and norm(e['quote']) in norm(fragment)
            detail = {'locator': loc, 'quote_matched': ok, 'semantic_entailment': 'separate Agent review'}
        elif 'element_id' in loc:
            xml = safe_svg(path)
            nodes = [n for n in xml.iter() if n.get('id') == loc['element_id']]
            ok = len(nodes) == 1 and (not e.get('quote') or norm(e['quote']) in norm(''.join(nodes[0].itertext())))
            detail = loc
        elif 'page' in loc:
            try:
                p = subprocess.run([shutil.which('pdftotext') or 'pdftotext', '-f', str(loc['page']),
                                    '-l', str(loc['page']), str(path), '-'],
                                   capture_output=True, timeout=30)
                ok = p.returncode == 0 and bool(norm(e.get('quote', ''))) and \
                    norm(e['quote']) in norm(p.stdout.decode('utf-8', errors='replace'))
                detail = 'Text matched on physical page; inspect actual figure/page separately'
            except Exception as exc:
                detail = str(exc)
        checks.append(check('evidence: ' + e['id'], ok, detail))
    ids = [o['id'] for o in ir.get('components', []) + ir.get('flows', []) + ir.get('steps', [])]
    ids += [r['id'] for r in ir.get('step_relations', [])]
    ports = [p['id'] for c in ir.get('components', []) for p in c.get('ports', [])]
    checks.append(check('semantic ID uniqueness', len(ids + ports) == len(set(ids + ports))))
    for obj in ir.get('components', []) + ir.get('flows', []) + ir.get('steps', []) \
            + ir.get('step_relations', []):
        refs = obj.get('evidence_ids', [])
        checks.append(check('evidence links: ' + obj['id'], bool(refs) and all(e in evidence for e in refs)))
        if 'ports' in obj:
            for port in obj['ports']:
                prefs = port.get('evidence_ids', [])
                checks.append(check('port evidence: ' + port['id'],
                                    bool(prefs) and all(e in evidence for e in prefs)))
    comp_ids = {c['id'] for c in ir.get('components', [])}
    port_owner = {p['id']: c['id'] for c in ir.get('components', []) for p in c.get('ports', [])}
    port_side = {p['id']: p.get('side') for c in ir.get('components', []) for p in c.get('ports', [])}
    for flow in ir.get('flows', []):
        ok = (flow['source_component'] in comp_ids and flow['target_component'] in comp_ids
              and port_owner.get(flow['source_port']) == flow['source_component']
              and port_owner.get(flow['target_port']) == flow['target_component'])
        checks.append(check('flow ports: ' + flow['id'], ok,
                            {'source_port_owner': port_owner.get(flow['source_port']),
                             'target_port_owner': port_owner.get(flow['target_port'])}))
    step_ids = {s['id'] for s in ir.get('steps', [])}
    seq_edges, fb_edges = [], []
    for rel in ir.get('step_relations', []):
        checks.append(check('step relation endpoints: ' + rel['id'],
                            rel['source_step'] in step_ids and rel['target_step'] in step_ids))
        (seq_edges if rel['kind'] == 'sequence' else fb_edges).append(rel)
    pred = {s: set() for s in step_ids}
    for rel in seq_edges:
        pred[rel['target_step']].add(rel['source_step'])
    remaining = set(step_ids)
    while remaining:
        layer = sorted(s for s in remaining if not (pred[s] & remaining))
        if not layer:
            break
        remaining -= set(layer)
    checks.append(check('sequence edges acyclic', not remaining,
                        {'cycle_conflict_steps': sorted(remaining) if remaining else []}))
    canvas = ir.get('canvas', {})
    checks.append(check('positive physical canvas',
                        all(isinstance(canvas.get(k), (int, float)) and canvas[k] > 0
                            for k in ['width_mm', 'height_mm', 'dpi'])))
    return checks


def _measure_label(label, max_width, font_size, font_path):
    lines = _wrap(label, max_width, font_size, font_path)
    from PIL import ImageFont
    font = ImageFont.truetype(font_path, size=100)
    width = max((font.getlength(ln) / 100 * font_size for ln in lines), default=0)
    return lines, width


def _component_sizes(components, font_path):
    sizes = {}
    for comp in components:
        lines, text_w = _measure_label(comp.get('label', comp['id']), 120, 12, font_path)
        w = comp.get('width', max(84.0, text_w + 20))
        h = comp.get('height', max(46.0, len(lines) * 15 + 22))
        sizes[comp['id']] = (lines, w, h)
    return sizes


def _auto_grid(components, region, sizes):
    n = len(components)
    cols = max(1, int(math.ceil(math.sqrt(n))))
    rows = max(1, math.ceil(n / cols))
    cell_w = region[2] / cols
    cell_h = region[3] / rows
    boxes = {}
    for i, comp in enumerate(components):
        lines, w, h = sizes[comp['id']]
        col, row = i % cols, i // cols
        x = region[0] + col * cell_w + (cell_w - w) / 2
        y = region[1] + row * cell_h + (cell_h - h) / 2
        boxes[comp['id']] = (x, y, w, h)
    return boxes


def _layout_components(ir, region, font_path):
    components = ir.get('components', [])
    sizes = _component_sizes(components, font_path)
    explicit = [c for c in components if 'x' in c and 'y' in c]
    boxes = {}
    for comp in explicit:
        lines, w, h = sizes[comp['id']]
        boxes[comp['id']] = (float(comp['x']), float(comp['y']), w, h)
    auto = [c for c in components if c['id'] not in boxes]
    if auto:
        boxes.update(_auto_grid(auto, region, sizes))
    return boxes, sizes


def _topological_generations(steps, sequence_edges):
    pred = {s['id']: set() for s in steps}
    succ = defaultdict(set)
    for rel in sequence_edges:
        pred[rel['target_step']].add(rel['source_step'])
        succ[rel['source_step']].add(rel['target_step'])
    remaining = {s['id'] for s in steps}
    generations = []
    while remaining:
        layer = sorted(s for s in remaining if not (pred[s] & remaining))
        if not layer:
            return generations, sorted(remaining)
        generations.append(layer)
        remaining -= set(layer)
    return generations, []


def step_text(step):
    prefix = str(step['number'])+'  ' if 'number' in step else ''
    return prefix+step.get('label', step['id'])


def _step_sizes(steps, font_path):
    sizes = {}
    for step in steps:
        lines, text_w = _measure_label(step_text(step), 130, 12, font_path)
        w = step.get('width', max(96.0, text_w + 18))
        h = step.get('height', max(44.0, len(lines) * 15 + 20))
        if step.get('kind')=='decision':
            w=step.get('width',max(w,1.6*text_w+28))
            h=step.get('height',max(h,len(lines)*30+16))
        sizes[step['id']] = (lines, w, h)
    return sizes


def _layout_steps(ir, region, font_path):
    steps = ir.get('steps', [])
    seq_edges = [r for r in ir.get('step_relations', []) if r['kind'] == 'sequence']
    sizes = _step_sizes(steps, font_path)
    generations, cycle = _topological_generations(steps, seq_edges)
    if not generations:
        generations = [[s['id'] for s in steps]]
    boxes = {}
    row_top=region[1]
    heights=[max(sizes[sid][2] for sid in layer) for layer in generations]
    spacing=min(60,(region[3]-sum(heights))/max(1,len(generations)-1))
    if len(generations)>1 and spacing<24:raise ValueError('Step layout requires taller canvas')
    row_top+=max(0.,(region[3]-sum(heights)-spacing*(len(heights)-1))/2)
    ordering={s['id']:i for i,s in enumerate(steps)}
    for g_index, layer in enumerate(generations):
        layer.sort(key=ordering.get)
        row_h = max(sizes[sid][2] for sid in layer)
        total_w = sum(sizes[sid][1] for sid in layer) + 24 * (len(layer) - 1)
        cursor = region[0] + max(0.0, (region[2] - total_w) / 2)
        for sid in layer:
            lines, w, h = sizes[sid]
            boxes[sid] = (cursor, row_top + (row_h - h) / 2, w, h)
            cursor += w + 24
        row_top+=row_h+spacing
    return boxes, sizes, generations, cycle


def add_text(layer, id, x, y, lines, family, size, fill='#172033', anchor='middle', weight=None):
    t = element(layer, 'text', id=id, x=f'{x:g}', y=f'{y:g}', text_anchor=anchor,
                font_size=str(size), font_family=family, fill=fill,
                font_weight=weight)
    if len(lines) == 1:
        t.text = lines[0]
    else:
        for i, line in enumerate(lines):
            element(t, 'tspan', id=f'{id}-tspan-{i}', x=f'{x:g}',
                    dy=(0 if i == 0 else size * 1.22), _text=line)
    return t


def render(ir, out_dir):
    """Render apparatus / route / combined modes into editable layered SVG."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    canvas = ir.get('canvas', {})
    width_mm = float(canvas.get('width_mm', 170))
    height_mm = float(canvas.get('height_mm', 110))
    W, H = width_mm * UNITS_PER_MM, height_mm * UNITS_PER_MM
    mode = ir['mode']
    from audit_route import legend_keys
    components = ir.get('components', [])
    flows = ir.get('flows', [])
    steps = ir.get('steps', [])
    step_rels = ir.get('step_relations', [])

    lang=str(canvas.get('language','')).lower()
    def local_label(label):
        if lang.startswith('en'):return label.rsplit(' ',1)[0]
        if lang.startswith('zh'):return label.rsplit(' ',1)[-1]
        return label
    texts = [ir.get('title', '')] + [c.get('label', '') for c in components] \
        + [step_text(s) for s in steps] \
        + [f.get('qualifier', '') for f in flows] \
        + [r.get('condition', '') for r in step_rels] \
        + [local_label(v['label']) for v in FLOW_STYLE.values()] \
        + [p.get('name', '') for c in components for p in c.get('ports', [])]
    family, font_path, font_report = _font('\n'.join(texts), canvas.get('font_family', 'DejaVu Sans'))

    root = ET.Element(tag('svg'), {'width': f'{width_mm:g}mm', 'height': f'{height_mm:g}mm',
                                   'viewBox': f'0 0 {W:g} {H:g}'})
    element(root, 'title', _text=ir.get('title', 'Source-linked apparatus / route diagram'))
    defs = element(root, 'defs', id='definitions')
    for kind, style in FLOW_STYLE.items():
        marker = element(defs, 'marker', id='arrow-' + kind, markerWidth=10, markerHeight=10,
                         refX=8, refY=4, orient='auto', markerUnits='userSpaceOnUse')
        element(marker, 'path', d='M0 0 L8 4 L0 8 Z', fill=style['stroke'], stroke='none')
    layers = {n: element(root, 'g', id='layer-' + n)
              for n in ['background', 'components', 'steps', 'flows', 'ports', 'labels', 'legends']}
    element(layers['background'], 'rect', id='canvas-background', x=0, y=0, width=W, height=H,
            fill='#ffffff')

    margin = 26
    title_h = 30 if ir.get('title') else 14
    legend_rows = max(1, math.ceil(len(legend_keys(ir)) / 2))
    legend_h = 22 + legend_rows * 24

    if ir.get('title'):
        add_text(layers['labels'], 'figure-title', margin, title_h - 12, [ir['title']],
                 family, 15, '#172033', anchor='start', weight='bold')

    boxes = {}
    step_boxes = {}
    generations = []
    cycle = []
    crossings_report = {'flow_flow': [], 'junctions': []}

    if mode == 'route':
        region = (margin, title_h + 6, W - 2 * margin, H - title_h - legend_h - 20)
        step_boxes, step_sizes, generations, cycle = _layout_steps(ir, region, font_path)
    elif mode == 'combined':
        mid = title_h + (H - title_h - legend_h - 24) * 0.55
        comp_region = (margin, title_h + 4, W - 2 * margin, mid - title_h - 10)
        step_region = (margin, mid + 26, W - 2 * margin, H - legend_h - 20 - mid - 26)
        boxes, comp_sizes = _layout_components(ir, comp_region, font_path)
        step_boxes, step_sizes, generations, cycle = _layout_steps(ir, step_region, font_path)
        add_text(layers['labels'], 'region-steps-caption', W / 2, mid + 12,
                 [local_label('Technical route 技术路线')], family, 11, '#475569')
    else:  # apparatus
        region = (margin, title_h + 6, W - 2 * margin, H - title_h - legend_h - 20)
        boxes, comp_sizes = _layout_components(ir, region, font_path)

    # Draw components.
    for comp in components:
        x, y, w, h = boxes[comp['id']]
        g = element(layers['components'], 'g', id=comp['id'], data_component_id=comp['id'],
                    data_x=f'{x:g}', data_y=f'{y:g}', data_width=f'{w:g}', data_height=f'{h:g}')
        element(g, 'rect', id=comp['id'] + '-body', x=f'{x:g}', y=f'{y:g}', width=f'{w:g}',
                height=f'{h:g}', rx=6, fill=comp.get('fill', '#ffffff'), stroke='#1e3a5f',
                stroke_width=1.6, data_evidence=_evidence_attr(comp))
        ls = _wrap(comp.get('label', comp['id']), w - 14, 12, font_path)
        add_text(g, comp['id'] + '-label', x + w / 2, y + h / 2 - (len(ls) - 1) * 7.3 + 4.2,
                 ls, family, 12, '#172033')

    # Draw ports (separate top layer so ports stay visible above flows).
    port_positions = {}
    for comp in components:
        x, y, w, h = boxes[comp['id']]
        for port in comp.get('ports', []):
            px, py = port_position((x, y, w, h), port['side'], port.get('offset', 0.5))
            port_positions[port['id']] = (px, py)
            element(layers['ports'], 'circle', id=port['id'], cx=f'{px:g}', cy=f'{py:g}', r=3.4,
                    fill='#1e3a5f', stroke='#ffffff', stroke_width=1.0,
                    data_component=comp['id'], data_side=port['side'],
                    data_offset=str(port.get('offset', 0.5)), data_evidence=_evidence_attr(port))
            name = port.get('name', '')
            if name:
                ax = {'N': 'middle', 'top': 'middle', 'S': 'middle', 'bottom': 'middle',
                      'E': 'start', 'right': 'start', 'W': 'end', 'left': 'end'}[port['side']]
                dx = 0 if port['side'] in ('N', 'top', 'S', 'bottom') else \
                    (7 if port['side'] in ('E', 'right') else -7)
                dy = 0 if port['side'] in ('E', 'right', 'W', 'left') else \
                    (-8 if port['side'] in ('N', 'top') else 12)
                if dx:dy=-6
                else:dx=8;ax='start'
                add_text(layers['ports'], port['id'] + '-label', px + dx, py + dy, [name],
                         family, 10.5, '#1e3a5f', anchor=ax)

    # Route flows.
    occupied = []
    flow_path_points = {}
    for flow in flows:
        spos = port_positions[flow['source_port']]
        tpos = port_positions[flow['target_port']]
        sc = next(c for c in components if c['id'] == flow['source_component'])
        tc = next(c for c in components if c['id'] == flow['target_component'])
        sport = next(p for p in sc.get('ports', []) if p['id'] == flow['source_port'])
        tport = next(p for p in tc.get('ports', []) if p['id'] == flow['target_port'])
        sdir = SIDE_DIR[sport['side']]
        tdir = SIDE_DIR[tport['side']]
        from router import route
        points = route(spos,tpos,sdir,tdir,boxes.values(),(5,title_h,W-10,H-title_h-legend_h-5),occupied)
        occupied.extend((points[i], points[i + 1]) for i in range(len(points) - 1))
        flow_path_points[flow['id']] = points
        style = FLOW_STYLE.get(flow['kind'], FLOW_STYLE['unknown'])
        attrs = {'id': flow['id'], 'd': _path_d(points), 'fill': 'none', 'stroke': style['stroke'],
                 'stroke_width': 2.0, 'data_source_component': flow['source_component'],
                 'data_source_port': flow['source_port'], 'data_target_component': flow['target_component'],
                 'data_target_port': flow['target_port'], 'data_kind': flow['kind'],
                 'data_directed': 'true' if flow.get('directed') else 'false',
                 'data_evidence': _evidence_attr(flow)}
        if style['dash']:
            attrs['stroke_dasharray'] = style['dash']
        if flow.get('directed'):
            attrs['marker_end'] = f'url(#arrow-{flow["kind"]})'
        element(layers['flows'], 'path', **attrs)
        if flow.get('qualifier'):
            total = _path_len(points)
            target = total / 2
            acc = 0
            qx = qy = None
            for a, b in zip(points, points[1:]):
                seg = _dist(a, b)
                if acc + seg >= target:
                    f = (target - acc) / seg if seg else 0
                    qx, qy = a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
                    break
                acc += seg
            from PIL import ImageFont
            qw = ImageFont.truetype(font_path, size=100).getlength(str(flow['qualifier'])) / 100 * 10
            element(layers['labels'], 'rect', id=flow['id'] + '-qualifier-bg',
                    x=f'{qx - qw / 2 - 3:g}', y=f'{qy - 10:g}', width=f'{qw + 6:g}', height=14,
                    rx=2, fill='white', stroke='none')
            add_text(layers['labels'], flow['id'] + '-qualifier', qx, qy, [str(flow['qualifier'])],
                     family, 10, '#334155')

    # Draw steps and step relations.
    for step in steps:
        x, y, w, h = step_boxes[step['id']]
        lines = _wrap(step_text(step), w - 12, 12, font_path)
        g = element(layers['steps'], 'g', id='step-' + step['id'], data_step_id=step['id'],
                    data_x=f'{x:g}', data_y=f'{y:g}', data_width=f'{w:g}', data_height=f'{h:g}')
        if step.get('kind') == 'decision':
            element(g, 'polygon', id='step-' + step['id'] + '-body',
                    points=f'{x + w / 2:g} {y:g} {x + w:g} {y + h / 2:g} {x + w / 2:g} {y + h:g} {x:g} {y + h / 2:g}',
                    fill='#fff7ed', stroke='#9a3412', stroke_width=1.6, data_evidence=_evidence_attr(step))
        elif step.get('kind') == 'milestone':
            element(g, 'rect', id='step-' + step['id'] + '-body', x=f'{x:g}', y=f'{y:g}',
                    width=f'{w:g}', height=f'{h:g}', rx=min(20, h / 2),
                    fill='#f0fdf4', stroke='#166534', stroke_width=1.6, data_evidence=_evidence_attr(step))
        else:
            element(g, 'rect', id='step-' + step['id'] + '-body', x=f'{x:g}', y=f'{y:g}',
                    width=f'{w:g}', height=f'{h:g}', rx=5,
                    fill=step.get('fill', '#ffffff'), stroke='#1e3a5f', stroke_width=1.6,
                    data_evidence=_evidence_attr(step))
        add_text(g, 'step-' + step['id'] + '-label', x + w / 2,
                 y + h / 2 - (len(lines) - 1) * 7.3 + 4.2, lines, family, 12, '#172033')

    label_boxes=[]
    def condition(rel,pts,color):
        from PIL import ImageFont
        from router import hits
        value=rel.get('condition')
        if not value:return
        w=ImageFont.truetype(font_path,size=100).getlength(value)*.10
        # Prefer a separate segment after a split instead of the common stem.
        segments=list(zip(pts,pts[1:]))
        segments.sort(key=lambda ab: -_dist(*ab))
        for a,b in segments:
            cx,cy=(a[0]+b[0])/2,(a[1]+b[1])/2
            if a[0]==b[0]:
                candidates=[(cx+7,cy),(cx-7-w,cy)]
            else:
                candidates=[(cx-w/2,cy-12),(cx-w/2,cy+12)]
            for x,y in candidates:
                box=(x-2,y-7,w+4,14)
                if min(x-5,y-title_h-7,W-x-w-5,H-legend_h-y-7)<0:continue
                if any(x+w+3>u and x-3<u+dw and y+9>v and y-9<v+dh for u,v,dw,dh in list(step_boxes.values())+label_boxes):continue
                if any(hits(c,d,box,1) for c,d in occupied):continue
                label_boxes.append(box)
                add_text(layers['labels'],rel['id']+'-condition',x,y+3,[value],family,10,color,anchor='start')
                return
        raise ValueError('Make room for step condition '+rel['id'])
    label_jobs=[]
    for rel in step_rels:
        sb = step_boxes[rel['source_step']]
        tb = step_boxes[rel['target_step']]
        if rel['kind'] == 'sequence':
            spos = ((sb[0] + sb[2] / 2), sb[1] + sb[3])
            tpos = ((tb[0] + tb[2] / 2), tb[1])
            from router import route
            points = route(spos,tpos,(0,1),(0,-1),step_boxes.values(),(5,title_h,W-10,H-title_h-legend_h-5),occupied)
            occupied.extend(zip(points,points[1:]))
            style = FLOW_STYLE['sequence']
            element(layers['flows'], 'path', id=rel['id'], d=_path_d(points), fill='none',
                    stroke=style['stroke'], stroke_width=1.8, marker_end='url(#arrow-sequence)',
                    data_source_step=rel['source_step'], data_target_step=rel['target_step'],
                    data_kind='sequence', data_evidence=_evidence_attr(rel))
            label_jobs.append((rel,points,'#334155'))
        else:
            sx = sb[0] + sb[2]
            sy = sb[1] + sb[3] / 2
            tx = tb[0] + tb[2]
            ty = tb[1] + tb[3] / 2
            from router import route
            if sb==tb:
                if sb[1]<title_h+25:raise ValueError('Provide additional room for a self-loop')
                points=[(sx,sy),(sx+26,sy),(sx+26,sb[1]-18),(sx-sb[2]/2,sb[1]-18),(sx-sb[2]/2,sb[1])]
            else:
                points=route((sx,sy),(tx,ty),(1,0),(1,0),step_boxes.values(),(5,title_h,W-10,H-title_h-legend_h-5),occupied)
            d=_path_d(points)
            occupied.extend(zip(points,points[1:]))
            style = FLOW_STYLE['feedback']
            element(layers['flows'], 'path', id=rel['id'], d=d, fill='none',
                    stroke=style['stroke'], stroke_width=1.8, stroke_dasharray=style['dash'],
                    marker_end='url(#arrow-feedback)',
                    data_source_step=rel['source_step'], data_target_step=rel['target_step'],
                    data_kind='feedback', data_evidence=_evidence_attr(rel))
            label_jobs.append((rel,points,'#c2410c'))
    for job in label_jobs:condition(*job)

    # Legend.
    kinds = legend_keys(ir)
    element(layers['legends'],'line',id='legend-separator',x1=margin,y1=H-legend_h-4,x2=W-margin,y2=H-legend_h-4,stroke='#cbd5e1',stroke_width=1)
    legend_y = H - legend_h + 16
    for i, (kind, directed) in enumerate(kinds):
        col, row = i % 2, i // 2
        x = margin + col * (W - 2 * margin) / 2
        y = legend_y + row * 22
        style = FLOW_STYLE.get(kind, FLOW_STYLE['unknown'])
        line_attrs = {'id': 'legend-symbol-' + str(i), 'd': f'M {x:g} {y:g} H {x + 34:g}',
                      'fill': 'none', 'stroke': style['stroke'], 'stroke_width': 2.0}
        if style['dash']:
            line_attrs['stroke_dasharray'] = style['dash']
        if directed:
            line_attrs['marker_end'] = f'url(#arrow-{kind})'
        element(layers['legends'], 'path', **line_attrs)
        add_text(layers['legends'], 'legend-text-' + str(i), x + 44, y + 3.5, [local_label(style['label'])],
                 family, 10, '#334155', anchor='start')

    ET.ElementTree(root).write(out_dir / 'figure.svg', encoding='utf-8', xml_declaration=True)

    # Geometry checks.
    all_boxes = list(boxes.values()) + list(step_boxes.values())
    overlaps = []
    values = [(k, b) for k, b in {**boxes, **step_boxes}.items()]
    for i, (aid, a) in enumerate(values):
        for bid, b in values[i + 1:]:
            if min(a[0] + a[2], b[0] + b[2]) > max(a[0], b[0]) and \
               min(a[1] + a[3], b[1] + b[3]) > max(a[1], b[1]):
                overlaps.append([aid, bid])
    clipped = [k for k, b in values if b[0] < 0 or b[1] < 0 or b[0] + b[2] > W or b[1] + b[3] > H]
    checks = [
        check('node overlap', not overlaps, overlaps),
        check('node canvas clipping', not clipped, clipped),
        check('font glyph coverage', True, font_report),
    ]
    if cycle:
        checks.append(check('sequence edges acyclic', False,
                            {'cycle_conflict_steps': cycle}))
    layout = {'component_boxes': boxes, 'step_boxes': step_boxes, 'generations': generations,
              'flow_path_points': flow_path_points, 'units_per_mm': UNITS_PER_MM}
    return {'checks': checks, 'changes': [
        {'change': 'Generated editable layered apparatus/route diagram from evidence-linked IR',
         'human_confirmation': 'not_obtained'}],
        'layout': layout, 'font': font_report}


def _write_manifests(ir, out_dir):
    components = [{'id': c['id'], 'label': c.get('label'), 'kind': c.get('kind'),
                   'ports': c.get('ports', []), 'evidence_ids': c.get('evidence_ids', [])}
                  for c in ir.get('components', [])]
    flows = [{'id': f['id'], 'source': {'component': f['source_component'], 'port': f['source_port']},
              'target': {'component': f['target_component'], 'port': f['target_port']},
              'kind': f['kind'], 'directed': f.get('directed'), 'qualifier': f.get('qualifier'),
              'evidence_ids': f.get('evidence_ids', [])} for f in ir.get('flows', [])]
    steps = [{'id': s['id'], 'label': s.get('label'), 'number':s.get('number'), 'kind': s.get('kind'),
              'evidence_ids': s.get('evidence_ids', [])} for s in ir.get('steps', [])]
    relations = [{'id': r['id'], 'source_step': r['source_step'], 'target_step': r['target_step'],
                  'kind': r['kind'], 'condition': r.get('condition'),
                  'evidence_ids': r.get('evidence_ids', [])} for r in ir.get('step_relations', [])]
    dump(out_dir / 'component_manifest.json', components)
    dump(out_dir / 'connection_table.json', flows)
    if steps or relations:
        dump(out_dir / 'step_dependencies.json', {'steps': steps, 'relations': relations})


def _collect_svg_data(root):
    components, ports, flows, steps, step_edges = {}, {}, {}, {}, {}
    for node in root.iter():
        ident = node.get('id')
        if node.get('data-component-id') is not None and node.get('data-x') is not None:
            components[ident] = (float(node.get('data-x')), float(node.get('data-y')),
                                 float(node.get('data-width')), float(node.get('data-height')))
        if node.get('data-step-id') is not None and node.get('data-x') is not None:
            steps[node.get('data-step-id')] = (float(node.get('data-x')), float(node.get('data-y')),
                                               float(node.get('data-width')), float(node.get('data-height')))
        if node.get('data-component') is not None and node.get('data-side') is not None:
            ports[ident] = {'component': node.get('data-component'), 'side': node.get('data-side'),
                            'offset': float(node.get('data-offset') or 0.5)}
        if node.get('data-source-component') is not None and node.get('data-target-component') is not None:
            flows[ident] = node
        if node.get('data-source-step') is not None:
            step_edges[ident] = node
    return components, ports, flows, steps, step_edges


def validate_svg(ir, svg_path, tol=7.0):
    """Independent port-anchor / direction / connectivity check on the actual SVG."""
    root = safe_svg(svg_path)
    checks = []
    components, ports, flows, steps, step_edges = _collect_svg_data(root)
    comp_ids = {c['id'] for c in ir.get('components', [])}
    port_ir = {p['id']: (c['id'], p.get('side'), p.get('offset', 0.5))
               for c in ir.get('components', []) for p in c.get('ports', [])}

    # Every IR component and port present with correct side/offset.
    for comp_id in comp_ids:
        present = comp_id in components
        checks.append(check('component present: ' + comp_id, present))
    for pid, (owner, side, offset) in port_ir.items():
        node = ports.get(pid)
        ok = node is not None and node['component'] == owner and node['side'] == side \
            and abs(node['offset'] - offset) < 1e-6
        checks.append(check('port present/consistent: ' + pid, ok,
                           {'svg': node, 'ir_owner': owner, 'ir_side': side, 'ir_offset': offset}))

    def expected_port(pid):
        owner, side, offset = port_ir[pid]
        box = components.get(owner)
        if box is None:
            return None
        return port_position(box, side, offset)

    flow_points = {}
    for flow in ir.get('flows', []):
        node = flows.get(flow['id'])
        if node is None:
            checks.append(check('flow path present: ' + flow['id'], False, 'missing'))
            continue
        checks.append(check('flow path present: ' + flow['id'], True))
        d = node.get('d', '')
        try:
            pts = _path_points(d)
        except Exception as exc:
            checks.append(check('flow path parseable: ' + flow['id'], False, str(exc)))
            continue
        flow_points[flow['id']] = pts
        src, dst = expected_port(flow['source_port']), expected_port(flow['target_port'])
        if src is None or dst is None:
            checks.append(check('flow port resolvable: ' + flow['id'], False, 'port/component missing'))
            continue
        d_first, d_last = _dist(pts[0], src), _dist(pts[-1], dst)
        checks.append(check('flow source port anchor: ' + flow['id'], d_first <= tol,
                            {'distance': round(d_first, 2), 'tol': tol}))
        checks.append(check('flow target port anchor: ' + flow['id'], d_last <= tol,
                            {'distance': round(d_last, 2), 'tol': tol}))
        kind_ok = node.get('data-kind') == flow['kind']
        directed = bool(flow.get('directed'))
        marker_end = node.get('marker-end')
        marker_start = node.get('marker-start')
        direction_ok = not marker_start and (bool(marker_end) == directed)
        checks.append(check('flow kind consistent: ' + flow['id'], kind_ok,
                           {'svg_kind': node.get('data-kind'), 'ir_kind': flow['kind']}))
        checks.append(check('flow direction marker: ' + flow['id'], direction_ok,
                           {'marker_end': marker_end, 'marker_start': marker_start}))
        checks.append(check('flow data attributes: ' + flow['id'],
                            node.get('data-source-component') == flow['source_component']
                            and node.get('data-target-component') == flow['target_component']
                            and node.get('data-source-port') == flow['source_port']
                            and node.get('data-target-port') == flow['target_port']))

    # Step presence.
    for step in ir.get('steps', []):
        checks.append(check('step present: ' + step['id'], step['id'] in steps))

    # Step edge DAG (sequence only) and feedback separation.
    seq = [e for e in ir.get('step_relations', []) if e['kind'] == 'sequence']
    fb = [e for e in ir.get('step_relations', []) if e['kind'] == 'feedback']
    pred = {s['id']: set() for s in ir.get('steps', [])}
    for rel in seq:
        pred[rel['target_step']].add(rel['source_step'])
        node = step_edges.get(rel['id'])
        checks.append(check('step sequence edge present: ' + rel['id'], node is not None))
        if node is not None:
            checks.append(check('step sequence edge kind: ' + rel['id'], node.get('data-kind') == 'sequence'))
    remaining = {s['id'] for s in ir.get('steps', [])}
    while remaining:
        layer = sorted(s for s in remaining if not (pred[s] & remaining))
        if not layer:
            break
        remaining -= set(layer)
    checks.append(check('sequence DAG acyclic (SVG)', not remaining,
                        {'cycle_conflict_steps': sorted(remaining) if remaining else []}))
    for rel in fb:
        node = step_edges.get(rel['id'])
        checks.append(check('feedback edge present: ' + rel['id'], node is not None))
        if node is not None:
            checks.append(check('feedback edge kind: ' + rel['id'], node.get('data-kind') == 'feedback'))

    # Crossings vs junctions vs undeclared merges.
    pairs = list(flow_points.items())
    crossings = []
    merges = []
    junctions = defaultdict(int)
    for flow in ir.get('flows', []):
        junctions[flow['source_port']] += 1
        junctions[flow['target_port']] += 1
    for i, (aid, a) in enumerate(pairs):
        for bname, b in pairs[i + 1:]:
            for m in range(len(a) - 1):
                for n in range(len(b) - 1):
                    p = _seg_intersection(a[m], a[m + 1], b[n], b[n + 1])
                    if p is not None:
                        crossings.append({'between': [aid, bname],
                                          'point': [round(p[0], 2), round(p[1], 2)]})
            # Undeclared merge: an endpoint of one flow lies on the interior of another flow.
            for label, endpoint, other in [('end', a[-1], b), ('start', a[0], b)]:
                for n in range(len(other) - 1):
                    seg = (other[n], other[n + 1])
                    if _dist(seg[0], seg[1]) < 1e-6:
                        continue
                    near_end0 = _dist(endpoint, seg[0]) < tol
                    near_end1 = _dist(endpoint, seg[1]) < tol
                    if _point_on_segment(endpoint, seg[0], seg[1]) and not (near_end0 or near_end1):
                        merges.append({'flow': aid, 'endpoint': label,
                                       'touches_flow': bname,
                                       'point': [round(endpoint[0], 2), round(endpoint[1], 2)]})
    shared = {p: c for p, c in junctions.items() if c > 1}
    checks.append(check('flow crossings reported', True,
                        {'count': len(crossings), 'crossings': crossings}))
    checks.append(check('no undeclared flow merge', not merges, merges))
    checks.append(check('junction ports reported', True, {'shared_ports': shared}))
    return checks, {'crossings': crossings, 'merges': merges, 'junctions': shared}


def _canonical_allowed(root, allowed):
    return canonical(root, allowed)


def edit_svg(ir, root_dir, out_dir):
    """Source-preserving edit: move components + re-route incident flows, or text/attribute edits."""
    source = next(s for s in ir['sources'] if s['id'] == ir['edit_source_id'])
    original = inside(root_dir, source['path'])
    before = safe_svg(original)
    after = safe_svg(original)
    nodes = {n.get('id'): n for n in after.iter() if n.get('id')}
    allowed = {}
    changes = []

    def mark(node_id, field):
        allowed.setdefault(node_id, []).append(field)

    # Rebuild layout from the existing SVG data attributes.
    components, ports, flows, steps, step_edges = _collect_svg_data(after)
    boxes = dict(components)
    # Overlay IR components/ports/flows for authoritative connection table.
    ir_components = {c['id']: c for c in ir.get('components', [])}
    ir_flows = {f['id']: f for f in ir.get('flows', [])}
    port_side = {p['id']: p.get('side') for c in ir.get('components', []) for p in c.get('ports', [])}
    port_off = {p['id']: p.get('offset', 0.5) for c in ir.get('components', []) for p in c.get('ports', [])}

    for patch in ir.get('edits', []):
        target = patch['target_id']
        op = patch['operation']
        if op == 'move_component':
            if target not in boxes:
                raise ValueError('Cannot move unknown component: ' + target)
            nx, ny = float(patch['new_x']), float(patch['new_y'])
            ox, oy, w, h = boxes[target]
            boxes[target] = (nx, ny, w, h)
            changes.append({'target_id': target, 'field': 'position',
                            'before': [ox, oy], 'after': [nx, ny],
                            'evidence_ids': patch.get('evidence_ids', []),
                            'human_confirmation': 'not_obtained'})
        elif op == 'set_text':
            if target not in nodes or local(nodes[target].tag) not in {'text', 'tspan'}:
                raise ValueError('Text edit requires a leaf text/tspan: ' + target)
            n = nodes[target]
            if len(n):
                raise ValueError('Text edit on element with children unsupported: ' + target)
            if n.text != patch.get('old_value'):
                raise ValueError('Patch precondition mismatch: ' + target)
            n.text = str(patch.get('new_value'))
            mark(target, 'text')
            changes.append({'target_id': target, 'field': 'text',
                            'before': patch.get('old_value'), 'after': patch.get('new_value'),
                            'evidence_ids': patch.get('evidence_ids', []),
                            'human_confirmation': 'not_obtained'})
        elif op == 'set_attribute':
            if target not in nodes:
                raise ValueError('Unknown target: ' + target)
            n = nodes[target]
            field = patch['attribute']
            if field not in {'x', 'y', 'cx', 'cy', 'width', 'height', 'fill', 'stroke',
                             'stroke-width', 'font-size', 'font-family'}:
                raise ValueError('Unsupported patch field: ' + field)
            if n.get(field) != patch.get('old_value'):
                raise ValueError('Patch precondition mismatch: ' + target)
            n.set(field, str(patch.get('new_value')))
            mark(target, field)
            changes.append({'target_id': target, 'field': field,
                            'before': patch.get('old_value'), 'after': patch.get('new_value'),
                            'evidence_ids': patch.get('evidence_ids', []),
                            'human_confirmation': 'not_obtained'})
        else:
            raise ValueError('Unsupported patch operation: ' + op)

    moved = [c['target_id'] for c in changes if c['field'] == 'position']
    if moved:
        # Update component child geometry (body, label) and port positions.
        for comp_id in moved:
            nx, ny, w, h = boxes[comp_id]
            comp_node = nodes.get(comp_id)
            if comp_node is None:
                raise ValueError('Component group missing in SVG: ' + comp_id)
            comp_node.set('data-x', f'{nx:g}')
            comp_node.set('data-y', f'{ny:g}')
            mark(comp_id, 'data-x')
            mark(comp_id, 'data-y')
            body = nodes.get(comp_id + '-body')
            if body is not None:
                body.set('x', f'{nx:g}')
                body.set('y', f'{ny:g}')
                mark(comp_id + '-body', 'x')
                mark(comp_id + '-body', 'y')
            label = nodes.get(comp_id + '-label')
            if label is not None:
                label.set('x', f'{nx + w / 2:g}')
                label.set('y', f'{ny + h / 2 + 4.2:g}')
                mark(comp_id + '-label', 'x')
                mark(comp_id + '-label', 'y')
                for child in label:
                    if local(child.tag) == 'tspan':
                        child.set('x', f'{nx + w / 2:g}')
                        if child.get('id'):
                            mark(child.get('id'), 'x')
            for pid, node in ports.items():
                if node['component'] != comp_id:
                    continue
                if pid not in port_side:
                    continue
                side = port_side[pid]
                offset = port_off.get(pid, 0.5)
                px, py = port_position((nx, ny, w, h), side, offset)
                pnode = nodes.get(pid)
                if pnode is not None:
                    pnode.set('cx', f'{px:g}')
                    pnode.set('cy', f'{py:g}')
                    mark(pid, 'cx')
                    mark(pid, 'cy')
                plabel = nodes.get(pid + '-label')
                if plabel is not None:
                    ax = {'N': 'middle', 'S': 'middle', 'E': 'start', 'W': 'end'}[side]
                    dx = 0 if side in ('N', 'S') else (7 if side == 'E' else -7)
                    dy = 0 if side in ('E', 'W') else (-8 if side == 'N' else 12)
                    if dx:dy=-6
                    else:dx=6
                    plabel.set('x', f'{px + dx:g}')
                    plabel.set('y', f'{py + dy:g}')
                    mark(pid + '-label', 'x')
                    mark(pid + '-label', 'y')
        # Re-route every flow whose endpoint component moved.
        occupied = []
        for flow in ir_flows.values():
            sc = flow['source_component']
            tc = flow['target_component']
            spos = port_position(boxes[sc], port_side[flow['source_port']],
                                 port_off.get(flow['source_port'], 0.5))
            tpos = port_position(boxes[tc], port_side[flow['target_port']],
                                 port_off.get(flow['target_port'], 0.5))
            sdir = SIDE_DIR[port_side[flow['source_port']]]
            tdir = SIDE_DIR[port_side[flow['target_port']]]
            from router import route
            points = route(spos,tpos,sdir,tdir,boxes.values(),(5,25,ir['canvas']['width_mm']*4-10,ir['canvas']['height_mm']*4-45),occupied)
            occupied.extend((points[i], points[i + 1]) for i in range(len(points) - 1))
            fnode = nodes.get(flow['id'])
            if fnode is None:
                raise ValueError('Flow path missing in SVG: ' + flow['id'])
            before_d = fnode.get('d')
            fnode.set('d', _path_d(points))
            mark(flow['id'], 'd')
            changes.append({'target_id': flow['id'], 'field': 'd',
                            'before': before_d, 'after': _path_d(points),
                            'reason': 'rerouted after component move',
                            'evidence_ids': flow.get('evidence_ids', []),
                            'human_confirmation': 'not_obtained'})

    preserved = _canonical_allowed(before, allowed) == _canonical_allowed(after, allowed)
    if not preserved:
        raise ValueError('Non-target SVG changed')

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(original, out_dir / 'original.svg')
    candidate = out_dir / 'figure.svg.candidate'
    try:
        ET.ElementTree(after).write(candidate, encoding='utf-8', xml_declaration=True)
        safe_svg(candidate)
        candidate.replace(out_dir / 'figure.svg')
    finally:
        candidate.unlink(missing_ok=True)
    unchanged = [n.get('id') for n in before.iter() if n.get('id') and n.get('id') not in allowed]
    audit = {'original_sha256': sha(original), 'output_sha256': sha(out_dir / 'figure.svg'),
             'changes': changes, 'non_target_preserved': preserved,
             'non_target_ids': unchanged, 'non_target_count': len(unchanged),
             'connection_diff': {'rerouted_flows': sorted(ir_flows),
                                 'moved_components': moved,
                                 'preserved_bindings': [
                                     {'flow': f['id'], 'source_port': f['source_port'],
                                      'target_port': f['target_port']} for f in ir_flows.values()]},
             'human_confirmation': 'not_obtained'}
    dump(out_dir / 'edit_audit.json', audit)
    return {'checks': [check('non-target XML preservation', preserved, {'unchanged_ids': unchanged})],
            'changes': changes}


# --------------------------------------------------------------------------- export

def _length(value, default=0):
    if value is None:
        return default
    text = str(value).strip()
    match = re.fullmatch(r'([-+0-9.eE]+)\s*(px|pt|mm|cm|in)?', text)
    if not match:
        raise ValueError('Unsupported SVG length: ' + text)
    return float(match[1]) * {'px': 1, 'pt': 96 / 72, 'mm': 96 / 25.4, 'cm': 96 / 2.54,
                              'in': 96, None: 1}[match[2]]


def _dimensions(root):
    width = _length(root.get('width'))
    height = _length(root.get('height'))
    if not width or not height:
        raise ValueError('SVG requires explicit positive width and height')
    view = [float(x) for x in re.split(r'[ ,]+', root.get('viewBox', f'0 0 {width} {height}').strip())]
    if len(view) != 4 or view[2] <= 0 or view[3] <= 0:
        raise ValueError('Invalid SVG viewBox')
    return width / 96 * 25.4, height / 96 * 25.4, view


def _transform(text):
    from matplotlib.transforms import Affine2D
    transform = Affine2D()
    if not text:
        return transform
    matches = list(re.finditer(r'([A-Za-z]+)\s*\(([^)]*)\)', text))
    if re.sub(r'([A-Za-z]+)\s*\(([^)]*)\)', '', text).strip(' ,\t\n'):
        raise ValueError('Invalid SVG transform')
    for match in matches:
        op = match[1]
        v = [float(x) for x in re.split(r'[ ,]+', match[2].strip())]
        current = Affine2D()
        if op == 'translate':
            current.translate(v[0], v[1] if len(v) > 1 else 0)
        elif op == 'scale':
            current.scale(v[0], v[1] if len(v) > 1 else v[0])
        elif op == 'rotate':
            current.rotate_deg_around(v[1], v[2], v[0]) if len(v) == 3 else current.rotate_deg(v[0])
        elif op == 'matrix' and len(v) == 6:
            current = Affine2D.from_values(*v)
        elif op == 'skewX':
            current.skew_deg(v[0], 0)
        elif op == 'skewY':
            current.skew_deg(0, v[0])
        else:
            raise ValueError('Unsupported SVG transform: ' + op)
        transform = current + transform
    return transform


def _path(data):
    from fontTools.pens.basePen import BasePen
    from fontTools.svgLib.path import parse_path
    from matplotlib.path import Path as MPath

    class Pen(BasePen):
        def __init__(self):
            super().__init__(None)
            self.vertices = []
            self.codes = []

        def _moveTo(self, p):
            self.vertices.append(p)
            self.codes.append(MPath.MOVETO)

        def _lineTo(self, p):
            self.vertices.append(p)
            self.codes.append(MPath.LINETO)

        def _curveToOne(self, p1, p2, p3):
            self.vertices.extend([p1, p2, p3])
            self.codes.extend([MPath.CURVE4] * 3)

        def _qCurveToOne(self, p1, p2):
            self.vertices.extend([p1, p2])
            self.codes.extend([MPath.CURVE3] * 2)

        def _closePath(self):
            self.vertices.append(self.vertices[0])
            self.codes.append(MPath.CLOSEPOLY)

        def _endPath(self):
            pass

    pen = Pen()
    parse_path(data, pen)
    return MPath(pen.vertices, pen.codes)


def _matplotlib_svg(root, pdf_path, png_path, dpi):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.patches import Rectangle, FancyBboxPatch, Ellipse, PathPatch
    from matplotlib.path import Path as MPath
    from matplotlib.transforms import Affine2D
    from matplotlib import font_manager
    matplotlib.rcParams['pdf.fonttype'] = 42
    matplotlib.rcParams['svg.fonttype'] = 'none'
    width_mm, height_mm, view = _dimensions(root)
    vx, vy, vw, vh = view
    if abs(width_mm / height_mm - vw / vh) > 1e-5:
        raise ValueError('Fallback requires physical aspect ratio matching viewBox')
    fig = Figure(figsize=(width_mm / 25.4, height_mm / 25.4), dpi=dpi)
    FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(vx, vx + vw)
    ax.set_ylim(vy + vh, vy)
    ax.set_axis_off()
    scale = (width_mm / 25.4 * 72) / vw
    ids = {n.get('id'): n for n in root.iter() if n.get('id')}
    diagnostics = []
    defaults = {'fill': 'black', 'stroke': 'none', 'stroke-width': '1', 'font-family': 'DejaVu Sans',
                'font-size': '16', 'text-anchor': 'start', 'font-weight': 'normal',
                'font-style': 'normal', 'opacity': '1'}
    supported = {'svg', 'g', 'defs', 'title', 'desc', 'metadata', 'rect', 'circle', 'ellipse',
                 'line', 'path', 'polyline', 'polygon', 'text', 'tspan', 'marker'}
    visual_attributes = {'clip-path', 'mask', 'filter', 'fill-rule', 'clip-rule', 'vector-effect',
                         'textLength', 'lengthAdjust', 'writing-mode'}
    supported_css = set(defaults) | {'stroke-dasharray', 'stroke-linecap', 'stroke-linejoin',
                                     'fill-opacity', 'stroke-opacity', 'marker-end', 'marker-start',
                                     'display', 'visibility', 'dominant-baseline'}

    def style_of(node, parent):
        style = dict(parent)
        for k, v in node.attrib.items():
            key = local(k)
            if key in defaults or key in {'stroke-dasharray', 'stroke-linecap', 'stroke-linejoin',
                                          'fill-opacity', 'stroke-opacity', 'marker-end',
                                          'marker-start', 'display', 'visibility',
                                          'dominant-baseline'}:
                style[key] = v
        for chunk in node.get('style', '').split(';'):
            if ':' in chunk:
                k, v = chunk.split(':', 1)
                k = k.strip()
                if k not in supported_css:
                    raise ValueError('Unsupported SVG CSS appearance property: ' + k)
                style[k] = v.strip()
        bad = visual_attributes.intersection(set(node.attrib) | set(style))
        if bad:
            raise ValueError('Unsupported SVG appearance attributes: ' + ','.join(sorted(bad)))
        for key in ('fill', 'stroke'):
            if 'url(' in style.get(key, ''):
                raise ValueError('SVG paint server requires another renderer')
        return style

    def draw(node, parent, transform, marker=False):
        name = local(node.tag)
        if name not in supported:
            raise ValueError('Unsupported SVG visual element: ' + name)
        if name in {'defs', 'title', 'desc', 'metadata'}:
            return
        style = style_of(node, parent)
        if style.get('display') == 'none' or style.get('visibility') == 'hidden':
            return
        transform = _transform(node.get('transform')) + transform
        if name in {'svg', 'g', 'marker'}:
            if float(style.get('opacity', '1')) != 1:
                raise ValueError('Group compositing opacity requires a full SVG renderer')
            for child in node:
                draw(child, style, transform, marker)
            return
        alpha = float(style.get('opacity', 1))
        if style.get('fill-opacity') not in {None, '1'} or style.get('stroke-opacity') not in {None, '1'}:
            raise ValueError('Separate fill/stroke opacity unsupported in fallback')
        face = style.get('fill', 'black')
        face = 'none' if face == 'none' else face
        stroke = style.get('stroke', 'none')
        width = _length(style.get('stroke-width', '1')) * scale
        matrix = transform.get_matrix()
        sx = math.hypot(matrix[0, 0], matrix[1, 0])
        sy = math.hypot(matrix[0, 1], matrix[1, 1])
        if stroke != 'none':
            if abs(sx - sy) > 1e-8 or abs(matrix[0, 0] * matrix[0, 1] + matrix[1, 0] * matrix[1, 1]) > 1e-8:
                raise ValueError('Nonuniform/sheared SVG stroke transforms require a full SVG renderer')
            width *= sx
        kw = {'facecolor': face, 'edgecolor': stroke, 'linewidth': width, 'alpha': alpha,
              'transform': transform + ax.transData}
        patch = None
        path = None
        if name == 'rect':
            x, y, w, h = (_length(node.get(k)) for k in ('x', 'y', 'width', 'height'))
            rx = _length(node.get('rx'))
            ry = _length(node.get('ry'), rx)
            if node.get('rx') and node.get('ry') and abs(rx - ry) > 1e-7:
                raise ValueError('Unequal SVG corner radii require a full renderer')
            if rx or ry:
                patch = FancyBboxPatch((x, y), w, h, boxstyle=f'round,pad=0,rounding_size={rx or ry:g}', **kw)
            else:
                patch = Rectangle((x, y), w, h, **kw)
        elif name in {'circle', 'ellipse'}:
            cx, cy = _length(node.get('cx')), _length(node.get('cy'))
            rx = _length(node.get('r' if name == 'circle' else 'rx'))
            ry = rx if name == 'circle' else _length(node.get('ry'))
            patch = Ellipse((cx, cy), 2 * rx, 2 * ry, **kw)
        elif name == 'line':
            path = MPath([(_length(node.get('x1')), _length(node.get('y1'))),
                          (_length(node.get('x2')), _length(node.get('y2')))], [MPath.MOVETO, MPath.LINETO])
        elif name == 'path':
            path = _path(node.get('d', ''))
        elif name in {'polygon', 'polyline'}:
            values = [float(x) for x in re.split(r'[ ,\n\t]+', node.get('points', '').strip())]
            if len(values) % 2:
                raise ValueError('Invalid SVG points')
            points = list(zip(values[::2], values[1::2]))
            codes = [MPath.MOVETO] + [MPath.LINETO] * (len(points) - 1)
            if name == 'polygon':
                points.append(points[0])
                codes.append(MPath.CLOSEPOLY)
            path = MPath(points, codes)
        elif name == 'text':
            matrix = transform.get_matrix()
            if abs(matrix[0, 0] - 1) > 1e-8 or abs(matrix[1, 1] - 1) > 1e-8 or \
               abs(matrix[0, 1]) > 1e-8 or abs(matrix[1, 0]) > 1e-8:
                raise ValueError('Scaled/rotated/sheared SVG text requires a full SVG renderer')
            if len(node) and node.text and node.text.strip():
                raise ValueError('Mixed SVG text and tspans require cursor-aware full SVG renderer')
            if len(node) > 1 and any(child.get('x') is None for child in node):
                raise ValueError('Inline flowing tspans require a cursor-aware full SVG renderer')
            x, y = _length(node.get('x')), _length(node.get('y'))
            cursor = [x, y]

            def text_run(part, run_style):
                nonlocal cursor
                if part.get('x') is not None:
                    cursor[0] = _length(part.get('x'))
                if part.get('y') is not None:
                    cursor[1] = _length(part.get('y'))
                cursor[0] += _length(part.get('dx'))
                cursor[1] += _length(part.get('dy'))
                value = part.text or ''
                if value:
                    family, path, report = _font(value, run_style.get('font-family', 'DejaVu Sans'))
                    diagnostics.append(report)
                    size = _length(run_style.get('font-size', 16)) * scale
                    font = font_manager.FontProperties(
                        fname=path, size=size, weight=run_style.get('font-weight', 'normal'),
                        style=run_style.get('font-style', 'normal'))
                    baseline = run_style.get('dominant-baseline', 'alphabetic')
                    va = {'middle': 'center', 'central': 'center', 'hanging': 'top',
                          'text-before-edge': 'top'}.get(baseline, 'baseline')
                    ax.text(cursor[0], cursor[1], value, fontproperties=font,
                            color=run_style.get('fill', 'black'),
                            ha={'start': 'left', 'middle': 'center', 'end': 'right'}.get(
                                run_style.get('text-anchor'), 'left'),
                            va=va, alpha=alpha, transform=transform + ax.transData)

            text_run(node, style)
            for child in node:
                if local(child.tag) != 'tspan':
                    raise ValueError('Only tspan is supported inside SVG text')
                if child.get('transform'):
                    raise ValueError('Transformed tspan unsupported')
                if child.tail and child.tail.strip():
                    raise ValueError('Mixed SVG text tail requires full SVG renderer')
                text_run(child, style_of(child, style))
            return
        elif name == 'tspan':
            raise ValueError('tspan outside text')
        if path is not None:
            patch = PathPatch(path, **kw)
        if patch is not None:
            dash = style.get('stroke-dasharray')
            if dash and dash != 'none':
                patch.set_linestyle((0, tuple(float(x) * scale for x in re.split(r'[ ,]+', dash))))
            patch.set_capstyle({'square': 'projecting'}.get(style.get('stroke-linecap', 'butt'),
                                                           style.get('stroke-linecap', 'butt')))
            patch.set_joinstyle(style.get('stroke-linejoin', 'miter'))
            ax.add_patch(patch)
        if path is not None and not marker:
            for key, at_end in [('marker-end', True), ('marker-start', False)]:
                ref = style.get(key)
                if not ref:
                    continue
                match = re.fullmatch(r'url\(#([^\)]+)\)', ref)
                if not match or match[1] not in ids:
                    raise ValueError('Unknown marker reference: ' + ref)
                definition = ids[match[1]]
                if local(definition.tag) != 'marker':
                    raise ValueError('Marker reference is not marker')
                vertices = path.vertices
                if len(vertices) < 2:
                    continue
                point = vertices[-1] if at_end else vertices[0]
                neighbor = vertices[-2] if at_end else vertices[1]
                angle = math.atan2(point[1] - neighbor[1], point[0] - neighbor[0])
                orient = definition.get('orient', '0')
                if orient not in {'auto', 'auto-start-reverse'}:
                    angle = math.radians(float(orient))
                elif orient == 'auto-start-reverse' and not at_end:
                    angle += math.pi
                unit_scale = _length(style.get('stroke-width', 1)) \
                    if definition.get('markerUnits', 'strokeWidth') == 'strokeWidth' else 1
                marker_transform = Affine2D().translate(-_length(definition.get('refX')),
                                                        -_length(definition.get('refY'))) \
                    .scale(unit_scale).rotate(angle).translate(*point) + transform
                if definition.get('viewBox'):
                    raise ValueError('Marker viewBox unsupported in fallback')
                for child in definition:
                    draw(child, defaults, marker_transform, True)

    draw(root, defaults, Affine2D())
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        fig.savefig(pdf_path, format='pdf', dpi=dpi, metadata={'Creator': 'port-route SVG DOM vector adapter'})
        fig.savefig(png_path, format='png', dpi=dpi)
    relevant = [str(w.message) for w in caught if 'Glyph' in str(w.message)]
    if relevant:
        raise ValueError('Missing font glyphs: ' + '; '.join(relevant))
    fig.clear()
    return {'font_runs': diagnostics, 'supported_svg_subset': True}


def export_svg(svg_path, out_dir, stem='figure', dpi=300):
    svg_path = Path(svg_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = {'exports': [], 'checks': [], 'errors': [], 'renderer': None}
    pdf_path, png_path = out_dir / (stem + '.pdf'), out_dir / (stem + '.png')
    try:
        root = safe_svg(svg_path)
        width_mm, height_mm, view = _dimensions(root)
        px = (round(width_mm / 25.4 * dpi), round(height_mm / 25.4 * dpi))
        try:
            import cairosvg
            cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf_path))
            cairosvg.svg2png(url=str(svg_path), write_to=str(png_path),
                             output_width=px[0], output_height=px[1])
            result['renderer'] = 'CairoSVG ' + str(getattr(cairosvg, '__version__', 'unknown'))
        except ImportError:
            report = _matplotlib_svg(root, pdf_path, png_path, dpi)
            result['renderer'] = 'Matplotlib strict SVG DOM vector adapter'
            result['adapter'] = report
        except Exception as exc:
            result.setdefault('warnings',[]).append({'stage': 'CairoSVG', 'error': str(exc),
                                     'fallback': 'Matplotlib strict SVG DOM adapter'})
            report = _matplotlib_svg(root, pdf_path, png_path, dpi)
            result['renderer'] = 'Matplotlib strict SVG DOM vector adapter'
            result['adapter'] = report
        from PIL import Image, ImageChops
        with Image.open(png_path) as image:
            image.load()
            if image.size != px:
                image = image.resize(px, Image.Resampling.LANCZOS)
            image.save(png_path, dpi=(dpi, dpi))
        with Image.open(png_path) as image:
            image.load()
            rgb = image.convert('RGB')
            diff = ImageChops.difference(rgb, Image.new('RGB', rgb.size, rgb.getpixel((0, 0))))
            result['checks'].append(
                {'check': stem + ' PNG actual dimensions and DPI',
                 'result': 'pass' if image.size == px and all(abs(x - dpi) < 1 for x in image.info.get('dpi', (0, 0))) else 'fail',
                 'detail': {'pixels': image.size, 'dpi': image.info.get('dpi'), 'expected_pixels': px}})
            result['checks'].append(
                {'check': stem + ' preview nonuniform pixels',
                 'result': 'pass' if diff.getbbox() else 'fail',
                 'detail': 'Actual decoded raster; not proof of scientific correctness or readability'})
        if pdf_path.read_bytes().startswith(b'%PDF-'):
            result['exports'] = [pdf_path.name, png_path.name]
        if shutil.which('pdfinfo'):
            info = subprocess.run(['pdfinfo', str(pdf_path)], capture_output=True, text=True,errors='replace', timeout=20)
            dims = re.search(r'Page size:\s*([\d.]+)\s*x\s*([\d.]+)\s*pts', info.stdout)
            passed = info.returncode == 0 and bool(dims) and \
                abs(float(dims[1]) - width_mm / 25.4 * 72) < 1 and \
                abs(float(dims[2]) - height_mm / 25.4 * 72) < 1
            result['checks'].append(
                {'check': stem + ' PDF opens and page size',
                 'result': 'pass' if passed else 'fail', 'detail': info.stdout or info.stderr})
        else:
            result['checks'].append({'check': stem + ' PDF opens and page size',
                                     'result': 'not_checked', 'detail': 'pdfinfo unavailable'})
        if shutil.which('pdffonts'):
            fonts = subprocess.run(['pdffonts', str(pdf_path)], capture_output=True, text=True,errors='replace', timeout=20)
            lines = [line for line in fonts.stdout.splitlines()[2:] if line.strip()]
            embedded = bool(lines) and all(
                re.search(r'\byes\s+(?:yes|no)\s+(?:yes|no)\s+\d+\s+\d+\s*$', line) for line in lines)
            result['checks'].append(
                {'check': stem + ' PDF fonts embedded',
                 'result': 'pass' if fonts.returncode == 0 and embedded else 'fail',
                 'detail': fonts.stdout or fonts.stderr})
        else:
            result['checks'].append({'check': stem + ' PDF fonts embedded',
                                     'result': 'not_checked', 'detail': 'pdffonts unavailable'})
    except Exception as exc:
        result['errors'].append({'stage': 'export', 'error': str(exc)})
        result['checks'].append({'check': stem + ' real SVG rendering', 'result': 'fail', 'detail': str(exc)})
    return result
