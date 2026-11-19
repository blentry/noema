"""Real CLI adoption acceptance; preserves all existing workspaces and reports."""
import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import cvc5
import sympy

ROOT = Path(__file__).resolve().parents[1]


def run(directory):
    directory = directory.resolve()
    if directory.exists():
        raise RuntimeError('acceptance requires a fresh directory')
    archives = {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (ROOT / '.kernal').glob('*/research.sqlite3')}
    directory.mkdir(parents=True)
    knowledge = directory / 'knowledge'
    shutil.copytree(ROOT / 'examples/knowledge', knowledge)
    report = {'executed_at': datetime.now(UTC).isoformat(),
              'versions': {'python': platform.python_version(), 'cvc5': cvc5.__version__, 'sympy': sympy.__version__},
              'cases': {}}

    def cli(operation, value):
        p = subprocess.run([sys.executable, '-m', 'kernal', '--data-dir', str(directory / 'research'),
                            '--knowledge-dir', str(knowledge), operation, '--input', '-'],
                           input=json.dumps(value), text=True, capture_output=True, cwd=ROOT, timeout=60)
        if p.returncode: raise RuntimeError(p.stdout + p.stderr)
        return json.loads(p.stdout)

    def submit(name):
        q = json.loads((ROOT / 'examples' / name).read_text())
        for a in q['query']['archives']:
            a['path'] = str(ROOT / 'examples' / a['path'])
        return q, cli('submit', q)

    def finish(name, example):
        value, s = submit(example)
        steps = []
        for _ in range(20):
            a = cli('advance', {'study_ref': s['study_ref'], 'budget': {'max_method_calls': 1, 'method_timeout_ms': 20000}})
            steps.append(a)
            if not a['open_problem_refs']: break
            if a.get('reason') == 'already_attempted': raise AssertionError(a)
        assert not a['open_problem_refs'], a
        report['cases'][name] = {'input': value, 'submitted': s, 'advances': steps,
            'records': [cli('inspect', {'ref': step['evidence_refs'][0]}) for step in steps],
            'result': cli('inspect', {'ref': a['result_refs'][0]}),
            'inspection': cli('inspect', {'ref': a['state_ref']})}
        return a

    first = finish('author_archive', 'native_adopt_clamp.json')
    assert not first['method_outcome']['search']['complete']
    shutil.rmtree(knowledge)
    second = finish('derived_reuse', 'native_adopt_clamp.json')
    assert first['result_refs'] == second['result_refs']
    assert first['judgment_refs'] != second['judgment_refs']
    # A distinct target domain uses a parameterized stage-three synthesis result.
    finish('historical_source', 'native_clamp.json')
    modified=json.loads((ROOT/'examples/native_adopt_clamp.json').read_text())
    target_archive=directory/'target45'
    shutil.copytree(ROOT/'examples/adoption',target_archive)
    target_source=target_archive/'source/targets.mmt'
    target_source.write_text(target_source.read_text().replace('Clamp37','Clamp45').replace('3','4').replace('7','5'))
    modified['query']['archives']=[{'path':str(target_archive),'sources':['source/targets.mmt']}]
    modified['query']['theory']=modified['query']['theory'].replace('Clamp37','Clamp45')
    for k in ('precondition_ref','postcondition_ref'):
        modified['query'][k]=modified['query'][k].replace('Clamp37','Clamp45')
    for k in ('formal_target','formal_domain'):
        modified['goal'][k]=modified['goal'][k].replace('Clamp37','Clamp45')
    modified['goal']['question']='Return an integer clamped to [4,5].'
    st=cli('submit',modified)
    steps=[]
    for _ in range(30):
        a=cli('advance',{'study_ref':st['study_ref'],'budget':{'max_method_calls':1,'method_timeout_ms':20000}})
        steps.append(a)
        if not a['open_problem_refs']:break
    assert not a['open_problem_refs'],a
    report['cases']['historical_native_adoption']={'input':modified,'submitted':st,'advances':steps,
        'records':[cli('inspect',{'ref':x['evidence_refs'][0]}) for x in steps],
        'result':cli('inspect',{'ref':a['result_refs'][0]}),'inspection':cli('inspect',{'ref':a['state_ref']})}
    report['archive_bytes_unchanged'] = all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == h for p,h in archives.items())
    assert report['archive_bytes_unchanged']
    (directory/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'report':str(directory/'report.json'),'cases':list(report['cases']),
                      'archive_bytes_unchanged':True}))


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--data-dir',type=Path,required=True)
    run(parser.parse_args().data_dir)
