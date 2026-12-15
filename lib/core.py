"""Input isolation, evidence, contracts and safe SVG parsing for port-route.

Independently implemented. No natural-language extraction happens here; the
native Agent writes the IR. These helpers only isolate inputs, verify evidence
locators, interpret output contracts and parse SVGs safely.
"""
import hashlib
import importlib
import json
import math
import re
import shutil
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

SVG_NS = 'http://www.w3.org/2000/svg'


def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n',
                    encoding='utf-8', newline='\n')
    temp.replace(path)


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def inside(root, relative):
    root = Path(root).resolve()
    candidate = Path(relative)
    if candidate.is_absolute() or '..' in candidate.parts or ':' in str(relative) or '\\' in str(relative):
        raise ValueError('Only relative, input-contained paths allowed: ' + str(relative))
    path = (root / candidate).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Path escapes input root')
    parts = candidate.parts
    for i in range(1, len(parts) + 1):
        if (root / Path(*parts[:i])).is_symlink():
            raise ValueError('Input symlink forbidden')
    return path


def check(name, ok, detail=''):
    return {'check': name, 'result': 'not_checked' if ok is None else 'pass' if ok else 'fail',
            'detail': detail}


def probe():
    result = {'python': sys.version, 'platform': sys.platform, 'modules': {}, 'commands': {}}
    for name in ['PIL', 'fontTools', 'matplotlib', 'cairosvg', 'fitz', 'pdfplumber', 'pypdf',
                 'defusedxml', 'jsonschema']:
        try:
            mod = importlib.import_module(name)
            result['modules'][name] = {'available': True,
                                       'version': str(getattr(mod, '__version__', 'unknown'))}
        except Exception as exc:
            result['modules'][name] = {'available': False, 'error': str(exc)}
    for name in ['dot', 'inkscape', 'rsvg-convert', 'pdftotext', 'pdftoppm', 'pdfinfo',
                 'pdffonts', 'fc-list']:
        exe = shutil.which(name)
        entry = {'path': exe}
        if exe:
            try:
                flag = '-V' if name in {'dot', 'fc-list'} else ('-v' if name.startswith('pdf') else '--version')
                p = subprocess.run([exe, flag], capture_output=True, text=True, timeout=10,
                                   errors='replace')
                entry.update(returncode=p.returncode, version=(p.stdout + p.stderr)[:1000])
            except Exception as exc:
                entry['error'] = str(exc)
        result['commands'][name] = entry
    return result


def safe_svg(path):
    data = Path(path).read_bytes()
    if re.search(br'<!DOCTYPE|<!ENTITY|<\?xml-stylesheet', data, re.I):
        raise ValueError('External XML declarations/stylesheets forbidden')
    root = ET.fromstring(data)
    if root.tag.rsplit('}', 1)[-1] != 'svg':
        raise ValueError('Not an SVG root')
    ids = []
    for node in root.iter():
        tag = node.tag.rsplit('}', 1)[-1]
        if tag in {'script', 'foreignObject', 'image', 'animate', 'set'}:
            raise ValueError('Unsupported active or embedded SVG element: ' + tag)
        if node.get('id'):
            ids.append(node.get('id'))
        for key, value in node.attrib.items():
            key = key.rsplit('}', 1)[-1]
            if key.lower().startswith('on') or (key == 'href' and not value.startswith('#')):
                raise ValueError('External/active SVG attribute forbidden')
            for target in re.findall(r'url\s*\((.*?)\)', value, re.I):
                if not target.strip(' \"\'').startswith('#'):
                    raise ValueError('External SVG URL forbidden')
        if tag == 'style' and re.search(r'@import|url\s*\(', node.text or '', re.I):
            raise ValueError('SVG stylesheet resources forbidden')
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate SVG IDs')
    return root


def load_case(case_path):
    case_path = Path(case_path).resolve()
    case = read(case_path)
    if not isinstance(case, dict):
        raise ValueError('case.json must be an object')
    root = case_path.parent
    task = inside(root, case.get('task_file', 'task.md'))
    return case, root, task.read_text(encoding='utf-8-sig')


def contract_schema(contract):
    """Interpret supported contracts without treating schema metadata as output fields."""
    types = {'string', 'object', 'array', 'number', 'integer', 'boolean', 'null'}

    def spec(value):
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            prefix = value.split(':', 1)[0].strip().lower()
            return {'type': prefix} if prefix in types else (
                {'type': 'string'} if prefix.startswith('path') else {})
        raise ValueError('Unsupported field descriptor')

    if isinstance(contract, dict) and 'properties' in contract:
        if not isinstance(contract['properties'], dict):
            raise ValueError('properties must be an object')
        return {**contract, 'type': 'object'}
    if isinstance(contract, dict) and 'fields' in contract and len(contract) == 1:
        return contract_schema(contract['fields'])
    if isinstance(contract, list):
        props, required = {}, []
        for item in contract:
            if isinstance(item, str):
                props[item] = {}
                required.append(item)
            elif isinstance(item, dict) and isinstance(item.get('name'), str):
                if not isinstance(item.get('required', True), bool):
                    raise ValueError('Field-list required must be boolean')
                props[item['name']] = {k: v for k, v in item.items() if k not in {'name', 'required'}}
                if item.get('required', True):
                    required.append(item['name'])
            else:
                raise ValueError('Unsupported contract field list')
        return {'type': 'object', 'properties': props, 'required': required}
    if isinstance(contract, dict):
        props, required = {}, []
        for key, descriptor in contract.items():
            field = dict(spec(descriptor))
            optional = isinstance(field.get('required'), bool) and not field['required']
            if isinstance(field.get('required'), bool):
                field.pop('required')
            props[key] = field
            if not optional:
                required.append(key)
        return {'type': 'object', 'properties': props, 'required': required}
    raise ValueError('Missing/unsupported output_contract')


