"""Published templates: units that the Engine deduced, tested and lowered once, ready to be given data.

A publication is one folder, `published-templates/<id>/<version>/`, with three files:

- `template.json` (`rage.published-template` v1): the common-model document with its complete recorded
  deduction, and what a user of the unit needs: ports, parameters with their ranges, feed
  compositions, assumptions, packages, phase sets, initialization, tests and the certificate.
- `replay.json.gz`: the certified replay of that deduction (`compiled_template`, kind `replay`).
- `equations.json.gz`: its lowered equations, that is, the answers to every symbolic question of the
  lowering (`template_lowering.TemplatePlan.answers`). They hold no declared number.

Loading runs no deduction and solves no equation symbolically. It is strict: a file that differs by
one byte from what the certificate names is `changed`; a certificate made by another version of
`core`, SymPy, mpmath or a numerical or property library is `outdated`, and so is one made by another
minor version of Python, because the version of `core` is a digest of its compiled code. Both are refused, never
repaired here: `tools/templates/publish.py` publishes again. A certificate detects damage and
staleness, not forgery: whoever can write the folder can also write a certificate.

A flowsheet embeds the document, as before. The pin `procedencia.publishedTemplate` (id, version and
fingerprint) says that it is a published one; `admit` then checks that it still is, that every value
is inside its published range, and puts the stored results where the compiler looks for them. The
compiler itself is the shared one, and its complete numerical admission runs for every data set.
`admit` sees declared values only. A value that arrives through a connection is compared with the
published range after the solve, and a notice is put beside the result (`core/compilador/result_notices.py`).
Only a flowsheet is checked: a document opened as a single model keeps its pin unchecked, edited or not.
"""
from copy import deepcopy
import gzip
import hashlib
from importlib import import_module
import io
import json
from pathlib import Path
import re
from threading import RLock
import zlib

from core.mathematics.expression_codec import unpack
from core.mathematics.preparation import reuse_allowed, symbolic_context
from . import compiled_template, preparation_cache, template_store
from .flowsheet import FlowsheetError, digest

FORMAT = 'rage.published-template'
LIST_FORMAT = 'rage.published-template-list'
VERSION = 1
DOCUMENT = 'template.json'
PARTS = {'replay': 'replay.json.gz', 'equations': 'equations.json.gz'}
IDENTITY = re.compile(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*')
RELEASE = re.compile(r'[1-9][0-9]*')
MAX_PART = 64 * 2**20

CONTENT = ('id', 'templateVersion', 'unit', 'title', 'summary', 'model', 'components', 'packages', 'phaseSets', 'modes',
           'ports', 'parameters', 'feeds', 'fixedData', 'assumptions', 'initialization', 'limits')
CERTIFICATE = ('date', 'fingerprint', 'deductionSignature', 'environment', 'files', 'tests', 'review')

_lock = RLock()
_loaded = {}      # (folder, id, version) -> (file digests, value, parts)
_settings = {'directory': None}


class PublishedTemplateError(FlowsheetError):
    """Located refusal; `status` is what the list shows for the unit."""
    def __init__(self, code, path, message, status='changed'):
        super().__init__('published_template_' + code, path, message)
        self.status = status


def directory():
    """Beside the `core` package, in the repository and in the packaged application."""
    return _settings['directory'] or Path(__file__).resolve().parents[2] / 'published-templates'


def configure(folder=None):
    """Use another folder of publications (tests); None returns to the installed one."""
    with _lock:
        _settings['directory'] = None if folder is None else Path(folder)
        _loaded.clear()


# --- writing and strict reading ------------------------------------------------------------------

def text(value):
    """The one accepted spelling of `template.json`, so that any edit of the file is visible."""
    return (json.dumps(value, sort_keys=True, indent=1, ensure_ascii=False, allow_nan=False) + '\n').encode('utf-8')


def compress(body):
    """Deterministic bytes: no name and no date in the gzip header."""
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode='wb', compresslevel=9, mtime=0, filename='') as stream:
        stream.write(template_store.text(body).encode())
    return buffer.getvalue()


def environment():
    """What the stored results depend on besides the document, or None when the running code cannot be identified."""
    import mpmath
    import sympy
    code = template_store.code_version()
    if code is None:
        return None
    return {'codeVersion': code, 'sympy': sympy.__version__, 'mpmath': mpmath.__version__,
            **{name: import_module(name).__version__ for name in compiled_template._LIBRARIES}}


