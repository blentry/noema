from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kernal.adoption import AdoptionMethod
from kernal.native_method import NativeResearchMethod
from kernal.mmt_runtime import load_runtime
from kernal.state import ResearchCore, ResearchError

ROOT = Path(__file__).resolve().parents[1]
BUDGET = {"max_method_calls": 1, "method_timeout_ms": 20000}


class AdoptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        load_runtime()  # Real worker required; no silent skip.

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ('native', 'adoption', 'knowledge'):
            shutil.copytree(ROOT / 'examples' / name, self.root / name)
        self.core = ResearchCore(self.root / 'data', methods=[AdoptionMethod(), NativeResearchMethod()],
                                 knowledge_dir=self.root / 'knowledge')
        self.addCleanup(lambda: self.core.close())

    def request(self):
        return json.loads((ROOT / 'examples/native_adopt_clamp.json').read_text())

    def submit(self, edit=None):
        value = self.request()
        if edit: edit(value)
        return self.core.submit(value, base_dir=self.root)

    def advance(self, study, budget=None):
        return self.core.advance({'study_ref': study['study_ref'], 'budget': budget or BUDGET})

    def finish(self, study, limit=12):
        for _ in range(limit):
            a = self.advance(study)
            if not a['open_problem_refs'] or a.get('reason') == 'already_attempted':
                return a
        self.fail('research did not finish bounded search')

    def record(self, a):
        return self.core.inspect({'ref': a['evidence_refs'][0]})['content']

    def author_text(self):
        return self.root / 'knowledge/source/functions.mmt'

    def identity_goal(self, q):
        q['query'].update(theory='http://noema.local/targets?Identity',
            precondition_ref='http://noema.local/targets?Identity?domain',
            postcondition_ref='http://noema.local/targets?Identity?required')
        q['goal'].update(formal_target=q['query']['postcondition_ref'],formal_domain=q['query']['precondition_ref'])

    def test_author_discovery_independent_contract_and_derived_reuse(self):
        s = self.submit()
        discovery = self.advance(s)
        record = self.record(discovery)
        self.assertTrue(any(x['method'] == 'contract.discover' for x in record['worker']))
        a = self.finish(s)
        self.assertFalse(a['open_problem_refs'], a)
        result = self.core.inspect({'ref': a['result_refs'][0]})['content']
        f = {}; exec(result['source'], f)
        self.assertEqual([f[result['name']](x) for x in [-50,3,5,7,100]], [3,3,5,7,7])
        self.assertFalse(a['method_outcome']['search']['complete'])
        self.assertEqual(a['method_outcome']['search']['unique'], 'not_claimed')
        shutil.rmtree(self.root / 'knowledge')
        second = self.submit()
        reused = self.finish(second)
        self.assertFalse(reused['open_problem_refs'], reused)
        self.assertEqual(reused['result_refs'], a['result_refs'])
        self.assertNotEqual(reused['judgment_refs'], a['judgment_refs'])

    def test_historical_native_function_is_discovered_without_initial_refs(self):
        shutil.rmtree(self.root / 'knowledge')
        source = json.loads((ROOT / 'examples/native_clamp.json').read_text())
        s = self.core.submit(source, base_dir=self.root)
        original = self.advance(s)
        self.assertFalse(original['open_problem_refs'])
        target = self.submit()
        result = self.finish(target)
        self.assertFalse(result['open_problem_refs'], result)
        r = self.record(result)
        self.assertEqual(r['provider']['source_ref'], original['result_refs'][0])
        self.assertTrue(r['provider']['evidence_refs'])

    def test_wrong_provider_contract_is_not_accepted(self):
        p = self.author_text()
        p.write_text(p.read_text().replace('int_eq y (constrain z minimum maximum)', 'int_eq y (int_add (constrain z minimum maximum) 1)'))
        s = self.submit(); self.advance(s)
        a = self.advance(s)
        self.assertTrue(a['open_problem_refs'])
        self.assertEqual(a['result_refs'], [])
        self.assertEqual(self.record(a)['outcome']['reason'], 'source_contract_sat')

    def test_goal_requirements_and_proof_only_remain_open(self):
        for edit in [lambda q:q['goal'].update(acceptable_evidence=['formal_proof']),
                     lambda q:q['goal'].update(constraints=['bounded execution time']),
                     lambda q:q['goal'].pop('formal_target')]:
            s = self.submit(edit); self.advance(s); a = self.advance(s)
            self.assertTrue(a['open_problem_refs'])
            self.assertTrue(a['result_refs'])
            self.assertEqual(a['method_outcome']['contribution'], 'conditional_result')

    def test_empty_target_domain_does_not_prove_property(self):
        p = self.root / 'adoption/source/targets.mmt'
        p.write_text(p.read_text().replace('[value : Int] true', '[value : Int] and (int_lt value 0) (int_gt value 0)'))
        s=self.submit(); self.advance(s); a=self.advance(s)
        self.assertTrue(a['open_problem_refs']); self.assertFalse(a['result_refs'])

    def test_automatic_conditions_preserve_new_domain(self):
        p=self.author_text()
        p.write_text(p.read_text().replace('link http://noema.local/discovery?Contract?postcondition',
            'link http://noema.local/discovery?Contract?condition http://noema.local/knowledge?Range?permitted ❘\n link http://noema.local/discovery?Contract?postcondition'))
        s=self.submit(); a=self.finish(s)
        self.assertFalse(a['open_problem_refs'], a)
        roles=[r['role'] for r in self.record(a)['method_results']]
        self.assertTrue(any(x.startswith('condition:') for x in roles))

    def test_unproved_conditions_do_not_shrink_target(self):
        p=self.author_text()
        p.write_text(p.read_text().replace('link http://noema.local/discovery?Contract?postcondition',
            'link http://noema.local/discovery?Contract?condition http://noema.local/knowledge?Range?positive ❘\n link http://noema.local/discovery?Contract?postcondition').replace(' guaranteed :',
            ' positive : Int ⟶ Int ⟶ Int ⟶ Bool ❘ = [z : Int, minimum : Int, maximum : Int] int_gt z 0 ❙\n guaranteed :'))
        s=self.submit(); self.advance(s); a=self.advance(s)
        self.assertTrue(a['open_problem_refs']); self.assertTrue(a['result_refs'])
        self.assertIn('http://noema.local/knowledge?Range?positive', a['method_outcome']['open_conditions'])
        old=self.core.inspect({'ref':a['state_ref']})
        self.assertEqual(old['research_overview']['problems'][0]['status'],'open')

    def test_same_uri_changed_source_is_new_input(self):
        s=self.submit(); self.advance(s)
        p=self.author_text()
        p.write_text(p.read_text().replace('int_eq y (constrain z minimum maximum)', 'int_eq y 100'))
        changed=self.advance(s)
        self.assertEqual(changed['method_outcome']['reason'],'author_candidates_discovered')
        rejected=self.advance(s)
        self.assertTrue(rejected['open_problem_refs'])
        self.assertEqual(rejected['result_refs'],[])

    def test_transaction_rollback_does_not_advance_search(self):
        s=self.submit(); before=self.core.inspect({'ref':s['study_ref']})['state_ref']
        original=self.core._put_relation
        def fail(item,*args,**kwargs):
            if item.get('relation_type') == 'method_contribution': raise sqlite3.IntegrityError('injected')
            return original(item,*args,**kwargs)
        with patch.object(self.core,'_put_relation',side_effect=fail):
            with self.assertRaises(sqlite3.IntegrityError): self.advance(s)
        self.assertEqual(self.core.inspect({'ref':s['study_ref']})['state_ref'],before)
        self.assertEqual(self.advance(s)['method_outcome']['reason'],'author_candidates_discovered')
        self.assertFalse(self.finish(s)['open_problem_refs'])

    def test_restart_and_readonly_inspection(self):
        s=self.submit(); first=self.advance(s)
        self.core.close()
        self.core=ResearchCore(self.root/'data',methods=[AdoptionMethod()],knowledge_dir=self.root/'knowledge')
        with patch('kernal.semantic_session.MMTWorkerClient',side_effect=AssertionError('inspect must not execute')):
            view=self.core.inspect({'ref':first['state_ref']})
            self.assertTrue(view['open_problem_refs'])
        self.assertFalse(self.finish(s)['open_problem_refs'])

    def test_provider_hints_are_rejected(self):
        for key in ('function_ref','bindings','source_precondition_ref'):
            with self.subTest(key=key), self.assertRaises(ResearchError):
                self.submit(lambda q:q['query'].update({key:'forbidden'}))

    def test_native_multifile_load_order(self):
        p=self.author_text(); original=p.read_text()
        start=original.index(' permitted :')
        end=original.index(' constrain :')
        domain=original[start:end].replace(' permitted :',' permitted :')
        p.write_text(original[:start]+' include ?Prerequisite ❙\n'+original[end:])
        (p.parent/'z_dependency.mmt').write_text('namespace http://noema.local/knowledge❚\nimport arith http://noema.local/arith❚\ntheory Prerequisite : http://cds.omdoc.org/urtheories?LF =\n include arith?Ints_Core ❙\n'+domain+'❚\n')
        p.write_text(p.read_text().replace('http://noema.local/knowledge?Range?permitted','http://noema.local/knowledge?Prerequisite?permitted'))
        a=self.finish(self.submit())
        self.assertFalse(a['open_problem_refs'],a)


    def test_exhausted_search_is_reawakened_by_new_author_content(self):
        shutil.rmtree(self.root/'knowledge')
        s=self.submit(); exhausted=self.advance(s)
        self.assertEqual(exhausted['method_outcome']['reason'],'search_exhausted')
        self.assertEqual(self.advance(s)['reason'],'already_attempted')
        shutil.copytree(ROOT/'examples/knowledge',self.root/'knowledge')
        self.assertFalse(self.finish(s)['open_problem_refs'])

    def test_worker_failure_is_retryable_only_with_more_budget(self):
        from kernal.mmt_worker import WorkerTransportError
        s=self.submit()
        with patch('kernal.semantic_session.MMTWorkerClient',side_effect=WorkerTransportError('injected crash')):
            failed=self.advance(s)
        self.assertEqual(failed['judgment_refs'],[])
        self.assertEqual(failed['method_outcome']['operation_status'],'failed')
        self.advance(s)
        self.assertEqual(self.advance(s)['reason'],'already_attempted')
        retry=self.advance(s,{**BUDGET,'method_timeout_ms':21000})
        self.assertEqual(retry['method_outcome']['reason'],'author_candidates_discovered')
        self.assertFalse(self.finish(s)['open_problem_refs'])

    def test_unknown_provider_does_not_block_later_witness(self):
        p=self.author_text(); text=p.read_text()
        p.write_text(text+text.replace('theory Range ', 'theory Other ').replace('?Range?', '?Other?'))
        s=self.submit(); self.advance(s)
        from kernal import adoption
        original=adoption._check
        def unknown(session,record,role,node,names):
            if role=='source_contract': return 'unknown'
            return original(session,record,role,node,names)
        with patch('kernal.adoption._check',side_effect=unknown):
            pending=self.advance(s)
        self.assertTrue(pending['open_problem_refs'])
        witness=self.finish(s)
        self.assertFalse(witness['open_problem_refs'])
        self.assertFalse(witness['method_outcome']['search']['complete'])

    def test_source_signature_renaming_and_reordering(self):
        p=self.author_text()
        p.write_text(p.read_text().replace('[z : Int, minimum : Int, maximum : Int',
                                         '[maximum : Int, z : Int, minimum : Int')
                    .replace('(constrain z minimum maximum)','(constrain maximum z minimum)'))
        self.assertFalse(self.finish(self.submit())['open_problem_refs'])

    def test_malformed_contract_metadata_is_a_diagnostic(self):
        p=self.author_text()
        p.write_text(p.read_text().replace('link http://noema.local/discovery?Contract?precondition',
            'link http://noema.local/discovery?Contract?precondition http://noema.local/knowledge?Range?permitted ❘\n link http://noema.local/discovery?Contract?precondition'))
        s=self.submit(); first=self.advance(s)
        self.assertTrue(self.record(first)['diagnostics'])
        self.assertTrue(self.finish(s)['open_problem_refs'])

    def test_inherited_open_condition_survives_another_adoption(self):
        p=self.author_text()
        p.write_text(p.read_text().replace('link http://noema.local/discovery?Contract?postcondition',
            'link http://noema.local/discovery?Contract?condition http://noema.local/knowledge?Range?positive ❘\n link http://noema.local/discovery?Contract?postcondition').replace(' guaranteed :',
            ' positive : Int ⟶ Int ⟶ Int ⟶ Bool ❘ = [z : Int, minimum : Int, maximum : Int] int_gt z 0 ❙\n guaranteed :'))
        a=self.submit(); self.advance(a); conditional=self.advance(a)
        self.assertTrue(conditional['result_refs'])
        shutil.rmtree(self.root/'knowledge')
        b=self.submit(); adopted=self.advance(b)
        self.assertTrue(adopted['open_problem_refs'])
        self.assertTrue(adopted['method_outcome']['open_conditions'])


    def test_unknown_retries_keep_candidate_identity(self):
        p=self.author_text()
        p.write_text(p.read_text().replace('link http://noema.local/discovery?Contract?postcondition',
            'link http://noema.local/discovery?Contract?condition http://noema.local/knowledge?Range?permitted ❘\n link http://noema.local/discovery?Contract?postcondition'))
        s=self.submit(); self.advance(s)
        from kernal import adoption
        original=adoption._check
        def unknown(session,record,role,node,names):
            if role.startswith('condition:'): return 'unknown'
            return original(session,record,role,node,names)
        with patch('kernal.adoption._check',side_effect=unknown):
            first=self.advance(s)
        self.assertTrue(first['open_problem_refs']); self.assertTrue(first['result_refs'])
        self.advance(s)
        later=self.advance(s,{**BUDGET,'method_timeout_ms':21000})
        self.assertFalse(later['open_problem_refs'])
        self.assertEqual(later['result_refs'],first['result_refs'])

    def test_multiple_valid_bindings_are_retained_without_uniqueness_claim(self):
        s=self.submit(lambda q:q['goal'].update(acceptable_evidence=['formal_proof']))
        self.advance(s); a=self.advance(s)
        self.assertTrue(a['open_problem_refs'])
        self.assertEqual(a['method_outcome']['search']['unique'],'not_claimed')
        inspected=self.core.inspect({'ref':a['state_ref']})['research_overview']['problems'][0]
        self.assertTrue(inspected['adoptions'])

    def test_worker_discovery_pagination(self):
        from kernal.native_input import prepare_submission
        from kernal.knowledge_query import author_snapshot
        from kernal.semantic_session import SemanticSession
        import time
        p=self.author_text(); t=p.read_text()
        p.write_text(t+t.replace('theory Range ','theory Second ').replace('?Range?','?Second?'))
        prepared=prepare_submission(self.request(),self.root)
        files=author_snapshot(self.root/'knowledge',prepared['declarations'][0]['content']['files'])['files']
        with SemanticSession(files,time.monotonic()+20,{}) as session:
            a=session.rpc('contract.discover',{'archive_path':'archives/Noema/knowledge/','limit':1})
            b=session.rpc('contract.discover',{'archive_path':'archives/Noema/knowledge/','limit':1,'offset':a['next_offset']})
        self.assertFalse(a['complete']);self.assertTrue(b['complete'])
        self.assertEqual(len(a['candidates']),1);self.assertEqual(len(b['candidates']),1)
        self.assertNotEqual(a['candidates'][0]['function_ref'],b['candidates'][0]['function_ref'])


    def test_partial_source_domain_cannot_be_adopted_on_full_target_domain(self):
        p=self.author_text()
        p.write_text(p.read_text().replace('int_le minimum maximum ❙',
            'and (int_le minimum maximum) (int_ge z 0) ❙'))
        s=self.submit(); self.advance(s); a=self.advance(s)
        self.assertTrue(a['open_problem_refs']); self.assertFalse(a['result_refs'])

    def test_conflicting_same_uri_provider_can_be_skipped(self):
        # Both files declare the same URI, with different source content.
        p=self.author_text(); text=p.read_text()
        target=self.root/'adoption/source/shadow.mmt'
        target.write_text(text.replace('int_eq y (constrain z minimum maximum)','int_eq y 0'))
        s=self.submit(lambda q:q['query']['archives'][0]['sources'].append('source/shadow.mmt'))
        self.advance(s); a=self.advance(s)
        self.assertTrue(a['open_problem_refs']); self.assertFalse(a['result_refs'])
        self.assertTrue(self.record(a)['diagnostics'])


    def test_binding_batch_resumes_after_64_attempts(self):
        p=self.author_text(); t=p.read_text()
        # Add an unused provider parameter: 4^4 possible bindings including -1.
        t=t.replace('Int ⟶ Int ⟶ Int ⟶ Bool','Int ⟶ Int ⟶ Int ⟶ Int ⟶ Bool')
        t=t.replace('constrain : Int ⟶ Int ⟶ Int ⟶ Int','constrain : Int ⟶ Int ⟶ Int ⟶ Int ⟶ Int')
        t=t.replace('guaranteed : Int ⟶ Int ⟶ Int ⟶ Int ⟶ Bool','guaranteed : Int ⟶ Int ⟶ Int ⟶ Int ⟶ Int ⟶ Bool')
        t=t.replace('[z : Int, minimum : Int, maximum : Int','[z : Int, minimum : Int, maximum : Int, ignored : Int')
        t=t.replace('(constrain z minimum maximum)','(constrain z minimum maximum ignored)')
        p.write_text(t)
        target=self.root/'adoption/source/targets.mmt'
        target.write_text(target.read_text().replace('int_eq answer 3','int_eq answer (int_add 4 -1)'))
        s=self.submit();self.advance(s)
        from kernal import adoption
        original=adoption._check
        def reject(session,record,role,node,names):
            if role=='contract_bridge': return 'sat'
            return original(session,record,role,node,names)
        with patch('kernal.adoption._check',side_effect=reject):
            first=self.advance(s);second=self.advance(s)
        a=list(self.record(first)['adoption_progress']['entries'].values())[0]
        b=list(self.record(second)['adoption_progress']['entries'].values())[0]
        self.assertGreater(a['cursor'],0)
        self.assertGreater(b['cursor'],a['cursor'])
        self.assertTrue(second['open_problem_refs'])


    def test_native_candidate_without_original_judgment_is_still_discoverable(self):
        shutil.rmtree(self.root/'knowledge')
        source=json.loads((ROOT/'examples/native_clamp.json').read_text())
        a=self.core.submit(source,base_dir=self.root)
        from kernal import native_math
        original=native_math.check
        count=[0]
        def unknown_final(*args,**kwargs):
            count[0]+=1
            if count[0]>1: return {'result':'unknown','query':'injected','solver':'cvc5'}
            return original(*args,**kwargs)
        with patch('kernal.native_method.math.check',side_effect=unknown_final):
            first=self.advance(a)
        self.assertTrue(first['result_refs']);self.assertFalse(first['judgment_refs'])
        b=self.submit(); adopted=self.finish(b)
        self.assertFalse(adopted['open_problem_refs'],adopted)
        self.assertEqual(self.record(adopted)['provider']['source_ref'],first['result_refs'][0])


    def test_interrupted_binding_retries_then_continues_remaining_bindings(self):
        s=self.submit();self.advance(s)
        from kernal import adoption
        original=adoption._check
        def interrupt(session,record,role,node,names):
            if role=='contract_bridge': raise TimeoutError('injected deadline')
            return original(session,record,role,node,names)
        with patch('kernal.adoption._check',side_effect=interrupt):
            failed=self.advance(s)
        self.assertEqual(failed['method_outcome']['operation_status'],'failed')
        self.advance(s)
        retry=self.advance(s,{**BUDGET,'method_timeout_ms':21000})
        self.assertFalse(retry['open_problem_refs'],retry)

if __name__ == '__main__': unittest.main()