def contract_errors(schema, result):
    def schemas(value, path='$'):
        yield value, path
        if not isinstance(value, dict):
            return
        for key in {'properties', 'patternProperties', '$defs', 'definitions', 'dependentSchemas'}:
            if isinstance(value.get(key), dict):
                for name, child in value[key].items():
                    yield from schemas(child, path + '.' + key + '.' + name)
        for key in {'additionalProperties', 'unevaluatedProperties', 'additionalItems',
                    'unevaluatedItems', 'items', 'contains', 'propertyNames', 'if', 'then',
                    'else', 'not', 'contentSchema'}:
            if isinstance(value.get(key), (dict, bool)):
                yield from schemas(value[key], path + '.' + key)
            elif key == 'items' and isinstance(value.get(key), list):
                for i, child in enumerate(value[key]):
                    yield from schemas(child, path + '.items[' + str(i) + ']')
        for key in {'allOf', 'anyOf', 'oneOf', 'prefixItems'}:
            if isinstance(value.get(key), list):
                for i, child in enumerate(value[key]):
                    yield from schemas(child, path + '.' + key + '[' + str(i) + ']')
        if isinstance(value.get('dependencies'), dict):
            for key, child in value['dependencies'].items():
                if isinstance(child, (dict, bool)):
                    yield from schemas(child, path + '.dependencies.' + key)

    forbidden = [path + ': external or invalid schema references are not resolved'
                 for s, path in schemas(schema) if isinstance(s, dict)
                 for key, value in s.items() if key in {'$ref', '$dynamicRef', '$recursiveRef'}
                 and (not isinstance(value, str) or not value.startswith('#'))]
    if forbidden:
        return forbidden
    try:
        import jsonschema
        validator_class = jsonschema.validators.validator_for(schema)
        if validator_class is None:
            return ['Unknown JSON Schema dialect: ' + str(schema.get('$schema'))]
        validator_class.check_schema(schema)
        formats = jsonschema.FormatChecker()
        errors = [path + ': unsupported format check ' + s['format'] for s, path in schemas(schema)
                  if isinstance(s, dict) and isinstance(s.get('format'), str)
                  and s['format'] not in formats.checkers]
        errors.extend(str(e.json_path) + ': ' + e.message
                      for e in validator_class(schema, format_checker=formats).iter_errors(result))
        return errors
    except ImportError:
        return ['Full schema validator unavailable; cannot verify output contract']
    except Exception as exc:
        return ['Invalid or unsupported contract schema: ' + str(exc)]


def index_inputs(case, root, work):
    """Extract real text and locators; scanned pages remain explicitly unextracted."""
    paths = []

    def visit(value, key=''):
        if isinstance(value, dict):
            for k, v in value.items():
                if k != 'output_contract':
                    visit(v, k)
        elif isinstance(value, list):
            for v in value:
                visit(v, key)
        elif isinstance(value, str) and key in {'path', 'file', 'source_file', 'task_file'}:
            paths.append(value)

    visit(case)
    if 'task.md' not in paths and (root / 'task.md').is_file():
        paths.append('task.md')
    entries = []
    for rel in dict.fromkeys(paths):
        entry = {'path': rel, 'status': 'unread'}
        try:
            path = inside(root, rel)
            entry.update(sha256=sha(path), size_bytes=path.stat().st_size)
            if path.suffix.lower() in {'.txt', '.md', '.csv', '.json'}:
                entry['lines'] = [{'line': i, 'text': s} for i, s in
                                  enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1)]
                entry['status'] = 'text_extracted'
            elif path.suffix.lower() == '.svg':
                xml = safe_svg(path)
                entry['elements'] = [
                    {'id': e.get('id'), 'tag': e.tag.rsplit('}', 1)[-1], 'attributes': e.attrib,
                     'text': ''.join(e.itertext()) if e.tag.rsplit('}', 1)[-1] in {'text', 'tspan'} else ''}
                    for e in xml.iter() if e.get('id')]
                entry['status'] = 'svg_indexed'
            elif path.suffix.lower() == '.pdf':
                exe = shutil.which('pdftotext')
                if exe:
                    p = subprocess.run([exe, '-layout', str(path), '-'], capture_output=True,
                                       timeout=45)
                    if p.returncode:
                        raise ValueError(p.stderr.decode(errors='replace'))
                    entry['pages'] = [{'page': i, 'text': s} for i, s in
                                      enumerate(p.stdout.decode('utf-8', errors='replace').split('\f'), 1)
                                      if s.strip()]
                    entry['status'] = ('text_extracted_requires_page_review' if entry['pages']
                                       else 'needs_ocr_and_visual_review')
                else:
                    entry['status'] = 'needs_agent_pdf_tool'
            else:
                entry['status'] = 'needs_native_or_visual_reader'
        except Exception as exc:
            entry.update(status='failed', error=str(exc))
        entries.append(entry)
    dump(Path(work) / 'materials.json', entries)
    return entries


def norm(value):
    return ' '.join(unicodedata.normalize('NFC', str(value)).split())


def canonical(node, allowed=None):
    allowed = allowed or {}
    attrs = dict(node.attrib)
    text = node.text or ''
    if not text.strip() and node.tag.rsplit('}', 1)[-1] not in {'text', 'tspan'}:
        text = ''
    for field in allowed.get(node.get('id'), []):
        if field == 'text':
            text = '[allowed]'
        elif field in attrs:
            attrs[field] = '[allowed]'
    tail = node.tail if (node.tail or '').strip() else ''
    return (node.tag, tuple(sorted(attrs.items())), text, tail,
            tuple(canonical(c, allowed) for c in node))