def fingerprint(value):
    """Identity of the published content: everything except the certificate and the pin that repeats this value."""
    content = {key: value[key] for key in CONTENT}
    content['model'] = _unpinned(value['model'])
    return digest(content)


def _unpinned(model):
    return {**model, 'procedencia': {k: v for k, v in model['procedencia'].items() if k != 'publishedTemplate'}}


def pin(value):
    return {'id': value['id'], 'version': value['templateVersion'], 'fingerprint': fingerprint(value)}


def seal(value, parts, *, date, tests, review):
    """The pinned document with its certificate, and the bytes of every file of the publication."""
    value = deepcopy(value)
    value['model'] = {**_unpinned(value['model'])}
    value['model']['procedencia']['publishedTemplate'] = pin(value)
    files = {PARTS[name]: body if isinstance(body, bytes) else compress(body) for name, body in parts.items()}
    certificate = {'date': date, 'fingerprint': fingerprint(value),
                   'deductionSignature': value['model']['motores']['derivedExecution']['sourceSignature'],
                   'environment': environment(), 'tests': tests, 'review': review,
                   'files': {name: {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)} for name, data in files.items()}}
    if certificate['environment'] is None:
        raise PublishedTemplateError('unidentified_code', 'certificate.environment',
                                     'A source file of core changed while this process ran; publish from a new process.')
    value.update(format=FORMAT, version=VERSION, certificate={**certificate, 'signature': digest(certificate)})
    check(value)
    return value, {DOCUMENT: text(value), **files}


def check(value):
    """Structure, coverage of the data and agreement of the certificate with the content."""
    def bad(path, message):
        raise PublishedTemplateError('changed', path, message)
    if not isinstance(value, dict) or set(value) != {'format', 'version', 'certificate', *CONTENT}:
        bad('template', 'Unknown or missing fields.')
    if value['format'] != FORMAT or type(value['version']) is not int or value['version'] != VERSION:
        bad('template.version', 'Expected ' + FORMAT + ' version 1.')
    certificate = value['certificate']
    if not isinstance(certificate, dict) or set(certificate) != {*CERTIFICATE, 'signature'}:
        bad('certificate', 'Unknown or missing fields.')
    if certificate['signature'] != digest({k: v for k, v in certificate.items() if k != 'signature'}):
        bad('certificate.signature', 'The certificate was edited after it was issued.')
    if certificate['fingerprint'] != fingerprint(value):
        bad('certificate.fingerprint', 'The content is not the certified one.')
    if set(certificate['files']) != set(PARTS.values()):
        bad('certificate.files', 'The certificate does not name the stored results.')
    model, record = value['model'], value['model'].get('template') or {}
    if model['procedencia'].get('publishedTemplate') != pin(value):
        bad('model.procedencia.publishedTemplate', 'The document does not carry its own identity.')
    if (record.get('id'), record.get('templateVersion')) != (value['id'], value['templateVersion']):
        bad('model.template', 'The recorded template has another id or version.')
    if model['motores']['derivedExecution']['sourceSignature'] != certificate['deductionSignature']:
        bad('certificate.deductionSignature', 'The certificate belongs to another deduction.')
    if [p['id'] for p in value['ports']] != [p['id'] for p in record['ports']]:
        bad('ports', 'The ports are not those of the recorded template.')
    # Every number of the document is either a parameter with a range or fixed with a reason.
    named = [row['id'] for row in value['parameters']] + [row['id'] for row in value['fixedData']]
    if sorted(named) != sorted(model['datos']):
        bad('parameters', 'Each datum of the document is published once, as a parameter or as a fixed value.')
    for row in value['parameters']:
        declared = model['datos'][row['id']]['declaracion']
        if row['unit'] != declared['unidad'] or float(declared['texto']) != row['default'] or not row['minimum'] <= row['default'] <= row['maximum']:
            bad('parameters.' + row['id'], 'The default is not the declared value, in its unit and inside its range.')
    streams = {s['id']: s for s in model['corrientes']}
    for row in value['feeds']:
        port = next((p for p in record['ports'] if p['id'] == row['port']), None)
        composition = streams[port['boundary']['id']]['estadoExterior']['composicion'] if port else None
        if (composition is None or composition['base'] != row['basis'] or composition['fracciones'] != row['default']
                or any(set(row[end]) != set(row['default']) for end in ('minimum', 'maximum'))
                or any(not 0 <= row['minimum'][key] <= part <= row['maximum'][key] <= 1 for key, part in row['default'].items())):
            bad('feeds.' + str(row['port']), 'The default composition is not the declared one, inside its range.')
    return value


