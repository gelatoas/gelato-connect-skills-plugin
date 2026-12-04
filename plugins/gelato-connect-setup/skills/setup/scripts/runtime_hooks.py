"""Point a plugin's session-start hooks at Gelato's own Python.

    <python> -I runtime_hooks.py <plugin folder> [<plugin folder> ...]

The packages ship bash hooks (hooks/setup.sh, hooks/companion-check.sh) that look for python3 on PATH.
On a computer with no Python, or on Windows without Git Bash, they never run. This rewrites each known
hook into exec form: the command is the Python running this script (the runtime in
~/.gelato-connect-skills/runtime), the arguments are the Python file the bash script would have started.
No shell is involved, so it works the same on macOS and Windows. Unknown hooks are left alone.
Standard library only; prints one line per changed plugin.
"""
import json
import os
import sys

ROOT = '${CLAUDE_PLUGIN_ROOT}'
# bash hook (or setup plugin command) -> arguments for the Python that replaces it
KNOWN = (
    ('/hooks/setup.sh', [ROOT + '/hooks/setup.py']),
    ('/hooks/companion-check.sh', [ROOT + '/hooks/companion_check.py', 'gelato-connect-apis']),
    ('/skills/setup/scripts/notice.py', ['-I', ROOT + '/skills/setup/scripts/notice.py']),
)


def rewrite(plugin, python):
    path = os.path.join(plugin, 'hooks', 'hooks.json')
    if not os.path.isfile(path):
        return False
    with open(path, encoding='utf-8') as f:
        data = json.load(f)
    changed = False
    for groups in data.get('hooks', {}).values():
        for group in groups:
            for hook in group.get('hooks', []):
                cmd = hook.get('command', '')
                if hook.get('type') != 'command' or 'args' in hook:
                    continue
                for marker, args in KNOWN:
                    if marker in cmd:
                        hook['command'] = python
                        hook['args'] = list(args)
                        hook.pop('commandWindows', None)  # Windows would run this shell line instead of command + args
                        changed = True
                        break
    if changed:
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
        os.replace(path + '.tmp', path)
    return changed


def main(argv):
    python = os.path.abspath(sys.executable)
    for plugin in argv:
        if rewrite(plugin, python):
            print('hooks now use %s: %s' % (python, os.path.basename(os.path.normpath(plugin))))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
