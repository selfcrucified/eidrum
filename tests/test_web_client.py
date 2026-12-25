"""Guard against accidentally dropping the browser bootstrap/handler tail."""
import re
import unittest
from pathlib import Path


class WebClientContractTests(unittest.TestCase):
    def test_client_has_bootstrap_and_essential_handlers(self):
        web = Path(__file__).resolve().parents[1] / 'eidrum' / 'web'
        script = (web / 'app.js').read_text(encoding='utf-8')
        html = (web / 'index.html').read_text(encoding='utf-8')
        for marker in ('token=data.token', '$("composer").onsubmit=', '$("new").onclick=',
                       '$("models").onchange=', 'function renderPendingFiles(', 'function loadPersonaProfiles(',
                       'function loadDocuments(', 'function loadSummaries(', '$("voice-mode").onclick=',
                       '$("model-routing-save").onclick=', 'model_policy:modelPolicy'):
            self.assertIn(marker, script)
        ids = set(re.findall(r'\bid="([^"]+)"', html))
        refs = set(re.findall(r'''\$\(["']([^"']+)["']\)''', script))
        self.assertFalse(refs - ids, f'Missing DOM ids: {refs - ids}')

    def test_shunt_composer_contract(self):
        web = Path(__file__).resolve().parents[1] / 'eidrum' / 'web'
        html = (web / 'index.html').read_text(encoding='utf-8')
        css = (web / 'style.css').read_text(encoding='utf-8')
        self.assertIn('src="/shunt.js"', html)
        self.assertIn('id="shunt-stage"', html)
        self.assertIn('left:50%', css)
        self.assertIn('translateX(-50%)', css)
        self.assertIn('top:calc(-1.34 * var(--shunt-size))', css)
        self.assertIn('height:calc(var(--shunt-size) * 1.34)', css)
        self.assertIn('pointer-events:none', css)
        self.assertTrue((web / 'shunt-sit.webp').read_bytes().startswith(b'RIFF'))
