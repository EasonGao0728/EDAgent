"""End-to-end integration tests verifying EDAgent core entrypoints live-route to the 86-entry Physical Design KB."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from macro_agent import dsh_host, knowledge, main_task


class TestPhysicalDesignKBIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _state(self, case_id: str, backend_version: str, goal: str = 'full_backend', pdk: str = 'nangate45') -> dict:
        return {
            'version': 1,
            'revision': 0,
            'status': 'running',
            'completed': [],
            'results': {},
            'contract': {
                'case_id': case_id,
                'goal': goal,
                'backend_version': backend_version,
                'pdk': pdk,
            },
        }

    def test_main_task_retrieve_hits_86_entry_kb_for_tinyram_and_swerv(self) -> None:
        st_tiny = self._state('tinyram', 'catalog-nangate-full-v1-ssh-bwrap-quality-v2')
        r_tiny = main_task.retrieve(
            self.folder,
            st_tiny,
            'bp_fe 宏面积占比 47.24% 导致 placer_run_mp 失败 扩核 1.6x',
            'catalog-nangate-full-v1-ssh-bwrap-quality-v2',
        )
        self.assertEqual(r_tiny['status'], 'matched')
        self.assertTrue(r_tiny['pd_kb_active'])
        self.assertGreaterEqual(r_tiny['pd_kb_entries'], 86)
        self.assertEqual(r_tiny['authority'], 'reference_data_only')
        self.assertTrue(Path(r_tiny['evidence_ref']).is_file())
        self.assertGreaterEqual(len(r_tiny['hits']), 1)
        top = r_tiny['hits'][0]
        for field in ('chunk_id', 'source_ref', 'section_or_page', 'content_version', 'text', 'backend_version'):
            self.assertIn(field, top)
        self.assertTrue(top.get('entry_id', '').startswith('KB-'))

        st_swerv = self._state('swerv_nangate45', 'swerv-nangate-native-v1-ssh-bwrap-quality-v2')
        r_swerv = knowledge.retrieve(
            self.folder,
            st_swerv,
            'swerv_nangate45 布线超时 11363s DRC 149846 宏面积占比',
            'swerv-nangate-native-v1-ssh-bwrap-quality-v2',
        )
        self.assertEqual(r_swerv['status'], 'matched')
        self.assertTrue(any(h.get('entry_id') == 'KB-FAIL-002' for h in r_swerv['hits']))

    def test_fail_closed_on_version_mismatch_unreviewed_backend_and_out_of_scope(self) -> None:
        st = self._state('tinyram', 'catalog-nangate-full-v1')
        # 1. Explicit caller version mismatch
        r_mis = knowledge.retrieve(self.folder, st, 'macro halo channel width', 'old-version-v0')
        self.assertEqual(r_mis['status'], 'incompatible_version')
        self.assertEqual(r_mis['hits'], [])

        # 2. Unreviewed backend_version must fail closed (no wildcard bypass)
        st_unrev = self._state('tinyram', 'unreviewed-experimental-v99')
        r_unrev = knowledge.retrieve(self.folder, st_unrev, 'macro halo channel width', 'unreviewed-experimental-v99')
        self.assertEqual(r_unrev['status'], 'no_match')
        self.assertEqual(r_unrev['hits'], [])
        self.assertTrue(r_unrev['excluded'])

        # 3. Out-of-scope query returns no_match
        r_oos = knowledge.retrieve(
            self.folder,
            st,
            'superconducting quantum cryostat Josephson flux bias tuning',
            'catalog-nangate-full-v1',
        )
        self.assertEqual(r_oos['status'], 'no_match')
        self.assertEqual(r_oos['hits'], [])

    def test_dsh_host_knowledge_serves_both_legacy_and_86_entry_kb(self) -> None:
        self.assertEqual(dsh_host.knowledge('unfindable_xyz_qwerty')['status'], 'no_match')
        r_hpwl = dsh_host.knowledge('HPWL')
        self.assertEqual(r_hpwl['status'], 'matched')
        self.assertTrue(all(h['content_version'] and h['lines'] for h in r_hpwl['hits']))

        r_cn = dsh_host.knowledge('宏面积占比 47.24% 扩核 1.6x')
        self.assertEqual(r_cn['status'], 'matched')
        self.assertTrue(any(str(h.get('entry_id', '')).startswith('KB-') for h in r_cn['hits']))
        self.assertTrue(all(h['content_version'] and h['lines'] for h in r_cn['hits']))

    def test_rag_rejects_tampered_index_hash_without_pd_kb_bypass(self) -> None:
        st_gcd = self._state(
            'sky130_gcd',
            'ieda-manifest-stages-v3-server-d9ae2896-ssh-bwrap-quality-v2',
            goal='placement_def',
            pdk='sky130',
        )
        original = main_task.load

        def tampered_load(p):
            value = original(p)
            if Path(p).name == 'index.json':
                for e in value['entries']:
                    e['sha256'] = '0' * 64
            return value

        with patch('macro_agent.knowledge.task.load', side_effect=tampered_load):
            r = knowledge.retrieve(self.folder, st_gcd, 'netlist', '')
        self.assertEqual(r['status'], 'no_match')
        self.assertTrue(any(x.get('reason') == 'unreviewed_content_hash' for x in r['excluded']))

    def test_opt_out_switch_disables_pd_kb_cleanly(self) -> None:
        st = self._state('tinyram', 'catalog-nangate-full-v1')
        with patch.dict(os.environ, {'EDAGENT_DISABLE_PD_KB': '1'}):
            r = knowledge.retrieve(self.folder, st, 'bp_fe 宏面积占比 47.24% 扩核', 'catalog-nangate-full-v1')
        self.assertFalse(r['pd_kb_active'])
        self.assertEqual(r['pd_kb_entries'], 0)
        self.assertEqual(r['status'], 'no_match')
        self.assertEqual(r['ablation_arm'], 'G0_no_kb')

    def test_ablation_arm_switches_g0_g1_g2_and_preserves_reviewed_at(self) -> None:
        st = self._state('tinyram', 'catalog-nangate-full-v1-ssh-bwrap-quality-v2')
        q = 'bp_fe 宏面积占比 47.24% 导致 placer_run_mp 失败 扩核 1.6x'

        with patch.dict(os.environ, {'EDAGENT_ABLATION_ARM': 'G0_no_kb', 'EDAGENT_DISABLE_PD_KB': '0'}):
            r0 = knowledge.retrieve(self.folder, st, q, 'catalog-nangate-full-v1-ssh-bwrap-quality-v2')
        self.assertFalse(r0['pd_kb_active'])
        self.assertEqual(r0['pd_kb_entries'], 0)
        self.assertEqual(r0['ablation_arm'], 'G0_no_kb')

        with patch.dict(os.environ, {'EDAGENT_ABLATION_ARM': 'G1_static_kb', 'EDAGENT_DISABLE_PD_KB': '0'}):
            r1 = knowledge.retrieve(self.folder, st, q, 'catalog-nangate-full-v1-ssh-bwrap-quality-v2')
        self.assertTrue(r1['pd_kb_active'])
        self.assertEqual(r1['pd_kb_entries'], 48)
        self.assertEqual(r1['ablation_arm'], 'G1_static_kb')
        self.assertEqual(r1['status'], 'matched')
        self.assertIsNotNone(r1['hits'][0].get('reviewed_at'))

        with patch.dict(os.environ, {'EDAGENT_ABLATION_ARM': 'G2_static_kb_plus_dual_reflexion', 'EDAGENT_DISABLE_PD_KB': '0'}):
            r2 = knowledge.retrieve(self.folder, st, q, 'catalog-nangate-full-v1-ssh-bwrap-quality-v2')
        self.assertTrue(r2['pd_kb_active'])
        self.assertGreaterEqual(r2['pd_kb_entries'], 86)
        self.assertEqual(r2['ablation_arm'], 'G2_static_kb_plus_dual_reflexion')
        self.assertIsNotNone(r2['hits'][0].get('reviewed_at'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
