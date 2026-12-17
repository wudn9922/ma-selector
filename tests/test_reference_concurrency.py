"""Keep the four reference job queues distinct without changing trigger times."""
from pathlib import Path
import re
ROOT = Path(__file__).resolve().parents[1]
def test_reference_concurrency():
    jobs = ('build_reference','build_reference_ema','build_reference_tw','build_reference_v2')
    groups = set()
    for name in jobs:
        source=(ROOT/'.github/workflows'/f'{name}.yml').read_text()
        match=re.search(r'^  group: ([^\n]+)$',source,re.M)
        assert match and match[1].endswith(chr(36)+'{{ github.ref }}')
        assert 'cancel-in-progress: false' in source
        groups.add(match[1])
    assert len(groups)==len(jobs)
if __name__=='__main__':
    test_reference_concurrency()
    print('PASS all four queue groups are distinct')
