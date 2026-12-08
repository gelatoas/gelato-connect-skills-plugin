"""bootstrap.py (the Git-free installer's last step), runtime_hooks.py and installer/build.py."""
import base64
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, 'plugins', 'gelato-connect-setup', 'skills', 'setup', 'scripts')


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, SCRIPTS)
bootstrap = load('gelato_bootstrap', os.path.join(SCRIPTS, 'bootstrap.py'))
runtime_hooks = load('gelato_runtime_hooks', os.path.join(SCRIPTS, 'runtime_hooks.py'))
build = load('gelato_installer_build', os.path.join(ROOT, 'installer', 'build.py'))


class PickTargetsTests(unittest.TestCase):
    def test_should_take_the_named_targets_in_a_fixed_order(self):
        self.assertEqual(bootstrap.pick_targets(['codex,claude']), ['claude', 'codex'])
        self.assertEqual(bootstrap.pick_targets(['files']), ['files'])

    def test_should_refuse_an_unknown_target(self):
        with self.assertRaises(SystemExit), mock.patch('sys.stderr', io.StringIO()) as err:
            bootstrap.pick_targets(['cursor'])
        self.assertIn("unknown target 'cursor' (use claude, codex or files)", err.getvalue())

    def test_should_use_the_app_that_runs_it(self):
        with mock.patch.dict(os.environ, {'CLAUDECODE': '1'}):
            self.assertEqual(bootstrap.pick_targets([]), ['claude'])
        env = {k: v for k, v in os.environ.items() if k != 'CLAUDECODE'}
        env['CODEX_THREAD_ID'] = 'x'
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(bootstrap.pick_targets([]), ['codex'])

    def test_files_needs_no_app(self):
        self.assertTrue(bootstrap.FIND['files']())


class FindClaudeTests(unittest.TestCase):
    def test_should_search_the_desktop_app_folders_on_windows(self):
        with mock.patch.object(bootstrap, 'WINDOWS', True), \
                mock.patch.dict(os.environ, {'LOCALAPPDATA': r'C:\L', 'APPDATA': r'C:\R', 'CLAUDE_CODE_EXECPATH': ''}):
            labels = [label for label, _ in bootstrap.claude_places()]
        self.assertIn('the claude process this runs under', labels)
        self.assertTrue(any('Claude-Data' in l and l.endswith('claude.exe') for l in labels), labels)
        self.assertTrue(any('AnthropicClaude' in l for l in labels), labels)

    def test_should_name_every_place_it_checked_when_not_found(self):
        message = bootstrap.claude_not_found()
        self.assertIn('Checked: CLAUDE_CODE_EXECPATH=', message)
        self.assertIn('set CLAUDE_CODE_EXECPATH to it and run the same command again', message)

    def test_should_find_the_session_binary_first(self):
        with tempfile.NamedTemporaryFile() as f, mock.patch.dict(os.environ, {'CLAUDE_CODE_EXECPATH': f.name}):
            self.assertEqual(bootstrap.find_claude(), f.name)


class LinuxParentLookupTests(unittest.TestCase):
    def test_should_read_the_full_path_from_proc_when_ps_prints_a_name(self):
        ps = mock.Mock(stdout='1 claude\n')
        with mock.patch.object(bootstrap, 'WINDOWS', False), mock.patch('os.getppid', return_value=4242), \
                mock.patch.object(bootstrap.subprocess, 'run', return_value=ps), \
                mock.patch('os.readlink', return_value='/home/u/.local/share/claude/versions/2.1/claude') as link:
            self.assertEqual(bootstrap.claude_from_parents(), '/home/u/.local/share/claude/versions/2.1/claude')
        link.assert_called_with('/proc/4242/exe')


