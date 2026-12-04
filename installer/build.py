"""Build the two one-file installers from the setup plugin in this repository.

    python installer/build.py [--out DIR]       (default: dist/)

Writes gelato-install.sh (macOS, Linux) and gelato-install.ps1 (Windows). Each carries the
plugin folder plugins/gelato-connect-setup as a ZIP (base64) with its SHA-256, so a PSP downloads
one file and needs no Git: the installer checks that checksum, downloads Gelato's own pinned Python
(python-build-standalone, checksum checked) and hands over to bootstrap.py. Prints each file's
SHA-256, which the install prompt pins. Standard library only; the ZIP is reproducible (sorted
entries, fixed timestamps), so the same commit gives the same files.
"""
import argparse
import base64
import hashlib
import io
import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, 'plugins', 'gelato-connect-setup')
NAME = 'gelato-connect-setup'
SKIP_DIRS = {'__pycache__'}
SKIP_FILES = {'.DS_Store'}


def plugin_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for base, dirs, files in os.walk(PLUGIN):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            rel = os.path.relpath(base, os.path.dirname(PLUGIN)).replace(os.sep, '/')
            info = zipfile.ZipInfo(rel + '/', (1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o40755 << 16
            z.writestr(info, b'')
            for f in sorted(files):
                if f in SKIP_FILES or f.endswith('.pyc'):
                    continue
                path = os.path.join(base, f)
                info = zipfile.ZipInfo(rel + '/' + f, (1980, 1, 1, 0, 0, 0))
                # By name, not by the build host's file modes: Windows reports every file as executable,
                # so the same commit must give the same ZIP and checksum on every host.
                info.external_attr = (0o100755 if f.endswith('.sh') else 0o100644) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(path, 'rb') as fh:
                    z.writestr(info, fh.read())
    return buf.getvalue()


def build(out):
    data = plugin_zip()
    sha, b64 = hashlib.sha256(data).hexdigest(), base64.b64encode(data).decode()
    os.makedirs(out, exist_ok=True)
    written = {}
    for name in ('gelato-install.sh', 'gelato-install.ps1'):
        with open(os.path.join(ROOT, 'installer', name + '.in'), encoding='utf-8', newline='') as f:
            text = f.read().replace('@SETUP_B64@', b64).replace('@SETUP_SHA@', sha)
        path = os.path.join(out, name)
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write(text)
        if name.endswith('.sh'):
            os.chmod(path, 0o755)
        written[name] = hashlib.sha256(text.encode('utf-8')).hexdigest()
    return sha, written


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--out', default=os.path.join(ROOT, 'dist'))
    out = ap.parse_args().out
    sha, written = build(out)
    print('setup plugin zip sha256: %s' % sha)
    for name, digest in written.items():
        print('%s sha256: %s' % (os.path.join(out, name), digest))


if __name__ == '__main__':
    main()