def _folder(identity, version):
    if not isinstance(identity, str) or not IDENTITY.fullmatch(identity) or not isinstance(version, str) or not RELEASE.fullmatch(version):
        raise PublishedTemplateError('unknown', 'publishedTemplate', 'There is no such published template.', 'unknown')
    path = directory() / identity / version
    if not (path / DOCUMENT).is_file():
        raise PublishedTemplateError('unknown', 'publishedTemplate', f'There is no published template {identity} version {version}.', 'unknown')
    return path


def _read(identity, version):
    """The verified document and stored results of one publication, whatever their age."""
    folder = _folder(identity, version)
    try:
        data = {name: (folder / name).read_bytes() for name in (DOCUMENT, *PARTS.values())}
    except OSError as error:
        raise PublishedTemplateError('changed', f'{identity}/{version}', 'A file of the publication is missing or unreadable.') from error
    digests = {name: hashlib.sha256(body).hexdigest() for name, body in data.items()}
    key = (str(folder), identity, version)
    with _lock:
        if key in _loaded and _loaded[key][0] == digests:
            return _loaded[key][1:]
    try:
        value = json.loads(data[DOCUMENT])
        if text(value) != data[DOCUMENT]:
            raise PublishedTemplateError('changed', DOCUMENT, 'The file is not written as it was published.')
        check(value)
    except PublishedTemplateError as error:
        error.args = (f'{identity} version {version}: ' + str(error),)
        raise
    except (ValueError, KeyError, TypeError, AttributeError, StopIteration, RecursionError) as error:
        raise PublishedTemplateError('changed', DOCUMENT, f'{identity} version {version}: the document is damaged.') from error
    if (value['id'], value['templateVersion']) != (identity, version):
        raise PublishedTemplateError('changed', DOCUMENT, f'{identity} version {version}: the folder holds another template.')
    for name, row in value['certificate']['files'].items():
        if row != {'sha256': digests[name], 'bytes': len(data[name])}:
            raise PublishedTemplateError('changed', name, f'{identity} version {version}: this file is not the certified one.')
    parts = {name: data[file] for name, file in PARTS.items()}
    with _lock:
        _loaded[key] = (digests, value, parts)
    return value, parts


def _current(value):
    now, then = environment(), value['certificate']['environment']
    if now is None:
        raise PublishedTemplateError('outdated', 'certificate.environment', 'The code changed while this process ran; restart it.', 'outdated')
    if now != then:
        names = {'codeVersion': 'the Engine code'}
        changed = ', '.join(names.get(k, k) for k in sorted({*now, *then}) if now.get(k) != then.get(k))
        raise PublishedTemplateError('outdated', 'certificate.environment',
                                     f'{value["id"]} version {value["templateVersion"]} was certified with another version of {changed}; publish it again.', 'outdated')


def load(identity, version):
    """One certified unit. It raises when a file changed or the certificate is outdated."""
    value, _ = _read(identity, version)
    _current(value)
    return deepcopy(value)


# --- use by the shared compiler --------------------------------------------------------------------

def _body(data):
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        body = stream.read(MAX_PART + 1)
    if len(body) > MAX_PART:
        raise ValueError('Oversized stored result.')
    return unpack(json.loads(body))


def install(identity, version):
    """Give the compiler the certified replay and the lowered equations. Nothing is deduced here."""
    from core.compilador.template_lowering import recall, recalled
    from .equation_workbench import SOURCE_REVISION
    value, parts = _read(identity, version)
    _current(value)
    model = value['model']
    if not reuse_allowed() or symbolic_context():
        return deepcopy(value)      # the uncached reference policy deduces everything; it accepts no stored result
    mark = value['certificate']['signature']
    definition = {k: v for k, v in model['motores']['equationWorkbench'].items() if k != 'edits'}
    full = {**definition, 'cursor': len(definition['operations'])}
    try:
        if any(preparation_cache.replay_identity(model, h, False, SOURCE_REVISION) is None for h in (full, definition)):
            if not compiled_template.install_replay(model, full, definition, SOURCE_REVISION, _body(parts['replay'])):
                raise ValueError('The stored deduction is not the one of the document.')
        if not recalled(mark):
            recall(_body(parts['equations']), mark)
    except (OSError, EOFError, zlib.error, ValueError, ArithmeticError, NotImplementedError, KeyError, TypeError, IndexError,
            AttributeError, RecursionError) as error:
        raise PublishedTemplateError('changed', f'{identity}/{version}', f'{identity} version {version}: a stored result is unusable. {error}') from error
    return deepcopy(value)


