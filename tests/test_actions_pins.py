"""Keep repository-hosted workflows pinned and on compatible hosted runners."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PINS = {
    'checkout': 'fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09',
    'setup-python': 'ece7cb06caefa5fff74198d8649806c4678c61a1',
}


class PinnedWorkflowTests(unittest.TestCase):
    def test_exact_pins_on_hosted_runners(self):
        counts = dict.fromkeys(PINS, 0)
        for workflow in (ROOT / '.github' / 'workflows').glob('*.yml'):
            for line in workflow.read_text().splitlines():
                for action, commit in PINS.items():
                    if f'uses: actions/{action}@' in line:
                        counts[action] += 1
                        self.assertIn(f'uses: actions/{action}@{commit}', line, workflow.name)
                        self.assertIn('runs-on: ubuntu-latest', workflow.read_text(), workflow.name)
        self.assertTrue(all(counts.values()), counts)


if __name__ == '__main__':
    unittest.main()
