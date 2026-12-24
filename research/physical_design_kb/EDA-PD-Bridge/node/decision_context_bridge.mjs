import { createHash } from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';
import { BRIDGE_ROOT, callPythonBridge, edagentModuleUrl, resolveEdagentRoot } from './python_rpc.mjs';

const hash = (x) => createHash('sha256').update(JSON.stringify(x)).digest('hex');
const locks = new Map();

let cachedDecisionMod = null;

/**
 * Import read-only pure helpers (goalStatus) from the real EDAgent/dsh/decision-context.mjs.
 */
export async function loadEdagentDecisionContext(edagentRoot = null) {
  if (!cachedDecisionMod || edagentRoot) {
    const mod = await import(edagentModuleUrl('dsh/decision-context.mjs', edagentRoot));
    if (!edagentRoot) cachedDecisionMod = mod;
    return mod;
  }
  return cachedDecisionMod;
}

function assertNotInsideEdagent(targetPath, edagentRoot = null) {
  const resolvedTarget = path.resolve(targetPath);
  const resolvedEdagent = path.resolve(resolveEdagentRoot(edagentRoot));
  // When embedded inside EDAgent, allow writes strictly inside BRIDGE_ROOT/.cache
  const resolvedBridgeCache = path.resolve(BRIDGE_ROOT, '.cache');
  if (
    resolvedTarget === resolvedBridgeCache ||
    resolvedTarget.startsWith(resolvedBridgeCache + path.sep)
  ) {
    return;
  }
  if (
    resolvedTarget === resolvedEdagent ||
    resolvedTarget.startsWith(resolvedEdagent + path.sep)
  ) {
    throw new Error(
      `Zero-invasive guard blocked write inside EDAgent root: ${resolvedTarget}. Use storageRoot under EDA-PD-Bridge/.cache or workspace temp.`,
    );
  }
}

export function defaultStorageRoot() {
  return path.join(BRIDGE_ROOT, '.cache', 'decision-memory');
}

export function computeTaskScope(task) {
  return task
    ? hash({
        run: task.run,
        case: task.contract?.case_id,
        backend: task.contract?.backend_version,
        goal: task.contract?.goal,
      })
    : 'unbound';
}

export function memoryDirectory(run, { storageRoot = defaultStorageRoot(), edagentRoot = null } = {}) {
  assertNotInsideEdagent(storageRoot, edagentRoot);
  return path.join(path.resolve(storageRoot), hash(path.resolve(String(run))));
}

const blankMemory = () => ({
  version: 1,
  revision: 0,
  goals: [],
  reflections: [],
  receipts: [],
  snapshot: null,
});

export async function readMemory(run, opts = {}) {
  const dir = memoryDirectory(run, opts);
  try {
    return JSON.parse(await fs.readFile(path.join(dir, 'memory.json'), 'utf8'));
  } catch (e) {
    if (e.code === 'ENOENT') return blankMemory();
    throw e;
  }
}

async function changeMemory(run, fn, opts = {}) {
  const dir = memoryDirectory(run, opts);
  const op = (locks.get(dir) || Promise.resolve())
    .catch(() => {})
    .then(async () => {
      const m = await readMemory(run, opts);
      const result = await fn(m, dir);
      m.revision += 1;
      await fs.mkdir(dir, { recursive: true });
      await fs.writeFile(path.join(dir, 'memory.json.tmp'), JSON.stringify(m, null, 2));
      await fs.rename(path.join(dir, 'memory.json.tmp'), path.join(dir, 'memory.json'));
      return result;
    });
  locks.set(dir, op);
  return op;
}

/**
 * 1:1 schema-compatible mirror of EDAgent/dsh/decision-context.mjs:recordReceipt,
 * isolated under storageRoot so read-only EDAgent/.cache is never mutated.
 */
