#!/usr/bin/env python3
"""port-route offline Agent-to-renderer handoff. No language extraction here."""
import sys
sys.dont_write_bytecode = True
import argparse
import datetime
import json
import shutil
import time
from pathlib import Path

from lib.core import (dump, read, sha, check, probe, load_case, contract_schema,
                      contract_errors, index_inputs, safe_svg, inside)
from lib.route import (audit_ir, render, edit_svg, validate_svg, export_svg)


from grounding import resolve
import publication_extra as publication

def skeleton(case):
    return {'case_id': case.get('case_id'), 'parse': {'status': 'ok', 'notes': []},
            'case_status': 'incomplete', 'artifact': {}, 'evidence': [], 'verification': [],
            'change_log': [], 'missing_information': [], 'uncertainty': [], 'errors': []}


def adapt(result, case, ir):
    schema = contract_schema(case.get('output_contract'))
    props = schema.get('properties', {})
    reserved = {'case_id', 'parse', 'case_status', 'artifact', 'evidence', 'verification',
                'change_log', 'missing_information', 'uncertainty', 'errors', 'sources',
                'component_manifest', 'connection_table', 'step_dependencies', 'edit_audit'}
    for key, pointer in ir.get('result_bindings', {}).items():
        if key not in props or key in reserved:
            continue
        try:
            value = result
            for part in pointer.strip('/').split('/'):
                part = part.replace('~1', '/').replace('~0', '~')
                if isinstance(value, list) and part.isdigit():
                    value = value[int(part)]
                else:
                    value = value[part]
            result[key] = value
        except (KeyError, TypeError):
            result['missing_information'].append({'field': key, 'reason': 'result binding unresolved: ' + pointer})
    for key, value in ir.get('result_fields', {}).items():
        if key in props and key not in result:
            result[key] = value
    for key in schema.get('required', list(props)):
        if key not in result:
            result['missing_information'].append({'field': key, 'reason': 'No actual result/binding available'})
    emitted = result
    if schema.get('additionalProperties') is False:
        emitted = {k: v for k, v in result.items() if k in props or k == 'case_id'}
    validation_schema = dict(schema)
    validation_schema['properties'] = {**schema.get('properties', {}),
                                       'case_id': {'type': 'string'}}
    errors = contract_errors(validation_schema, emitted)
    return emitted, errors


def files_manifest(out):
    files = [p for p in out.rglob('*') if p.is_file() and not p.is_symlink() and
             (p.suffix in {'.svg', '.pdf', '.png'} or
              p.name in {'figure_ir.json', 'component_manifest.json', 'connection_table.json',
                         'step_dependencies.json', 'edit_audit.json', 'check_report.json'})]
    return {p.relative_to(out).as_posix(): {'sha256': sha(p), 'size_bytes': p.stat().st_size}
            for p in files}


def write_result(out, result, case, ir):
    emitted, errors = adapt(result, case, ir)
    if result.get('missing_information') and result['case_status'] == 'complete':
        result['case_status'] = 'incomplete'
        emitted, errors = adapt(result, case, ir)
    if errors:
        result['case_status'] = 'incomplete'
        result['verification'].append(check('output contract', False, errors))
        for item in errors:
            result['missing_information'].append({'field': 'output_contract', 'reason': item})
        emitted, _ = adapt(result, case, ir)
    else:
        result['verification'].append(check('output contract', True))
    dump(out / 'diagnostics.json', result)
    dump(out / 'result.json', emitted)


def normalize_ir(ir):
    if ir.get('mode') == 'edit':
        ir.setdefault('edit_source_id', ir.get('edit', {}).get('source_id'))
    return ir


