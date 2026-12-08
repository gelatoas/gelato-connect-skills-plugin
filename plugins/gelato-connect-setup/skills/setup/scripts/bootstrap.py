"""Finish a Gelato Connect install started by install.sh / install.ps1.

    <Gelato's Python> -I bootstrap.py [claude|codex|claude,codex] [--skip-setup]

The bootstrap script has already put Gelato's own Python in <root>/runtime and unpacked this plugin
(gelato-connect-setup) into a temporary folder. This script, the same on macOS and Windows:
  1. copies the plugin into <root>/marketplace/gelato-connect-setup (a local folder: no Git),
  2. points its session-start hook at Gelato's Python (runtime_hooks.py),
  3. registers the local marketplace "gelato-connect" with Claude Code and/or Codex and installs the plugin,
  4. runs today's setup (browser sign-in, download of the account's skills) with Gelato's Python.
Which assistant: the argument; else the one running this (CLAUDECODE / CODEX_* variables); else every one found.
Standard library only. <root> is GELATO_CONNECT_HOME or ~/.gelato-connect-skills.
"""
import glob
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runtime_hooks  # noqa: E402  (same folder)

NAME = 'gelato-connect-setup'
MARKET = 'gelato-connect'
WINDOWS = os.name == 'nt'


def say(text):
    print(text, flush=True)


def fail(text):
    sys.stderr.write('error: %s\n' % text)
    sys.exit(1)


def _newest(pattern):
    hits = [p for p in glob.glob(pattern, recursive=True) if os.path.isfile(p)]
    return max(hits, key=os.path.getmtime) if hits else None


def _parent_chain_windows():
    """(pid, exe name) of this process and its parents, from a Toolhelp snapshot (standard library only)."""
    import ctypes
    from ctypes import wintypes

    class PE(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD), ('th32ProcessID', wintypes.DWORD),
                    ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', wintypes.DWORD),
                    ('cntThreads', wintypes.DWORD), ('th32ParentProcessID', wintypes.DWORD),
                    ('pcPriClassBase', ctypes.c_long), ('dwFlags', wintypes.DWORD), ('szExeFile', ctypes.c_wchar * 260)]
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PE)]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    snap = k.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return []
    procs = {}
    try:
        e = PE()
        e.dwSize = ctypes.sizeof(PE)
        ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            procs[e.th32ProcessID] = (e.th32ParentProcessID, e.szExeFile)
            ok = k.Process32NextW(snap, ctypes.byref(e))
    finally:
        k.CloseHandle(snap)
    chain, pid = [], os.getpid()
    while pid in procs and len(chain) < 40 and pid not in [c[0] for c in chain]:
        chain.append((pid, procs[pid][1]))
        pid = procs[pid][0]
    return chain


def _exe_of_windows(pid):
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        buf, n = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
        return buf.value if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else None
    finally:
        k.CloseHandle(h)


def claude_from_parents():
    """The claude binary this installer runs under (the Claude Code session that started it), whatever its folder."""
    try:
        if WINDOWS:
            for pid, name in _parent_chain_windows()[1:]:
                if name.lower() == 'claude.exe':
                    return _exe_of_windows(pid)
            return None
        pid = os.getppid()
        for _ in range(40):
            if pid <= 1:
                return None
            out = subprocess.run(['ps', '-o', 'ppid=', '-o', 'comm=', '-p', str(pid)],
                                 capture_output=True, text=True).stdout.strip()
            if not out:
                return None
            ppid, comm = out.split(None, 1)
            exe = comm
            if not os.path.isabs(exe):  # Linux ps prints the name only; /proc has the full path
                try:
                    exe = os.readlink('/proc/%s/exe' % pid)
                except OSError:
                    exe = ''
            if os.path.basename(exe) == 'claude' and os.path.isabs(exe):
                return exe
            pid = int(ppid)
    except Exception:  # never let the lookup itself stop the install
        return None
    return None


def claude_places():
    """(what is checked, how to get it): the session's own binary, the parent processes, PATH, the standalone
    install, the desktop app's copies."""
    home = os.path.expanduser('~')
    exe = os.environ.get('CLAUDE_CODE_EXECPATH') or ''
    places = [('CLAUDE_CODE_EXECPATH=%s' % (exe or 'not set'), lambda: exe)]
    if WINDOWS and exe and not exe.lower().endswith('.exe'):
        places.append((exe + '.exe', lambda: exe + '.exe'))
    places += [('the claude process this runs under', claude_from_parents),
               ('claude on PATH', lambda: shutil.which('claude'))]
    local = os.path.join(home, '.local', 'bin', 'claude.exe' if WINDOWS else 'claude')
    places.append((local, lambda: local))
    if WINDOWS:
        for base in (os.environ.get('LOCALAPPDATA'), os.environ.get('APPDATA')):
            if base:
                for pattern in (os.path.join(base, 'Claude-Data', '*', 'claude-code', '**', 'claude.exe'),
                                os.path.join(base, 'Claude', 'claude-code', '**', 'claude.exe'),
                                os.path.join(base, 'AnthropicClaude', '**', 'claude.exe')):
                    places.append((pattern, lambda p=pattern: _newest(p)))
    else:
        pattern = os.path.join(home, 'Library', 'Application Support', 'Claude', 'claude-code',
                               '*', '*', 'claude.app', 'Contents', 'MacOS', 'claude')
        places.append((pattern, lambda: _newest(pattern)))
    return places


