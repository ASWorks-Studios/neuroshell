"""Archive only verified distributable files, preserving native executable modes."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.install_runtime import is_link, read_json, verify_bundle


def archive_bundle(root: Path, output: Path) -> Path:
    root, output = root.resolve(), output.absolute()
    if output.exists() or is_link(output):
        raise FileExistsError(f'Archive already exists: {output}')
    if output.is_relative_to(root):
        raise ValueError('Archive must be outside the input bundle')
    info = read_json(root / 'bundle-info.json')
    if info.get('self_contained') is True:
        from scripts.build_windows_bundle import verify_windows_bundle
        inventory = verify_windows_bundle(root)
    else:
        inventory = verify_bundle(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.archive-', dir=output.parent) as temporary:
        candidate = Path(temporary) / 'bundle.zip'
        with zipfile.ZipFile(candidate, 'w', zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            for name, expected in sorted(inventory.items()):
                info = zipfile.ZipInfo.from_file(root / name, arcname=name)
                info.compress_type = zipfile.ZIP_DEFLATED
                digest = hashlib.sha256()
                with (root / name).open('rb') as source, archive.open(info, 'w', force_zip64=True) as target:
                    while block := source.read(1024 * 1024):
                        digest.update(block)
                        target.write(block)
                if digest.hexdigest() != expected:
                    raise ValueError(f'File changed while archiving: {name}')
            archive.writestr('bundle-files.json', json.dumps(inventory, indent=2) + '\n')
        if output.exists() or is_link(output):
            raise FileExistsError(f'Archive appeared during build: {output}')
        # Both paths are on the same filesystem. Hard-link publication is atomic
        # and fails if ANY competing path exists, unlike POSIX rename overwrite.
        os.link(candidate, output)
        candidate.unlink()
    return output


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        print(archive_bundle(args.bundle, args.output))
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        print(f'Archive failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