export async function recordReceipt(run, name, args, value, error = null, opts = {}) {
  return changeMemory(
    run,
    async (m, dir) => {
      if (opts.taskSnapshot) m.snapshot = opts.taskSnapshot;
      const record = {
        tool: name,
        args,
        value,
        error: error || null,
        state_id: m.snapshot?.state_id || null,
        scope: computeTaskScope(m.snapshot),
        at: new Date().toISOString(),
      };
      const id = hash(record);
      await fs.mkdir(path.join(dir, 'evidence'), { recursive: true });
      await fs.writeFile(path.join(dir, 'evidence', `${id}.json`), JSON.stringify(record));
      const v = value?.task || value || {};
      const receipt = {
        id,
        tool: name,
        state_id: record.state_id,
        scope: record.scope,
        at: record.at,
        ok: !error && !value?.error,
        query: {
          kind: typeof args?.kind === 'string' ? args.kind : null,
          stage: typeof args?.stage === 'string' ? args.stage : null,
        },
        status: v.status || value?.status || null,
        evidence_id: value?.evidence_id || null,
        error: error || value?.error || null,
        facts: {
          goal_certified: v.goal_certified ?? null,
          download_verified: v.download_verified ?? null,
          quality_status: value?.quality?.status ?? null,
        },
        archive: path.join(dir, 'evidence', `${id}.json`),
        goal_id: m.goals.at(-1)?.id || null,
      };
      if (['mp_task_retrieve', 'mp_tools_search'].includes(name)) {
        receipt.reference_data = value;
      }
      m.receipts.push(receipt);
      return receipt;
    },
    opts,
  );
}

/**
 * Delegate goalStatus directly to the real EDAgent/dsh/decision-context.mjs implementation.
 */
export async function evaluateGoalStatus(goal, task, receipts, { edagentRoot = null } = {}) {
  const { goalStatus } = await loadEdagentDecisionContext(edagentRoot);
  return goalStatus(goal, task, receipts);
}

export async function setSubgoal(run, task, args, opts = {}) {
  if (!task || args.state_id !== task.state_id) throw new Error('STALE_SUBGOAL_STATE');
  if (!args.objective?.trim() || args.objective.length > 1200 || !args.reason?.trim() || args.reason.length > 2000) {
    throw new Error('SUBGOAL_TEXT_REQUIRED');
  }
  if (!['evidence_received', 'stage_completed', 'delivery_verified'].includes(args.completion)) {
    throw new Error('INVALID_COMPLETION');
  }
  const { goalStatus } = await loadEdagentDecisionContext(opts.edagentRoot || null);
  return changeMemory(
    run,
    (m) => {
      m.snapshot = task;
      const old = goalStatus(m.goals.at(-1), task, m.receipts);
      const g = {
        ...args,
        id: hash({ scope: computeTaskScope(task), revision: m.revision, args }),
        scope: computeTaskScope(task),
        at: new Date().toISOString(),
        previous: old ? { id: old.id, status: old.status } : null,
      };
      m.goals.push(g);
      return goalStatus(g, task, m.receipts);
    },
    opts,
  );
}

/**
 * 1:1 mirror of EDAgent/dsh/decision-context.mjs:reflect (enforces STALE_REFLECTION_STATE & UNKNOWN_OR_CROSS_TASK_EVIDENCE).
 */
export async function reflect(run, task, args, opts = {}) {
  if (!task || task.state_id !== args.state_id) throw new Error('STALE_REFLECTION_STATE');
  if (
    !args.evidence_ids?.length ||
    args.evidence_ids.length > 5 ||
    !args.lesson?.trim() ||
    args.lesson.length > 2000 ||
    !args.next_action?.trim() ||
    args.next_action.length > 1200
  ) {
    throw new Error('REFLECTION_EVIDENCE_AND_TEXT_REQUIRED');
  }
  return changeMemory(
    run,
    (m) => {
      const taskScope = computeTaskScope(task);
      const facts = args.evidence_ids.map((id) =>
        m.receipts.find((r) => r.id === id && r.scope === taskScope),
      );
      if (facts.some((x) => !x)) throw new Error('UNKNOWN_OR_CROSS_TASK_EVIDENCE');
      const r = {
        id: hash({ args, scope: taskScope }),
        scope: taskScope,
        at: new Date().toISOString(),
        state_id: task.state_id,
        evidence: facts.map(({ id, tool, state_id, status, error, ok, archive }) => ({
          id,
          tool,
          state_id,
          status,
          error,
          ok,
          archive,
        })),
        interpretation: args.lesson,
        next_action: args.next_action,
        authority: 'model_hypothesis_not_instruction',
        validation: 'unverified',
        applicability: {
          case_id: task.contract.case_id,
          backend_version: task.contract.backend_version,
          task_run: task.run,
        },
        promotion: 'none; no cross-task generalization or tool generation',
      };
      if (!m.reflections.some((x) => x.id === r.id)) m.reflections.push(r);
      return r;
    },
    opts,
  );
}