def find_claude():
    for _, get in claude_places():
        c = get()
        if c and os.path.isfile(c):
            return c
    return None


def claude_not_found():
    return ('Claude Code was not found. Open the Claude app, start a Claude Code session and paste the prompt there. '
            'Checked: ' + '; '.join(label for label, _ in claude_places()) + '. '
            'If you know where claude%s is, set CLAUDE_CODE_EXECPATH to it and run the same command again.'
            % ('.exe' if WINDOWS else ''))


ASSISTANTS = ('claude', 'codex', 'files')  # files: any other agent; skills stay on disk


def find_codex():
    home = os.path.expanduser('~')
    for c in (shutil.which('codex'), os.path.join(home, '.local', 'bin', 'codex'),
              os.path.join(os.environ.get('APPDATA', ''), 'npm', 'codex.cmd') if WINDOWS else None,
              '/opt/homebrew/bin/codex', '/usr/local/bin/codex'):
        if c and os.path.isfile(c):
            return c
    return None


FIND = {'claude': find_claude, 'codex': find_codex, 'files': lambda: 'files'}


def pick_targets(argv):
    words = [w for a in argv if not a.startswith('--') for w in a.replace(',', ' ').split()]
    if words:
        bad = [w for w in words if w not in ASSISTANTS]
        if bad:
            fail("unknown target '%s' (use claude, codex or files)" % bad[0])
        return sorted(set(words), key=ASSISTANTS.index)
    if os.environ.get('CLAUDECODE') == '1':
        return ['claude']
    if any(k.startswith('CODEX_') and k != 'CODEX_HOME' for k in os.environ):
        return ['codex']
    found = [t for t in ('claude', 'codex') if FIND[t]()]
    if not found:
        fail('neither Claude Code nor Codex was found. Open one of them and paste the prompt there.')
    return found


