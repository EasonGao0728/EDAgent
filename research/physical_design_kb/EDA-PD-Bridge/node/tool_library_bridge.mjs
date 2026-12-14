import { callPythonBridge, edagentModuleUrl } from './python_rpc.mjs';

let cachedToolLib = null;

/**
 * Dynamically import the real read-only EDAgent/dsh/tool-library.mjs.
 */
export async function loadEdagentToolLibrary(edagentRoot = null) {
  if (!cachedToolLib || edagentRoot) {
    const mod = await import(edagentModuleUrl('dsh/tool-library.mjs', edagentRoot));
    if (!edagentRoot) cachedToolLib = mod;
    return mod;
  }
  return cachedToolLib;
}

/**
 * Verify live 1:1 parity between EDAgent/dsh/tool-library.mjs catalog().stages
 * and active EDA-PD-03/08 knowledge base applicability.stages.
 */
export async function verifyToolLibraryStageParity({ kbMode = 'consolidated', edagentRoot = null } = {}) {
  const toolLib = await loadEdagentToolLibrary(edagentRoot);
  const cat = toolLib.catalog();
  const parity = await callPythonBridge(
    'stage_parity',
    {
      tool_library_stages: cat.stages,
      kb_mode: kbMode,
    },
    { edagentRoot },
  );
  return {
    toolLibraryCatalogVersion: cat.version,
    toolCardCount: cat.cards.length,
    ...parity,
  };
}

/**
 * Validate a stage against EDAgent tool-library.mjs before invoking PD-03/08 retrieval.
 */
export async function stageValidatedRetrieve(
  state,
  query,
  {
    stage = null,
    version = null,
    pdk = null,
    macroCount = null,
    kbMode = 'consolidated',
    persistReceipt = false,
    folder = null,
    edagentRoot = null,
  } = {},
) {
  const toolLib = await loadEdagentToolLibrary(edagentRoot);
  const allowedStages = toolLib.catalog().stages;
  if (stage && !allowedStages.includes(stage)) {
    return {
      status: 'invalid_stage',
      error: 'UNKNOWN_STAGE',
      stage,
      allowed_stages: allowedStages,
      hits: [],
      authority: 'reference_data_only',
    };
  }
  return callPythonBridge(
    'retrieve',
    {
      folder,
      state,
      query,
      version,
      stage,
      pdk,
      macro_count: macroCount,
      kb_mode: kbMode,
      persist_receipt: persistReceipt,
    },
    { edagentRoot },
  );
}
