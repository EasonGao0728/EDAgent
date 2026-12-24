import { edagentModuleUrl } from './python_rpc.mjs';

let cachedModule = null;

/**
 * Dynamically import the real read-only EDAgent/dsh/context-manager.mjs.
 */
export async function loadEdagentContextManager(edagentRoot = null) {
  if (!cachedModule || edagentRoot) {
    const mod = await import(edagentModuleUrl('dsh/context-manager.mjs', edagentRoot));
    if (!edagentRoot) cachedModule = mod;
    return mod;
  }
  return cachedModule;
}

/**
 * Wrap a decision context (`aieda_decision_context_v1`) as an EDAgent runtime-context message.
 */
export async function buildRuntimeContextMessage(decisionContext, { edagentRoot = null } = {}) {
  const { TASK_MARKER } = await loadEdagentContextManager(edagentRoot);
  return {
    id: `runtime-${decisionContext?.sections?.current_facts?.task?.state_id || 'snapshot'}`,
    role: 'user',
    source: {
      kind: 'runtime-context',
      form: 'aieda_decision_context_v1',
      sections: structuredClone(decisionContext.sections),
    },
    content: [
      {
        type: 'text',
        text: `${TASK_MARKER}${JSON.stringify(decisionContext)}`,
      },
    ],
  };
}

/**
 * Run the real EDAgent compactMessages() and verify PD-02/03/06 fields survive compaction intact.
 */
export async function compactDecisionConversation(
  messages,
  archiveRef,
  { maxChars = 64000, edagentRoot = null } = {},
) {
  const { TASK_MARKER, compactMessages, isRuntimeContext, taskContext } =
    await loadEdagentContextManager(edagentRoot);
  const compactedResult = compactMessages(messages, archiveRef, maxChars);

  let compactedContext = null;
  const runtimeMsg = compactedResult.messages.findLast(isRuntimeContext);
  if (runtimeMsg) {
    const txt = (runtimeMsg.content || [])
      .filter((b) => b.type === 'text' && b.text.startsWith(TASK_MARKER))
      .map((b) => b.text)[0];
    if (txt) compactedContext = JSON.parse(txt.slice(TASK_MARKER.length));
  }

  return {
    ...compactedResult,
    extractedTask: taskContext(compactedResult.messages),
    compactedContext,
  };
}