def claude(exe, *args):
    p = subprocess.run([exe] + list(args), capture_output=True, text=True, encoding='utf-8', errors='replace')
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def copy_plugin(src, market):
    for base, dirs, files in os.walk(src):
        if any(os.path.islink(os.path.join(base, n)) for n in dirs + files):
            fail('the setup package contains links, nothing installed')
    dest = os.path.join(market, NAME)
    new, old = dest + '.new', dest + '.old'
    for d in (new, old):
        shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(src, new, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    if os.path.isdir(dest):
        os.replace(dest, old)
    os.replace(new, dest)
    shutil.rmtree(old, ignore_errors=True)
    return dest


def write_marketplace(market):
    plugins = sorted(d for d in os.listdir(market) if os.path.isfile(os.path.join(market, d, '.claude-plugin', 'plugin.json')))
    os.makedirs(os.path.join(market, '.claude-plugin'), exist_ok=True)
    path = os.path.join(market, '.claude-plugin', 'marketplace.json')
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump({'name': MARKET, 'owner': {'name': 'Gelato'},
                   'plugins': [{'name': p, 'source': './' + p} for p in plugins]}, f, indent=2)
    os.replace(path + '.tmp', path)


def register(exe, market, version):
    code, out = claude(exe, 'plugin', 'marketplace', 'list')
    known = any(line.split()[-1:] == [MARKET] for line in out.splitlines())  # same test as install.sh
    code, out = claude(exe, 'plugin', 'marketplace', 'update' if known else 'add', MARKET if known else market)
    if code:
        fail('Claude Code did not accept the marketplace: ' + out.strip()[-300:])
    say('claude: marketplace %s %s' % (MARKET, 'updated' if known else 'added'))
    code, out = claude(exe, 'plugin', 'list')
    installed = '%s@%s' % (NAME, MARKET) in out
    others = [w for w in out.split() if w.startswith(NAME + '@') and not w.startswith('%s@%s' % (NAME, MARKET))]
    code, out = claude(exe, 'plugin', 'update' if installed else 'install', '%s@%s' % (NAME, MARKET))
    if code:
        fail('Claude Code did not install %s: %s' % (NAME, out.strip()[-300:]))
    say('claude: plugin %s %s %s' % (NAME, version, 'updated' if installed else 'installed'))
    if others:
        say('note: an older copy of the setup plugin is also installed (%s); remove it with: claude plugin uninstall %s'
            % (', '.join(others), others[0]))


def register_codex(exe, market, version):
    code, out = claude(exe, 'plugin', 'marketplace', 'add', market)
    if code:
        fail('Codex did not accept the marketplace: ' + out.strip()[-300:])
    say('codex: marketplace %s ready' % MARKET)
    code, out = claude(exe, 'plugin', 'add', '%s@%s' % (NAME, MARKET))
    if code:
        fail('Codex did not install %s: %s' % (NAME, out.strip()[-300:]))
    say('codex: plugin %s %s installed' % (NAME, version))


def launcher(pkg):
    """The package's own launcher: a file in scripts/ with no extension and a .ps1 next to it
    (scripts/gelato, scripts/products). Packages released before the launcher moved out of bin/
    (a bin/ folder breaks marketplace installs) still have it in bin/."""
    for folder in ('scripts', 'bin'):
        path = os.path.join(pkg, folder)
        if not os.path.isdir(path):
            continue
        names = sorted(f for f in os.listdir(path)
                       if '.' not in f and os.path.isfile(os.path.join(path, f + '.ps1')))
        if names:
            return os.path.join(path, names[0])
    return None


def prepare_files(market):
    """For an agent that uses the skills straight from disk: build each package's environment with Gelato's
    Python (its hooks/setup.py) and print where its skills are and the exact command to run its tools."""
    say('files: the skills are on disk; use them directly (no Claude Code or Codex needed):')
    for name in sorted(os.listdir(market)):
        pkg = os.path.join(market, name)
        if not os.path.isfile(os.path.join(pkg, '.claude-plugin', 'plugin.json')) or name == NAME:
            continue
        say('- %s: skills in %s' % (name, os.path.join(pkg, 'skills')))
        setup = os.path.join(pkg, 'hooks', 'setup.py')
        exe = launcher(pkg)
        if exe:  # the package's own launcher (scripts/gelato, scripts/products): it sets itself up
            say('  run commands with %s' % ('powershell -NoProfile -ExecutionPolicy Bypass -File "%s.ps1"' % exe
                                            if WINDOWS else '"%s"' % exe))
        elif os.path.isfile(setup):
            p = subprocess.run([sys.executable, '-I', setup], capture_output=True, text=True, encoding='utf-8', errors='replace')
            try:
                say('  ' + json.loads(p.stdout.strip().splitlines()[-1])['hookSpecificOutput']['additionalContext'])
            except (ValueError, KeyError, IndexError):
                say('  setup failed: %s' % ((p.stderr or p.stdout).strip()[-300:]))
        else:
            say('  its tools need bash; read its skills for how to run them')


def main(argv):
    root = os.path.abspath(os.environ.get('GELATO_CONNECT_HOME') or os.path.join(os.path.expanduser('~'), '.gelato-connect-skills'))
    src = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))  # .../gelato-connect-setup
    with open(os.path.join(src, '.claude-plugin', 'plugin.json'), encoding='utf-8') as f:
        meta = json.load(f)
    if meta.get('name') != NAME:
        fail('this is not the %s package' % NAME)
    version = meta.get('version', '?')
    market = os.path.join(root, 'marketplace')
    os.makedirs(market, exist_ok=True)

    dest = copy_plugin(src, market)
    say('unpacked: %s %s' % (NAME, version))
    runtime_hooks.rewrite(dest, os.path.abspath(sys.executable))
    say('hooks use Gelato\'s Python: ' + os.path.abspath(sys.executable))
    write_marketplace(market)

    targets = pick_targets(argv)
    exes = {}
    for t in targets:
        exes[t] = FIND[t]()
        if not exes[t]:
            fail({'claude': claude_not_found(),
                  'codex': 'Codex was not found. Open Codex and paste the prompt there.'}[t])
    if exes.get('files'):
        exes.pop('files')
        say('files: no app registration (skills are used straight from %s)' % market)
    if 'claude' in exes:
        register(exes['claude'], market, version)
    if 'codex' in exes:
        register_codex(exes['codex'], market, version)

    if '--skip-setup' in argv or os.environ.get('GELATO_SETUP_SKIP_SIGNIN') == '1':
        say('setup skipped (test run)')
        if 'files' in targets:
            prepare_files(market)
        apps = [n for t, n in (('claude', 'Claude Code'), ('codex', 'Codex')) if t in targets]
        if apps:
            say('restart %s (close and reopen it) to load the Gelato Connect skills' % ' and '.join(apps))
        return 0
    # Today's setup with Gelato's Python first on PATH, so install.sh / install_win.py and the venv use it too.
    env = dict(os.environ)
    env['PATH'] = os.pathsep.join([os.path.dirname(os.path.abspath(sys.executable))]
                                  + [os.path.dirname(e) for e in exes.values()] + [env.get('PATH', '')])
    say('signing in: a browser window opens; sign in with your Gelato Connect account')
    code = subprocess.run([sys.executable, '-I', os.path.join(dest, 'skills', 'setup', 'scripts', 'setup.py'),
                           '--targets', ','.join(targets)], env=env).returncode
    if code == 0 and 'files' in targets:
        prepare_files(market)
    if code == 0:
        apps = [n for t, n in (('claude', 'Claude Code'), ('codex', 'Codex')) if t in targets]
        if apps:
            say('restart %s (close and reopen it) to load the Gelato Connect skills' % ' and '.join(apps))
    return code


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