def verification_checks(ir, root, out):
    checks = []
    xml = safe_svg(out / 'figure.svg')
    checks.append(check('SVG editable text',
                        any(e.tag.rsplit('}', 1)[-1] == 'text' and ''.join(e.itertext()).strip()
                            for e in xml.iter())))
    checks.append(check('SVG layers',
                        any(e.tag.rsplit('}', 1)[-1] == 'g' and e.get('id') for e in xml.iter())))
    for name in ['figure.pdf', 'figure.png']:
        checks.append(check('required export: ' + name,
                            (out / name).is_file() and (out / name).stat().st_size > 0))
    try:
        from PIL import Image, ImageChops
        with Image.open(out / 'figure.png') as img:
            img.load()
            canvas = ir['canvas']
            target = [round(canvas[k] / 25.4 * canvas['dpi']) for k in ['width_mm', 'height_mm']]
            checks.append(check('PNG pixel size',
                                all(abs(a - b) <= 1 for a, b in zip(img.size, target)),
                                {'actual': list(img.size), 'target': target}))
            dpi = img.info.get('dpi', ())
            checks.append(check('PNG DPI', len(dpi) == 2 and all(abs(d - canvas['dpi']) < 1 for d in dpi),
                                list(dpi)))
            rgb = img.convert('RGBA')
            base = Image.new('RGBA', img.size, 'white')
            base.alpha_composite(rgb)
            rgb = base.convert('RGB')
            checks.append(check('PNG decoded non-uniform',
                                ImageChops.difference(rgb, Image.new('RGB', img.size, rgb.getpixel((0, 0)))).getbbox() is not None))
    except Exception as exc:
        checks.append(check('PNG decode', False, str(exc)))
    if ir['mode'] == 'edit':
        audit = read(out / 'edit_audit.json')
        original = next(s for s in ir['sources'] if s['id'] == ir['edit_source_id'])
        from lib.route import _canonical_allowed, _collect_svg_data
        checks.append(check('independent original hash',
                            sha(inside(root, original['path'])) == audit['original_sha256']))
        checks.append(check('edit non-target preservation', audit.get('non_target_preserved') is True,
                            audit.get('non_target_count')))
        checks.append(check('original preview exists', (out / 'before.png').is_file()))
    return checks


def review_checks(ir, out, review_path):
    if not review_path or not Path(review_path).is_file():
        return [check('native semantic and visual review', False,
                      'Awaiting Agent inspection of actual preview and source; use verify --review FILE')]
    review = read(review_path)
    checks = [check('review binds current figure', review.get('figure_sha256') == sha(out / 'figure.svg')),
              check('review binds current IR', review.get('ir_sha256') == sha(out / 'figure_ir.json')),
              check('review binds current preview', review.get('preview_sha256') == sha(out / 'figure.png'))]
    semantic = review.get('semantic_review', {})
    visual = review.get('visual_review', {})
    needed = {o['id'] for o in ir.get('components', []) + ir.get('flows', []) + ir.get('steps', [])}
    needed.update(r['id'] for r in ir.get('step_relations', []))
    needed.update(p['target_id'] for p in ir.get('edits', []))
    reviewed = {item.get('element_id') for item in semantic.get('items', [])
                if item.get('status') == 'supported'}
    checks.append(check('semantic review element coverage', needed <= reviewed,
                        {'required': sorted(needed), 'reviewed': sorted(reviewed)}))
    checks.append(check('no contradicted native review claims',
                        all(item.get('status') == 'supported' for item in semantic.get('items', []))))
    checks += [check('native semantic review', semantic.get('status') == 'supported' and bool(semantic.get('items')), semantic),
               check('native preview review', visual.get('status') == 'pass' and bool(visual.get('observations')), visual),
               check('workorder coverage review', review.get('coverage', {}).get('status') == 'pass', review.get('coverage', {}))]
    checks.append(check('no unresolved blocking uncertainty',
                        not any(u.get('blocking', True) for u in review.get('uncertainty', []))))
    dump(out / 'review.json', review)
    return checks


def requested_checks(ir, result):
    checks = []
    canvas = ir.get('canvas', {})
    checks.append(check('requested color space supported',
                        canvas.get('color_space', 'RGB') in {'RGB', 'sRGB'}, canvas.get('color_space', 'RGB')))
    formats = ir.get('export_formats', ir.get('constraints', {}).get('required_formats', ['svg', 'pdf', 'png']))
    checks.append(check('requested export formats supported',
                        isinstance(formats, list) and set(str(f).lower().lstrip('.') for f in formats) <= {'svg', 'pdf', 'png'},
                        formats))
    for name in ir.get('constraints', {}).get('required_checks', []):
        matching = [c for c in result.get('verification', []) if name in c['check']]
        checks.append(check('mandatory export check: ' + name,
                            bool(matching) and all(c['result'] == 'pass' for c in matching), matching))
    return checks


def run_check(ir, out, work):
    svg_path = out / 'figure.svg'
    if not svg_path.is_file():
        raise ValueError('figure.svg missing; run build first')
    checks, detail = validate_svg(ir, svg_path)
    report = {'svg_sha256': sha(svg_path), 'ir_sha256': sha(out / 'figure_ir.json'),
              'checks': checks, 'layout_detail': detail}
    dump(out / 'check_report.json', report)
    dump(work / 'check_report.json', report)
    return checks, report


