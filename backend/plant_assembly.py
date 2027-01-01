"""Published assemblies: an equipment that is several certified units joined in a recorded way (`rage.published-assembly` v1).

One folder `published-assemblies/<id>/<version>/` holds `assembly.json`: the units by identity, version and fingerprint, the data that a
person gives with their ranges, the known limits, and a certificate with the tests of the whole assembly. It holds no equation: those are
in its units. An assembly is certified only while every one of its units is. `tools/templates/publish_assembly.py` writes it.

The reader gives it the same fields as a published unit, so that a plant chooses among both in the same way.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from core.modelo import published_templates as library

FORMAT = 'rage.published-assembly'
DOCUMENT = 'assembly.json'
CONTENT = ('id', 'templateVersion', 'unit', 'title', 'summary', 'pieces', 'components', 'packages', 'parameters', 'feeds', 'limits')
_state = {'folder': None}


class AssemblyError(ValueError):
    pass


def directory():
    return _state['folder'] or Path(library.directory()).parent / 'published-assemblies'


def configure(folder=None):
    """Read another folder, for example that of a publication under test."""
    _state['folder'] = Path(folder) if folder else None


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def fingerprint(value):
    return _digest({key: value[key] for key in CONTENT})


def text(value):
    return (json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False, allow_nan=False) + '\n').encode()


def seal(content, *, date, tests, review):
    """The document of a publication with its certificate."""
    certificate = {'date': date, 'fingerprint': fingerprint(content), 'tests': tests, 'review': review}
    return {**{key: content[key] for key in CONTENT}, 'format': FORMAT, 'version': 1, 'certificate': {**certificate, 'signature': _digest(certificate)}}


def load(identity, version):
    """One certified assembly with its units in `units`. It raises when a file changed or one of its units is not certified."""
    path = directory() / identity / version / DOCUMENT
    name = f'{identity} version {version}'
    try:
        value = json.loads(path.read_bytes())
        certificate = dict(value['certificate'])
        intact = (value['format'], value['version'], value['id'], value['templateVersion']) == (FORMAT, 1, identity, version) \
            and certificate.pop('signature') == _digest(certificate) and certificate['fingerprint'] == fingerprint(value)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise AssemblyError(f'{name}: the file is missing or damaged.') from error
    if not intact:
        raise AssemblyError(f'{name}: the file is not the certified one.')
    units = {}
    for role, piece in value['pieces'].items():
        try:
            units[role] = library.load(piece['id'], piece['version'])
        except library.PublishedTemplateError as error:
            raise AssemblyError(f'{name}: one of its units cannot be used. {error}') from error
        if units[role]['certificate']['fingerprint'] != piece['fingerprint']:
            raise AssemblyError(f'{name}: its unit {piece["id"]} was published again with other content; publish the assembly again.')
    return {**deepcopy(value), 'units': units}


def published():
    """({(id, version): assembly}, {(id, version): reason of a refused one})."""
    found, refused = {}, {}
    base = directory()
    for path in sorted(base.glob('*/*/' + DOCUMENT)) if base.is_dir() else []:
        key = path.parent.parent.name, path.parent.name
        try:
            found[key] = load(*key)
        except AssemblyError as error:
            refused[key] = str(error)
    return found, refused
