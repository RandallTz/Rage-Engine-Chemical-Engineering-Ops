"""Compiled templates on disk: a local cache and, in the same format, read-only files shipped with the application.

One file holds one compiled result (`compiled_template` lists the kinds): the certified replay of a
template, or its lowered plan. A new process that finds them replays and lowers nothing.

File: one JSON header line and one JSON body line, UTF-8, deterministic bytes. The header names the
format and version, the code, SymPy and mpmath versions, the SymPy flags, the content signature and
the dimensions of the template (components, packages, phase policy, stage count, mode), and pins the
body by its SHA-256. The file name is the SHA-256 of the header without the body digest. There is no
path, date, user or machine datum in it.

Reading is strict and fails closed: any difference, damage or unknown construction means "not
there", and the template is replayed and certified again. Nothing is unpickled or evaluated.
A digest detects damage, not forgery; `compiled_template.load_replay` therefore also recomputes the
signatures of each replay. Shipped files deserve the trust of the application folder.

The store is off until the application calls `configure` (or RAGE_TEMPLATE_STORE names a folder;
`off` disables it). Deleting the folder is always safe.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pkgutil
from threading import RLock
import time
import types
from uuid import uuid4

import sympy as sp

FORMAT = 'rage.compiled-template'
VERSION = 1
SUFFIX = '.template.json'
MAX_FILE = 64 * 2**20
LIMIT_FILES = 128
LIMIT_BYTES = 256 * 2**20

_loaded = time.time()
_lock = RLock()
_state = {'cache': None, 'shipped': [], 'code': None, 'configured': False}
_counts = {'hits': 0, 'shippedHits': 0, 'misses': 0, 'ignored': 0, 'unencodable': 0, 'written': 0, 'removed': 0}


def default_directory():
    base = os.environ.get('LOCALAPPDATA') or os.environ.get('XDG_CACHE_HOME') or str(Path.home() / '.cache')
    return Path(base) / 'SimuladorDR' / 'compiled-templates'


def shipped_directory():
    """Beside the `core` package, in the repository and in the packaged application."""
    return Path(__file__).resolve().parents[2] / 'compiled-templates'


def configure(cache=None, shipped=None):
    """Turn the store on. `cache=False` leaves only the shipped files, which are never written."""
    setting = os.environ.get('RAGE_TEMPLATE_STORE')
    with _lock:
        _state['configured'] = setting != 'off'
        _state['cache'] = None if cache is False else Path(cache or setting or default_directory())
        _state['shipped'] = [Path(p) for p in ([shipped_directory()] if shipped is None else shipped)]


def disable():
    with _lock:
        _state.update(cache=None, shipped=[], configured=False)


def enabled():
    from core.mathematics.preparation import enabled as cached
    return _state['configured'] and cached()


def evidence():
    with _lock:
        return {'version': 1, 'enabled': _state['configured'], **_counts}


# --- code version --------------------------------------------------------------------------------

def _digest_code(code, digest):
    """Bytecode, constants and names; never file names or line numbers, so the packaged application agrees."""
    def constant(value):
        if isinstance(value, types.CodeType):
            inner = hashlib.sha256()
            _digest_code(value, inner)
            return 'code:' + inner.hexdigest()
        if isinstance(value, tuple):
            return '(' + ','.join(map(constant, value)) + ')'
        if isinstance(value, frozenset):
            return '{' + ','.join(sorted(map(constant, value))) + '}'
        return type(value).__name__ + ':' + repr(value)
    digest.update(repr((code.co_name, code.co_flags, code.co_argcount, code.co_posonlyargcount, code.co_kwonlyargcount,
                        code.co_names, code.co_varnames, code.co_freevars, code.co_cellvars)).encode())
    digest.update(code.co_code)
    digest.update(code.co_exceptiontable)
    digest.update(constant(code.co_consts).encode('utf-8', 'surrogatepass'))


def _modules(package):
    yield package
    specification = importlib.util.find_spec(package)
    for item in sorted(pkgutil.iter_modules(specification.submodule_search_locations), key=lambda item: item.name):
        name = package + '.' + item.name
        if item.ispkg:
            yield from _modules(name)
        else:
            yield name


def _compute_code():
    digest = hashlib.sha256()
    files = {}
    for name in _modules('core'):
        specification = importlib.util.find_spec(name)
        code = specification.loader.get_code(name)
        if code is None:
            raise ImportError('No code object for ' + name)
        digest.update(name.encode() + b'\0')
        _digest_code(code, digest)
        if specification.origin and specification.origin.endswith('.py') and os.path.exists(specification.origin):
            stat = os.stat(specification.origin)
            files[specification.origin] = (stat.st_mtime_ns, stat.st_size)
    return digest.hexdigest(), files


def code_version():
    """Digest of every module of `core`, or None when the running code may differ from the files.

    A development server keeps running old code after a file is edited. Its results must not be
    stored under the version of the new files, so an edit during the process turns the store off.
    """
    with _lock:
        if _state['code'] is None:
            try:
                _state['code'] = _compute_code()
            except (ImportError, OSError, AttributeError, SyntaxError):
                _state['code'] = (None, {})
        version, files = _state['code']
    for path, (modified, size) in files.items():
        try:
            stat = os.stat(path)
        except OSError:
            return None
        if (stat.st_mtime_ns, stat.st_size) != (modified, size) or modified/1e9 > _loaded:
            return None
    return version


# --- files ---------------------------------------------------------------------------------------

def text(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def header(content, dimensions):
    """Everything that decides whether a stored template may be reused, or None when it must not be."""
    from core.mathematics.preparation import symbolic_context
    if not _state['configured']:
        return None
    assumptions, evaluate, distribute, exp_is_pow = symbolic_context()
    version = code_version()
    if version is None or assumptions:
        return None   # recorded files hold results of the plain context only
    import mpmath
    return {'format': FORMAT, 'version': VERSION, 'codeVersion': version,
            'sympyVersion': sp.__version__, 'mpmathVersion': mpmath.__version__,
            'sympyFlags': {'evaluate': bool(evaluate), 'distribute': bool(distribute), 'expIsPow': bool(exp_is_pow)},
            'contentSignature': content, 'dimensions': dimensions}


def name_of(head):
    return hashlib.sha256(text(head).encode()).hexdigest()


def read(head):
    """The verified body of one entry, or None. Shipped files come first."""
    name = name_of(head) + SUFFIX
    with _lock:
        places = [(p, True) for p in _state['shipped']] + ([(_state['cache'], False)] if _state['cache'] else [])
    for directory, shipped in places:
        path = directory / name
        try:
            if path.stat().st_size > MAX_FILE:
                raise ValueError('Oversized entry.')
            first, _, body = path.read_bytes().partition(b'\n')
            body = body.rstrip(b'\n')
            if json.loads(first) != {**head, 'bodyDigest': hashlib.sha256(body).hexdigest()}:
                raise ValueError('The header does not describe this entry.')
            value = json.loads(body)
        except FileNotFoundError:
            continue
        except (OSError, ValueError, RecursionError):
            count('ignored')
            continue
        count('shippedHits' if shipped else 'hits')
        if not shipped:
            try:
                os.utime(path)   # least recently used entries leave first
            except OSError:
                pass
        return value
    count('misses')
    return None


def count(key):
    with _lock:
        _counts[key] += 1


def write(head, body, directory=None):
    """Atomic: a reader sees the complete file or none. Any failure only means that nothing is kept."""
    directory = Path(directory) if directory else _state['cache']
    if directory is None:
        return None
    payload = text(body).encode()
    first = text({**head, 'bodyDigest': hashlib.sha256(payload).hexdigest()}).encode()
    data = first + b'\n' + payload + b'\n'
    if len(data) > MAX_FILE:
        return None
    path = directory / (name_of(head) + SUFFIX)
    temporary = directory / f'.{os.getpid()}-{uuid4().hex}.tmp'
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with open(temporary, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except OSError:   # full or read-only disk, or another process is reading the same entry
        try:
            temporary.unlink()
        except OSError:
            pass
        return None
    count('written')
    _trim(directory)
    return path


def _trim(directory):
    entries = []
    for path in directory.glob('*' + SUFFIX):
        try:
            stat = path.stat()
            entries.append((stat.st_mtime_ns, stat.st_size, path))
        except OSError:
            pass
    entries.sort(key=lambda row: row[0], reverse=True)
    total = 0
    for index, (_, size, path) in enumerate(entries):
        total += size
        if index and (index >= LIMIT_FILES or total > LIMIT_BYTES):
            try:
                path.unlink()
                count('removed')
            except OSError:
                pass
    for path in directory.glob('.*.tmp'):   # left by a process that was stopped while writing
        try:
            if time.time() - path.stat().st_mtime > 3600:
                path.unlink()
        except OSError:
            pass