def main(args):
    out, work = Path(args.out).resolve(), Path(args.work).resolve()
    case, root, task = load_case(args.case)
    if out == root or out.is_relative_to(root) or work == root or work.is_relative_to(root):
        raise ValueError('Output/work must be separate from immutable input directory')
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    result = skeleton(case)
    if not case.get('case_id'):
        result['missing_information'].append({'field': 'case_id',
                                              'reason': 'Input identifier missing; not fabricated'})
    contract_schema(case.get('output_contract'))

    if args.command == 'prepare':
        result['missing_information'].append({'field': 'route_ir',
                                              'reason': 'Native Agent must inspect source and write reviewed IR'})
        entries = index_inputs(case, root, work)
        result['parse']['status'] = 'partial' if any(e['status'] == 'failed' for e in entries) else 'ok'
        result['sources'] = entries
        dump(out / 'probe.json', probe())
        write_result(out, result, case, {})
        return 0

    if args.command == 'check':
        ir = read(args.ir or out / 'figure_ir.json')
        checks, report = run_check(ir, out, work)
        result = skeleton(case)
        result['verification'] = checks
        result['artifact'] = {'check_report': 'check_report.json'}
        result['case_status'] = 'complete' if all(c['result'] != 'fail' for c in checks) else 'incomplete'
        result['parse']['status'] = 'ok'
        dump(out / 'diagnostics.json', result)
        print(json.dumps({'command': 'check',
                          'pass': sum(c['result'] == 'pass' for c in checks),
                          'fail': sum(c['result'] == 'fail' for c in checks),
                          'checks': checks}, ensure_ascii=False))
        return 0 if result['case_status'] == 'complete' else 1

    if args.command == 'verify':
        ir = read(out / 'figure_ir.json')
        result = read(out / 'diagnostics.json')
        result['verification'] = [c for c in result.get('verification', []) if c.get('stage') == 'build']
        checks = verification_checks(ir, root, out)
        manifest = read(out / 'artifact_manifest.json')
        for name, info in manifest.items():
            checks.append(check('artifact integrity: ' + name,
                                (out / name).is_file() and sha(out / name) == info['sha256']))
        svg_checks, _ = validate_svg(ir, out / 'figure.svg')
        for c in svg_checks:
            c['stage'] = 'verify'
        checks += svg_checks
        checks += review_checks(ir, out, args.review)
        result['verification'] += checks
    else:
        if not args.ir:
            raise ValueError('build requires --ir from native Agent extraction')
        ir = normalize_ir(resolve(read(args.ir),root,work))
        settings=ir.pop('publication',{})
        if ir.get('case_id') is not None and ir['case_id'] != case.get('case_id'):
            raise ValueError('IR belongs to a different input case')
        previous = [p for p in out.rglob('*') if p.is_file() and p.name not in {'run_history.json', 'probe.json'}]
        if previous:
            archive = work / 'revisions' / datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%f')
            for p in previous:
                dest = archive / p.relative_to(out)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(p), str(dest))
        dump(out / 'figure_ir.json', ir)
        dump(work / 'figure_ir.json', ir)
        result['evidence'] = ir.get('evidence', [])
        result['sources'] = ir.get('sources', [])
        result['uncertainty'] = ir.get('uncertainty', [])
        result['verification'] = audit_ir(ir, root)
        from quality import precheck
        result['verification']+=precheck(4,ir,out)
        if any(c['result'] == 'fail' for c in result['verification']):
            result['case_status'] = 'blocked'
            write_result(out, result, case, ir)
            return 2
        if ir['mode'] == 'custom_svg':
            from lib.route import safe_svg as _safe
            src = inside(work, ir['custom_svg_path'])
            xml = _safe(src)
            ids = {n.get('id') for n in xml.iter() if n.get('id')}
            semantic_ids = {o['id'] for o in ir.get('components', []) + ir.get('flows', []) + ir.get('steps', [])}
            if not semantic_ids <= ids:
                raise ValueError('Custom SVG lacks semantic IDs: ' + str(sorted(semantic_ids - ids)))
            shutil.copyfile(src, out / 'figure.svg')
            generated = {'checks': [check('custom SVG semantic IDs', True)],
                         'changes': [{'change': 'Copied native Agent source-linked custom SVG after safety validation',
                                      'sha256': sha(src), 'human_confirmation': 'not_obtained'}]}
        elif ir['mode'] == 'edit':
            generated = edit_svg(ir, root, out)
            before = export_svg(out / 'original.svg', out, stem='before', dpi=ir['canvas']['dpi'])
            result['verification'] += before.get('checks', [])
            result['errors'] += before.get('errors', [])
            result['edit_audit'] = 'edit_audit.json'
        else:
            from lib.route import _write_manifests
            generated = render(ir, out)
            _write_manifests(ir, out)
            result['component_manifest'] = 'component_manifest.json'
            result['connection_table'] = 'connection_table.json'
            if ir.get('steps') or ir.get('step_relations'):
                result['step_dependencies'] = 'step_dependencies.json'
        result['verification'] += generated.get('checks', [])
        result['change_log'] = generated.get('changes', [
            {'change': 'Generated editable diagram from evidence-linked IR', 'human_confirmation': 'not_obtained'}])
        publication.decorate(ir,settings,out)
        exports = export_svg(out / 'figure.svg', out, dpi=ir['canvas']['dpi'])
        result['verification'] += exports.get('checks', [])
        result['errors'] += exports.get('errors', [])
        for c in result['verification']:
            c['stage'] = 'build'
        svg_checks, _ = validate_svg(ir, out / 'figure.svg')
        for c in svg_checks:
            c['stage'] = 'build'
        result['verification'] += svg_checks
        result['artifact'] = {'editable_source': 'figure.svg', 'exports': exports.get('exports', []),
                              'preview': 'figure.png' if 'figure.png' in exports.get('exports', []) else None,
                              'renderer': exports.get('renderer')}
        if ir['mode'] == 'edit':
            result['artifact']['original_source'] = 'original.svg'
        dump(out / 'export_report.json', exports)
        dump(out / 'artifact_manifest.json', files_manifest(out))
        if not args.review:
            result['verification'].append(check('native semantic and visual review', False,
                                               'Awaiting Agent inspection; run verify --review FILE'))
        for key, filename in ir.get('output_names', {}).items():
            src = {'editable_source': 'figure.svg', 'pdf': 'figure.pdf', 'png': 'figure.png'}.get(key)
            if src and (out / src).is_file():
                target = inside(out, filename)
                target.parent.mkdir(parents=True, exist_ok=True)
                if target != out / src:
                    shutil.copyfile(out / src, target)
                if key == 'editable_source':
                    result['artifact'][key] = filename
                else:
                    result['artifact']['exports'].append(filename)

    result['verification'] += requested_checks(ir, result)
    from quality import release_checks
    result['verification']+=release_checks(4,args,ir,root,out,result)
    blocks = bool(result.get('missing_information')) or bool(result.get('errors')) or not case.get('case_id')
    blocks = blocks or any(u.get('blocking', True) for u in ir.get('uncertainty', []))
    result['case_status'] = ('complete' if not blocks and all(c['result'] != 'fail' for c in result['verification'])
                             else 'incomplete')
    write_result(out, result, case, ir)
    return 0 if result['case_status'] == 'complete' else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['probe', 'prepare', 'build', 'check', 'verify'])
    parser.add_argument('--case', default='/input/case.json')
    parser.add_argument('--work', default='/app/work')
    parser.add_argument('--out', default='/app/output')
    parser.add_argument('--ir')
    parser.add_argument('--review')
    args = parser.parse_args()
    if args.command != 'probe':
        input_root = Path(args.case).resolve().parent
        for destination in [Path(args.out).resolve(), Path(args.work).resolve()]:
            if destination == input_root or destination.is_relative_to(input_root):
                parser.error('Work/output cannot be inside the immutable input directory')
    start = time.perf_counter()
    code = 0
    try:
        if args.command == 'probe':
            dump(Path(args.out) / 'probe.json', probe())
        else:
            code = main(args)
    except Exception as exc:
        out = Path(args.out)
        try:
            case = read(args.case)
        except Exception:
            case = {}
        result = skeleton(case)
        result.update(case_status='failed', errors=[{'type': type(exc).__name__, 'message': str(exc)}])
        result['parse']['status'] = 'failed'
        result['artifact'] = {n: {'sha256': sha(out / n)} for n in ['figure.svg', 'figure.pdf', 'figure.png']
                              if (out / n).is_file()}
        try:
            write_result(out, result, case, {})
        except Exception:
            dump(out / 'result.json', result)
            dump(out / 'diagnostics.json', result)
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        code = 2
    elapsed = time.perf_counter() - start
    out = Path(args.out)
    history_path = out / 'run_history.json'
    history = read(history_path) if history_path.exists() else []
    history.append({'utc': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'argv': sys.argv,
                    'seconds': elapsed, 'exit_code': code})
    dump(history_path, history)
    print(json.dumps({'command': args.command, 'seconds': round(elapsed, 3), 'exit_code': code}))
    raise SystemExit(code)
