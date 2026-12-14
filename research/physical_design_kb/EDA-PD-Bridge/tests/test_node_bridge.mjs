import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import { after, before, describe, test } from 'node:test';

import {
  BRIDGE_ROOT,
  assembleDecisionContext,
  buildRuntimeContextMessage,
  callPythonBridge,
  compactDecisionConversation,
  evaluateGoalStatus,
  memoryDirectory,
  promoteCandidateViaHostGate,
  recordReceipt,
  reflect,
  resolveEdagentRoot,
  retrieveKnowledgeIntoDecisionContext,
  setSubgoal,
  stageValidatedRetrieve,
  verifyToolLibraryStageParity,
} from '../node/index.mjs';

const TEST_CACHE = path.join(BRIDGE_ROOT, '.cache', 'node-test-tmp');

describe('EDA-PD-Bridge Node.js ESM <-> live EDAgent + Python PD-02/03/04/06/07/08', () => {
  before(async () => {
    await fs.rm(TEST_CACHE, { recursive: true, force: true });
    await fs.mkdir(TEST_CACHE, { recursive: true });
  });

  after(async () => {
    await fs.rm(TEST_CACHE, { recursive: true, force: true });
  });

  test('1. Python JSON RPC health verifies 86-entry KB, 36 holdout aliases, and 119 upstream files', async () => {
    const health = await callPythonBridge('health', {});
    assert.equal(health.admitted_entries, 86);
    assert.equal(health.pd07_holdout_aliases_count, 36);
    assert.equal(health.pd08_upstream_all_passed, true);
    assert.equal(health.pd08_upstream_verified_files, 119);
    assert.match(health.pd07_freeze_bundle_sha256, /^[0-9a-f]{64}$/);
  });

  test('2. Live EDAgent/dsh/tool-library.mjs achieves 9/9 exact stage parity & UNKNOWN_STAGE fail-closed', async () => {
    const parity = await verifyToolLibraryStageParity({ kbMode: 'consolidated' });
    assert.equal(parity.exact_match, true);
    assert.deepEqual(parity.extra_in_kb, []);
    assert.deepEqual(parity.missing_from_kb, []);
    assert.equal(parity.kb_stages.length, 9);
    assert.equal(parity.total_entries, 86);

    const state = {
      state_id: 'st_stage_guard',
      contract: {
        case_id: 'tinyram',
        pdk: 'nangate45',
        goal: 'full_backend',
        backend_version: 'catalog-nangate-full-v1',
      },
    };
    const badStage = await stageValidatedRetrieve(state, 'macro halo', { stage: 'nonexistent_stage' });
    assert.equal(badStage.status, 'invalid_stage');
    assert.equal(badStage.error, 'UNKNOWN_STAGE');
    assert.equal(badStage.hits.length, 0);
  });

  test('3. Decision-context bridge integrates live 86-entry retrieval, real EDAgent goalStatus, and reflection isolation', async () => {
    const storageRoot = path.join(TEST_CACHE, 'decision-mem');
    const runA = path.join(TEST_CACHE, 'runs', 'tinyram-run-a');
    const taskA = {
      run: runA,
      state_id: 'st_tinyram_001',
      contract: {
        case_id: 'tinyram',
        pdk: 'nangate45',
        goal: 'full_backend',
        backend_version: 'catalog-nangate-full-v1-ssh-bwrap-quality-v2',
      },
      plan: [{ stage: 'floorplan', status: 'pending' }],
    };

    const subgoal = await setSubgoal(
      runA,
      taskA,
      {
        state_id: taskA.state_id,
        objective: 'Retrieve macro floorplan & high-macro-ratio knowledge before floorplan adjustment',
        reason: 'Avoid high macro ratio MP failure documented on bp_fe/swerv',
        completion: 'evidence_received',
        evidence_tools: ['mp_task_retrieve'],
      },
      { storageRoot },
    );
    assert.equal(subgoal.status, 'active');

    const { response, receipt } = await retrieveKnowledgeIntoDecisionContext(runA, taskA, {
      query: 'bp_fe 宏面积占比 47.24% placer_run_mp 失败 扩核 1.6x',
      version: taskA.contract.backend_version,
      stage: 'floorplan',
      pdk: 'nangate45',
      storageRoot,
    });
    assert.equal(response.status, 'matched');
    assert.ok(response.hits.length >= 1);
    assert.equal(receipt.tool, 'mp_task_retrieve');
    assert.equal(receipt.ok, true);

    // Real EDAgent goalStatus should now report criteria_met
    const updatedGoal = await evaluateGoalStatus(subgoal, taskA, [receipt]);
    assert.equal(updatedGoal.status, 'criteria_met');
    assert.equal(updatedGoal.completion_authority, 'host_predicate');

    // Record valid short-term reflection bound to receipt
    const refl = await reflect(
      runA,
      taskA,
      {
        state_id: taskA.state_id,
        evidence_ids: [receipt.id],
        lesson: 'Keep macro area ratio below 0.45 before running iMP.',
        next_action: 'Run EDA-PD-04 geometry pre-check prior to floorplan dispatch.',
      },
      { storageRoot },
    );
    assert.equal(refl.validation, 'unverified');
    assert.equal(refl.authority, 'model_hypothesis_not_instruction');

    // Cross-task evidence hijack must throw exact EDAgent error
    const taskB = {
      run: runA,
      state_id: 'st_swerv_002',
      contract: {
        case_id: 'swerv_nangate45',
        pdk: 'nangate45',
        goal: 'full_backend',
        backend_version: 'swerv-nangate-native-v1',
      },
    };
    await assert.rejects(
      () =>
        reflect(
          runA,
          taskB,
          {
            state_id: taskB.state_id,
            evidence_ids: [receipt.id],
            lesson: 'Cross-task attempt',
            next_action: 'none',
          },
          { storageRoot },
        ),
      /UNKNOWN_OR_CROSS_TASK_EVIDENCE/,
    );
  });

  test('4. Live EDAgent/dsh/context-manager.mjs compacts PD-03/08 retrieval & PD-06 reflections without contract loss', async () => {
    const storageRoot = path.join(TEST_CACHE, 'compact-mem');
    const runPath = path.join(TEST_CACHE, 'runs', 'compact-run');
    const task = {
      run: runPath,
      state_id: 'st_compact_001',
      contract: {
        case_id: 'tinyram',
        pdk: 'nangate45',
        goal: 'full_backend',
        backend_version: 'catalog-nangate-full-v1-ssh-bwrap-quality-v2',
      },
    };

    const { receipt } = await retrieveKnowledgeIntoDecisionContext(runPath, task, {
      query: 'tinyram DRC 1041 通道宽度 halo',
      version: task.contract.backend_version,
      stage: 'floorplan',
      pdk: 'nangate45',
      storageRoot,
    });
    await reflect(
      runPath,
      task,
      {
        state_id: task.state_id,
        evidence_ids: [receipt.id],
        lesson: 'Baseline tinyram has narrow macro channel and 1041 residual DRC.',
        next_action: 'Enforce MS-CHANNEL_WIDTH >= 8.0 um in floorplan precheck.',
      },
      { storageRoot },
    );

    const ctx = await assembleDecisionContext(runPath, task, { storageRoot });
    const runtimeMsg = await buildRuntimeContextMessage(ctx);

    // Pad conversation with an older verbose assistant turn + a recent concise turn
    // so real compactMessages() drops the older turn and compacts retrieved_knowledge & reflections.
    const messages = [
      { id: 'sys-1', role: 'system', content: [{ type: 'text', text: 'System rules.' }] },
      { id: 'usr-1', role: 'user', content: [{ type: 'text', text: 'Optimize tinyram macro floorplan.' }] },
      { id: 'asst-old', role: 'assistant', content: [{ type: 'text', text: 'Historical analysis: ' + 'X'.repeat(8000) }] },
      { id: 'asst-latest', role: 'assistant', content: [{ type: 'text', text: 'Reviewed tinyram retrieval receipt and prepared next step.' }] },
      runtimeMsg,
    ];

    const compacted = await compactDecisionConversation(messages, 'archive/req-001.json', { maxChars: 9500 });
    assert.equal(compacted.compacted, true);
    assert.equal(compacted.extractedTask.state_id, task.state_id);

    const rkItems = compacted.compactedContext.sections.retrieved_knowledge.items;
    assert.equal(rkItems.length, 1);
    assert.equal(rkItems[0].status, 'matched');
    assert.ok(rkItems[0].evidence_ref);
    assert.ok(rkItems[0].hits.length >= 1);
    for (const h of rkItems[0].hits) {
      assert.ok(h.chunk_id);
      assert.ok(h.source_ref);
      assert.ok(h.section_or_page);
      assert.ok(h.excerpt.length > 0 && h.excerpt.length <= 240);
    }

    const refls = compacted.compactedContext.sections.attempts_feedback.reflections;
    assert.equal(refls.length, 1);
    assert.deepEqual(Object.keys(refls[0].evidence[0]).sort(), ['id', 'ok']);
  });

  test('5. Node -> Python RPC verifies real EDAgent toy parity & blocks holdout promotion', async () => {
    const toyPath = path.join(resolveEdagentRoot(), 'cases', 'toy', 'connected_groups.json');
    const toyCase = JSON.parse(await fs.readFile(toyPath, 'utf8'));
    const parity = await callPythonBridge('verify_toy_parity', { toy_case: toyCase });
    assert.equal(parity.all_parity_checks_passed, true);
    assert.equal(parity.unit_bridge_applied, true);
    assert.equal(parity.edagent_check_spec_status, 'accepted_template');

    const fb = await callPythonBridge('validate_feedback', {
      feedback: {
        case_id: 'tinyram',
        state_id: 'st_node_fb_01',
        evaluation_stage: 'L1_real_macro_legal',
        metrics_snapshot: { pin_based_hpwl_um: 277.69, drc_violations: null },
        evidence_refs: [{ path: 'runs/tinyram/l1.json', sha256: 'b'.repeat(64) }],
      },
    });
    assert.equal(fb.valid, true);
    assert.equal(fb.long_term_promotion_allowed, true);

    const promo = await promoteCandidateViaHostGate({
      candidate_entry: {
        schema_version: 'pd02-knowledge-entry-v1',
        entry_id: 'KB-RFL-998',
        title: 'Node holdout block test',
        source_type: 'success_case',
        summary: 'Verify Node bridge invokes PD-06 Gate 3 holdout protection.',
        body: 'Holdout probe from Node.',
        applicability: {
          pdk: ['nangate45'],
          stages: ['placement'],
          case_ids: ['bp_quad'],
          backend_versions: ['catalog-nangate-full-v1'],
        },
        evidence_refs: [{ kind: 'server_receipt', path: 'runs/bp_quad/r.json', sha256: 'c'.repeat(64) }],
        verification: {
          status: 'verified',
          host_verified: true,
          verified_by: 'node_test',
          verified_at: '2026-12-15T00:00:00+08:00',
          state_id: 'st_ho_998',
        },
        lifecycle: { status: 'active', version: 1 },
        authority: 'reference_data_only',
      },
      overlay_path: path.join(TEST_CACHE, 'node_overlay.json'),
      audit_log_path: path.join(TEST_CACHE, 'node_audit.jsonl'),
      source_case_id: 'bp_quad',
      verify_local_evidence_files: false,
    });
    assert.equal(promo.decision.outcome, 'REJECTED');
    assert.ok(promo.decision.rejection_codes.includes('holdout_case_promotion_blocked'));
    assert.equal(promo.decision.holdout_check_passed, false);
    assert.equal(promo.overlay_entry_count, 0);
  });

  test('6. Zero-invasive storage guard blocks writes into EDAgent root outside BRIDGE_ROOT/.cache', async () => {
    const edRoot = resolveEdagentRoot();
    assert.throws(
      () => memoryDirectory('run-bad', { storageRoot: path.join(edRoot, '.cache', 'decision-memory') }),
      /Zero-invasive guard blocked write/,
    );
  });
});
