"""Static checks on the browser UI: syntax, element ids, imports and offline-only assets."""
import re
import shutil
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / 'web'
MODULES = sorted((WEB / 'js').glob('*.js'))


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.assets, self.inline_style, self.inline_handlers = [], [], [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if 'id' in a:
            self.ids.append(a['id'])
        if tag in ('script', 'link') or (tag == 'img' and a.get('src')):
            self.assets.append(a.get('src') or a.get('href'))
        if 'style' in a:
            self.inline_style.append(tag)
        self.inline_handlers += [k for k in a if k.startswith('on')]


def page():
    p = Page()
    p.feed((WEB / 'index.html').read_text(encoding='utf-8'))
    return p


class UiStatic(unittest.TestCase):
    def test_modules_parse(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node missing')
        self.assertGreater(len(MODULES), 5)
        for module in MODULES:
            result = subprocess.run([node, '--input-type=module', '--check'], input=module.read_text(encoding='utf-8'),
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, f'{module.name}: {result.stderr}')

    def test_ids_unique_and_referenced_ids_exist(self):
        ids = page().ids
        self.assertEqual(len(ids), len(set(ids)))
        missing = []
        for module in MODULES:
            text = module.read_text(encoding='utf-8')
            refs = set(re.findall(r"""(?:\$|getElementById)\(\s*['"]([A-Za-z][\w-]*)['"]\s*\)""", text))
            refs |= set(re.findall(r"""querySelector(?:All)?\(\s*['"`]#([A-Za-z][\w-]*)""", text))
            missing += [f'{module.name}: #{r}' for r in sorted(refs - set(ids))]
        self.assertEqual(missing, [])
        # Ids assembled at runtime.
        for dynamic in ('undoBtn', 'redoBtn'):
            self.assertIn(dynamic, ids)

    def test_assets_and_imports_resolve(self):
        for asset in page().assets:
            if asset.startswith('data:'):
                continue
            self.assertTrue((WEB / asset.lstrip('/')).is_file(), asset)
        for module in MODULES:
            text = module.read_text(encoding='utf-8')
            for target in re.findall(r"""from\s+['"](.+?)['"]""", text):
                self.assertTrue((module.parent / target).is_file(), f'{module.name} imports {target}')
            exports = {}
            for names, target in re.findall(r"""import\s*\{([^}]+)\}\s*from\s*['"](.+?)['"]""", text):
                source = (module.parent / target).read_text(encoding='utf-8')
                exported = exports.setdefault(target, set(re.findall(r'export (?:async )?(?:function|const|let|class) ([\w$]+)', source)))
                for block in re.findall(r'export\s*\{([^}]+)\}', source):
                    exported.update(x.strip().split(' as ')[-1] for x in block.split(','))
                for name in (n.strip().split(' as ')[0] for n in names.split(',') if n.strip()):
                    self.assertIn(name, exported, f'{module.name}: {name} is not exported by {target}')

    def test_vidrok_branding(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn("<title>VIDROK</title>", html)
        self.assertIn("bootBrand", page().ids)
        self.assertIn("/assets/vidrok-logo.png", page().assets)
        self.assertIn("/assets/vidrok-mark.png", page().assets)
        self.assertIn("/favicon.ico", page().assets)
        self.assertNotIn("ZIMI Studio", html)

    def test_studio_view_and_motion_form(self):
        ids = set(page().ids)
        for name in ('studioBtn', 'consolePanel', 'consoleList', 'consoleState', 'motionForm', 'motionLines', 'motionCta',
                     'motionLanguage', 'motionFormat', 'motionPalette', 'motionBeat', 'motionImages', 'motionMusic', 'motionSound',
                     'motionQuality', 'motionBtn', 'motionError'):
            self.assertIn(name, ids)
        html = (WEB / 'index.html').read_text(encoding='utf-8')
        self.assertIn('data-lib="motion"', html)
        self.assertIn('data-libbody="motion"', html)
        self.assertRegex(html, r'id="motionBeat" type="range" min="1.2" max="4"')
        motion = (WEB / 'js' / 'motion.js').read_text(encoding='utf-8')
        self.assertIn("post('/api/motion'", motion)
        for key in ('lines', 'cta', 'language', 'format', 'palette', 'beat', 'images', 'music', 'quality'):
            self.assertRegex(motion, rf'\b{key}\b', key)
        self.assertIn("get('view') === 'studio'", (WEB / 'js' / 'studio.js').read_text(encoding='utf-8'))

    def test_offline_and_csp_friendly(self):
        for path in [p for p in WEB.rglob('*') if p.is_file() and p.suffix in ('.html', '.css', '.js')]:
            text = path.read_text(encoding='utf-8')
            # No remote hosts anywhere. A scheme test such as /^https?:/ carries no host.
            self.assertEqual(re.findall(r'(?:https?:|wss?:)//[^\s\'")]+', text), [], path.name)
            self.assertNotRegex(text, r"""(?:url\(|src=|href=|@import)\s*['"]?//""", path.name)
            self.assertNotIn('@font-face', text, path.name)
            if path.suffix == '.js':
                self.assertNotRegex(text, r'\beval\(|new Function\(', path.name)
                self.assertNotIn("setAttribute('style'", text, path.name)
        p = page()
        self.assertEqual((p.inline_style, p.inline_handlers), ([], []))


if __name__ == '__main__':
    unittest.main()