class PrepareFilesTests(unittest.TestCase):
    def _files(self, folder, names):
        with tempfile.TemporaryDirectory() as market:
            pkg = os.path.join(market, 'gelato-connect-apis')
            os.makedirs(os.path.join(pkg, '.claude-plugin'))
            os.makedirs(os.path.join(pkg, folder))
            with open(os.path.join(pkg, '.claude-plugin', 'plugin.json'), 'w') as f:
                json.dump({'name': 'gelato-connect-apis'}, f)
            for name in names:
                open(os.path.join(pkg, folder, name), 'w').close()
            with mock.patch('sys.stdout', io.StringIO()) as out:
                bootstrap.prepare_files(market)
        return pkg, out.getvalue()

    def test_should_print_each_package_folder_and_its_launcher_in_scripts(self):
        pkg, text = self._files('scripts', ('gelato', 'gelato.ps1', 'gelato.py'))
        self.assertIn('- gelato-connect-apis: skills in %s' % os.path.join(pkg, 'skills'), text)
        command = text.split('run commands with ')[1]
        self.assertIn(os.path.join(pkg, 'scripts', 'gelato'), command)
        self.assertNotIn('gelato.py', command)

    def test_should_still_find_the_launcher_of_a_package_released_with_bin(self):
        pkg, text = self._files('bin', ('products', 'products.ps1'))
        self.assertIn(os.path.join(pkg, 'bin', 'products'), text.split('run commands with ')[1])


class RuntimeHooksTests(unittest.TestCase):
    def test_should_rewrite_bash_hooks_to_gelato_python_without_a_shell(self):
        with tempfile.TemporaryDirectory() as plugin:
            os.makedirs(os.path.join(plugin, 'hooks'))
            hooks = {'hooks': {'SessionStart': [{'hooks': [
                {'type': 'command', 'command': '"${CLAUDE_PLUGIN_ROOT}/hooks/setup.sh"'},
                {'type': 'command', 'command': 'python3 -I x/skills/setup/scripts/notice.py',
                 'commandWindows': 'py -3 -I x'},
                {'type': 'command', 'command': 'echo unknown'}]}]}}
            path = os.path.join(plugin, 'hooks', 'hooks.json')
            with open(path, 'w') as f:
                json.dump(hooks, f)
            self.assertTrue(runtime_hooks.rewrite(plugin, '/py'))
            with open(path) as f:
                done = json.load(f)['hooks']['SessionStart'][0]['hooks']
        self.assertEqual((done[0]['command'], done[0]['args']), ('/py', ['${CLAUDE_PLUGIN_ROOT}/hooks/setup.py']))
        self.assertEqual(done[1]['command'], '/py')
        self.assertNotIn('commandWindows', done[1])  # Windows would run that shell line instead
        self.assertEqual(done[2], {'type': 'command', 'command': 'echo unknown'})


class InstallerBuildTests(unittest.TestCase):
    def test_should_embed_the_plugin_with_its_checksum_and_be_reproducible(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            first, second = build.build(a), build.build(b)
            self.assertEqual(first, second)
            sha = first[0]
            for name in ('gelato-install.sh', 'gelato-install.ps1'):
                with open(os.path.join(a, name), encoding='utf-8') as f:
                    text = f.read()
                self.assertNotIn('@SETUP_', text)
                self.assertIn(sha, text)
                b64 = re.search(r"^(?:SETUP_B64=|\$SetupB64 = )'([^']+)'", text, re.M).group(1)
                data = base64.b64decode(b64)
                self.assertEqual(hashlib.sha256(data).hexdigest(), sha)
                names = zipfile.ZipFile(io.BytesIO(data)).namelist()
                self.assertIn('gelato-connect-setup/skills/setup/scripts/bootstrap.py', names)
                self.assertFalse([n for n in names if '__pycache__' in n or n.endswith('.pyc')])
                modes = {i.filename: i.external_attr >> 16 for i in zipfile.ZipFile(io.BytesIO(data)).infolist()}
                self.assertEqual(modes['gelato-connect-setup/skills/setup/scripts/install.sh'], 0o100755)
                self.assertEqual(modes['gelato-connect-setup/skills/setup/scripts/bootstrap.py'], 0o100644)

    @unittest.skipIf(os.name == 'nt', 'needs bash')
    def test_shell_installer_parses(self):
        with tempfile.TemporaryDirectory() as out:
            build.build(out)
            subprocess.run(['bash', '-n', os.path.join(out, 'gelato-install.sh')], check=True)


if __name__ == '__main__':
    unittest.main()