def admit(model):
    """The templates of a flowsheet, with the installed document in place of each pinned one.

    The pinned document must equal the published one in every value; the installed copy is used so
    that a browser's spelling of a number (0 for 0.0) cannot look like another deduction.
    """
    record = model['flowsheet']
    templates = dict(record['templates'])
    for key, source in record['templates'].items():
        pinned = (source.get('procedencia') or {}).get('publishedTemplate')
        if pinned is None:
            continue
        path = 'flowsheet.templates.' + key
        if not isinstance(pinned, dict) or set(pinned) != {'id', 'version', 'fingerprint'}:
            raise PublishedTemplateError('changed', path + '.procedencia.publishedTemplate', 'Expected id, version and fingerprint.')
        try:
            value = install(pinned['id'], pinned['version'])
        except PublishedTemplateError as error:
            raise PublishedTemplateError(error.code.removeprefix('published_template_'), path, str(error), error.status) from error
        if pinned['fingerprint'] != value['certificate']['fingerprint'] or digest(source) != digest(value['model']):
            raise PublishedTemplateError('modified', path, f'This document is no longer {pinned["id"]} version {pinned["version"]}. '
                                         'Remove its published identity to use it as an uncertified variant.', 'modified')
        templates[key] = value['model']
        for i, row in enumerate(record['instances']):
            if row['template'] == key:
                check_data(value, row, f'flowsheet.instances[{i}]')
    return templates


def publications(model):
    """{template key: publication} of the pinned templates of a flowsheet that `admit` accepted."""
    pins = {key: (source.get('procedencia') or {}).get('publishedTemplate') for key, source in model['flowsheet']['templates'].items()}
    return {key: _read(pin['id'], pin['version'])[0] for key, pin in pins.items() if pin}


def check_data(value, instance, path):
    """The values of one instance against the published parameters, feeds and ranges."""
    parameters = {row['id']: row for row in value['parameters']}
    for key, declaration in instance['data'].items():
        row = parameters.get(key)
        where = f'{path}.data.{key}'
        if row is None:
            raise PublishedTemplateError('fixed_datum', where, 'This value is fixed in the published unit: '
                                         + next(r['reason'] for r in value['fixedData'] if r['id'] == key), 'data')
        number = float(declaration['texto'])
        if not row['minimum'] <= number <= row['maximum']:
            raise PublishedTemplateError('out_of_range', where, f'{row["name"]} is {number:g} {row["unit"]}; the published range is '
                                         f'{row["minimum"]:g} to {row["maximum"]:g} {row["unit"]}.', 'data')
    names = {row['id']: row['name'] for row in value['components']}
    feeds = {row['port']: row for row in value['feeds']}
    for port, fractions in instance.get('compositions', {}).items():
        row, where = feeds.get(port), f'{path}.compositions.{port}'
        if row is None:
            raise PublishedTemplateError('fixed_datum', where, 'The composition of this feed is fixed in the published unit.', 'data')
        for key, part in fractions.items():
            if not row['minimum'][key] <= part <= row['maximum'][key]:
                raise PublishedTemplateError('out_of_range', where, f'The fraction of {names[key]} is {part:g}; the published range is '
                                             f'{row["minimum"][key]:g} to {row["maximum"][key]:g}.', 'data')


# --- what a client reads -----------------------------------------------------------------------------

_SUMMARY = ('id', 'templateVersion', 'unit', 'title', 'summary', 'components', 'packages', 'phaseSets', 'modes', 'ports', 'parameters', 'feeds')


def list_published():
    """Every publication in the folder with its state. A refused one shows its reason and no content."""
    rows = []
    base = directory()
    for folder in sorted(base.iterdir()) if base.is_dir() else []:
        if not folder.is_dir() or not IDENTITY.fullmatch(folder.name):
            continue
        for release in sorted((p for p in folder.iterdir() if p.is_dir() and RELEASE.fullmatch(p.name)), key=lambda p: int(p.name)):
            row = {'id': folder.name, 'templateVersion': release.name}
            try:
                value = load(folder.name, release.name)
            except PublishedTemplateError as error:
                rows.append({**row, 'status': error.status, 'message': str(error)})
                continue
            rows.append({**{key: value[key] for key in _SUMMARY}, 'status': 'certified', 'fingerprint': value['certificate']['fingerprint'],
                         'review': value['certificate']['review']})
    return {'format': LIST_FORMAT, 'version': 1, 'templates': rows}
