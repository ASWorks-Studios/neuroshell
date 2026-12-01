
"""Build-only PE audit; pefile is never added to the shipped runtime."""
from pathlib import Path

from scripts.install_runtime import is_link, sha256

VC_RUNTIME_FILES = frozenset({
    'concrt140.dll', 'msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll',
    'msvcp140_atomic_wait.dll', 'msvcp140_codecvt_ids.dll', 'vccorlib140.dll',
    'vcruntime140.dll', 'vcruntime140_1.dll', 'vcruntime140_threads.dll',
})

# NumPy 2.4.3 cp312-win_amd64 wheel, loaded by its __init__ delvewheel patch.
# This is a distinct wheel-private binary, NOT a renamed installed MSVC redist.
NUMPY_VENDORED_VC_RUNTIME = {
    'msvcp140-a4c2229bdc2a2a630acdc095b4d86008.dll':
        'a4c2229bdc2a2a630acdc095b4d86008e5c3e3bc7773174354f3da4f5beb9cde',
}
NUMPY_SITE = Path('runtime/Lib/site-packages')


def resolve_numpy_vendored_runtime(root: Path, importer: Path, name: str) -> Path:
    relative = importer.relative_to(root)
    if (name not in NUMPY_VENDORED_VC_RUNTIME
            or not any(relative.is_relative_to(NUMPY_SITE / package)
                       for package in ('numpy', 'numpy.libs'))):
        raise ValueError(f'Unapproved wheel-private Visual C++ runtime {name} for {relative}')
    target = root / NUMPY_SITE / 'numpy.libs' / name
    for ancestor in (target, *target.parents):
        if is_link(ancestor):
            raise ValueError(f'Linked wheel-private Visual C++ runtime path: {ancestor}')
        if ancestor == root:
            break
    if not target.is_file() or not target.resolve().is_relative_to(root.resolve()):
        raise ValueError(f'Missing/escaped wheel-private Visual C++ runtime {name}')
    matches = [p for p in root.rglob('*') if p.name.casefold() == name.casefold()]
    if matches != [target]:
        raise ValueError(f'Ambiguous wheel-private Visual C++ runtime {name}')
    if sha256(target) != NUMPY_VENDORED_VC_RUNTIME[name]:
        raise ValueError(f'Unpinned wheel-private Visual C++ runtime {name}')
    return target


def is_vc_runtime(name: str) -> bool:
    return name.startswith(('msvcp', 'vcruntime', 'concrt', 'vccorlib')) and name.endswith('.dll')


def audit_pe_runtime_imports(root: Path) -> dict[str, list[str]]:
    try:
        import pefile
    except ImportError as exc:
        raise ValueError('Build-time pefile is required for native dependency audit') from exc
    audit = {}
    for path in sorted(root.rglob('*')):
        if path.suffix.lower() not in {'.exe', '.dll', '.pyd'} or not path.is_file():
            continue
        if is_link(path):
            raise ValueError(f'Linked native payload: {path}')
        relative = path.relative_to(root)
        application = root / 'runtime' if relative.parts[0] == 'runtime' else root
        try:
            pe = pefile.PE(str(path), fast_load=True)
            try:
                if pe.FILE_HEADER.Machine != 0x8664:
                    raise ValueError(f'Non-x64 native payload: {relative}')
                pe.parse_data_directories(directories=[
                    pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_IMPORT'],
                    pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT']])
                entries = list(getattr(pe, 'DIRECTORY_ENTRY_IMPORT', []))
                entries += list(getattr(pe, 'DIRECTORY_ENTRY_DELAY_IMPORT', []))
                imports = sorted({entry.dll.decode('ascii').lower() for entry in entries})
            finally:
                pe.close()
        except (pefile.PEFormatError, UnicodeDecodeError) as exc:
            raise ValueError(f'Invalid native payload: {relative}') from exc
        audit[relative.as_posix()] = imports
        for name in imports:
            if not is_vc_runtime(name):
                continue
            if name in NUMPY_VENDORED_VC_RUNTIME:
                resolve_numpy_vendored_runtime(root, path, name)
                continue
            target = application / name
            if name not in VC_RUNTIME_FILES or is_link(target) or not target.is_file():
                raise ValueError(f'Missing app-local Visual C++ runtime {name} for {relative}')
            reference = root / name
            if sha256(target) != sha256(reference):
                raise ValueError(f'Inconsistent app-local Visual C++ runtime {name}')
    return audit

