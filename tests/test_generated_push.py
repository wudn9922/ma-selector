"""Exercise retry paths against process doubles, never a real remote."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = (
    'ab_sar diagnose final_rules production_rescue production_sanity '
    'regression sar_confidence selector_v2_diag snapshot'
).split()


class PublicationTests(unittest.TestCase):
    def replay(self, mode):
        with tempfile.TemporaryDirectory() as directory:
            tools = Path(directory)
            (tools / 'git').write_text(
                '#!/bin/sh\necho "$*" >> "$ATTEMPT_LOG"\n'
                'case "$1:$FAIL_MODE" in\n'
                'pull:always-pull) exit 1;;\n'
                'push:always-push) exit 1;;\n'
                'push:one-race) [ "$(grep -c "^push " "$ATTEMPT_LOG")" -gt 1 ];;\n'
                '*) exit 0;;\nesac\n'
            )
            (tools / 'sleep').write_text('#!/bin/sh\necho "sleep $*" >> "$ATTEMPT_LOG"\n')
            for executable in (tools / 'git', tools / 'sleep'):
                executable.chmod(0o700)
            log = tools / 'log'
            verify = subprocess.run(
                ['bash', 'scripts/push_generated_commit.sh', 'fixture/source'],
                cwd=ROOT,
                env={**os.environ, 'PATH': f'{tools}:{os.environ["PATH"]}',
                     'ATTEMPT_LOG': str(log), 'FAIL_MODE': mode},
                capture_output=True, check=False,
            )
            return verify.returncode, log.read_text().splitlines()

    def test_race_retries_from_origin_without_force(self):
        status, commands = self.replay('one-race')
        self.assertEqual(status, 0)
        self.assertEqual(commands, [
            'check-ref-format refs/heads/fixture/source',
            'pull --rebase -q origin fixture/source', 'push origin HEAD:fixture/source',
            'rebase --abort', 'sleep 5',
            'pull --rebase -q origin fixture/source', 'push origin HEAD:fixture/source',
        ])

    def test_failed_pulls_do_not_push_or_loop_forever(self):
        status, commands = self.replay('always-pull')
        self.assertNotEqual(status, 0)
        self.assertEqual(sum(command.startswith('pull ') for command in commands), 3)
        self.assertFalse(any(command.startswith('push ') for command in commands))
        self.assertEqual([cmd for cmd in commands if cmd.startswith('sleep')], ['sleep 5', 'sleep 10'])

    def test_failed_pushes_stop_after_three_attempts(self):
        status, commands = self.replay('always-push')
        self.assertNotEqual(status, 0)
        self.assertEqual(sum(command.startswith('push ') for command in commands), 3)
        self.assertNotIn('--force', '\n'.join(commands))

    def test_requested_workflows_use_the_helper(self):
        for workflow in WORKFLOWS:
            source = (ROOT / '.github' / 'workflows' / f'{workflow}.yml').read_text()
            self.assertIn('bash scripts/push_generated_commit.sh "${GITHUB_REF_NAME}"', source)
            self.assertNotIn('git push', source)


if __name__ == '__main__':
    unittest.main()