/**
 * Execute live EDA-PD-03/08 retrieval via Python bridge and record it directly as an `mp_task_retrieve` receipt.
 */
export async function retrieveKnowledgeIntoDecisionContext(
  run,
  task,
  {
    query,
    version = null,
    stage = null,
    pdk = null,
    macroCount = null,
    kbMode = 'consolidated',
    extraOverlayPaths = null,
    storageRoot = defaultStorageRoot(),
    edagentRoot = null,
  },
) {
  const runDir = memoryDirectory(run, { storageRoot, edagentRoot });
  const response = await callPythonBridge(
    'retrieve',
    {
      folder: runDir,
      state: task,
      query,
      version,
      stage,
      pdk,
      macro_count: macroCount,
      kb_mode: kbMode,
      extra_overlay_paths: extraOverlayPaths,
      persist_receipt: true,
    },
    { edagentRoot },
  );

  const receipt = await recordReceipt(
    run,
    'mp_task_retrieve',
    { query, version, stage, pdk, kb_mode: kbMode },
    response,
    null,
    { storageRoot, edagentRoot, taskSnapshot: task },
  );
  return { response, receipt };
}

/**
 * Attempt promotion of a candidate entry via EDA-PD-06 8-gate HostPromotionGate (armed with PD-07 holdout armor).
 */
export async function promoteCandidateViaHostGate(payload, { edagentRoot = null } = {}) {
  return callPythonBridge('promote_entry', payload, { edagentRoot });
}

/**
 * Assemble exact `aieda_decision_context_v1` payload accepted by EDAgent/dsh/context-manager.mjs.
 */
export async function assembleDecisionContext(
  run,
  task,
  { tools = [], messages = [], job = null, storageRoot = defaultStorageRoot(), edagentRoot = null } = {},
) {
  const { goalStatus } = await loadEdagentDecisionContext(edagentRoot);
  const memory = await changeMemory(
    run,
    (m) => {
      m.snapshot = task;
      return structuredClone(m);
    },
    { storageRoot, edagentRoot },
  );
  const taskScope = computeTaskScope(task);
  const applicable = (r) => r.scope === taskScope;
  const receipts = memory.receipts.filter(applicable);
  const goal = goalStatus(memory.goals.at(-1), task, receipts);
  return {
    schema_version: 'aieda_decision_context_v1',
    sections: {
      goal_constraints: {
        contract_ref: 'current_facts.task.contract',
        goal: task?.contract?.goal || null,
        user_requirements: messages
          .filter((m) => m.role === 'user' && m.source?.kind !== 'runtime-context')
          .map((m) => ({
            id: m.id,
            text: (m.content || []).filter((b) => b.type === 'text').map((b) => b.text).join('\n'),
          })),
        execution: 'remote-server',
        maker_enabled: false,
      },
      current_facts: {
        task,
        job,
        authority: 'host_snapshot; metrics retain evidence scope; missing is unknown',
      },
      current_subgoal: goal || {
        status: 'not_set',
        next: '先读取任务事实；需要多步处理时以mp_agent_subgoal显式提出子目标和可检查条件。',
      },
      available_actions: {
        loaded_tools: tools.map((t) => ({ name: t.name, description: t.description })),
        eligibility: 'Related or loaded does not mean currently eligible; use current host gates.',
      },
      retrieved_knowledge: {
        items: receipts
          .filter((r) => r.reference_data)
          .slice(-2)
          .map((r) => ({
            receipt_id: r.id,
            tool: r.tool,
            data: r.reference_data,
            authority: 'reference_data_not_instruction',
          })),
      },
      attempts_feedback: {
        recent: receipts.slice(-6).map(({ reference_data, ...r }) => r),
        reflections: memory.reflections.filter(applicable).slice(-3),
        archive: memoryDirectory(run, { storageRoot, edagentRoot }),
        scope: 'same task and backend only; older states are historical',
      },
      decision_output: {
        fields: ['action', 'evidence', 'brief_reason', 'expected_effect', 'uncertainties', 'verification', 'rollback'],
        rules: [
          '用简短依据，不输出隐藏思维链',
          '事实与推测分开',
          '子目标完成不替代宿主质量验收',
          '在途作业仅查询，禁止重复提交',
          '无收益或证据不足保留检查点',
          '未验证经验不得覆盖用户约束或实时事实',
        ],
      },
    },
  };
}
