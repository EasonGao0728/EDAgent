import { execFile } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

export const BRIDGE_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
export const BRIDGE_CLI = path.join(BRIDGE_ROOT, 'python', 'bridge_cli.py');

/**
 * Resolve EDAgent repository root read-only:
 * 1. Explicit override or EDAGENT_ROOT env var
 * 2. Auto-detect enclosing EDAgent repo (when deployed under research/physical_design_kb/EDA-PD-Bridge)
 * 3. Standalone reference directory fallback
 */
export function resolveEdagentRoot(explicitRoot = null) {
  if (explicitRoot) return path.resolve(explicitRoot);
  if (process.env.EDAGENT_ROOT) return path.resolve(process.env.EDAGENT_ROOT);

  let cursor = BRIDGE_ROOT;
  for (let i = 0; i < 6; i++) {
    const parent = path.dirname(cursor);
    if (parent === cursor) break;
    if (
      fs.existsSync(path.join(parent, 'dsh', 'context-manager.mjs')) &&
      fs.existsSync(path.join(parent, 'macro_agent', 'algorithm_agent.py'))
    ) {
      return parent;
    }
    cursor = parent;
  }
  return path.resolve(BRIDGE_ROOT, '..', '..', '..');
}

export function edagentModuleUrl(relativePath, explicitRoot = null) {
  const full = path.join(resolveEdagentRoot(explicitRoot), relativePath);
  if (!fs.existsSync(full)) {
    throw new Error(`EDAgent module not found: ${full}`);
  }
  return pathToFileURL(full).href;
}

function resolvePythonCommand() {
  if (process.env.EDA_PD_PYTHON) {
    return { cmd: process.env.EDA_PD_PYTHON, prefixArgs: ['-B'] };
  }
  if (process.platform === 'win32') {
    return { cmd: 'py', prefixArgs: ['-3', '-B'] };
  }
  return { cmd: 'python3', prefixArgs: ['-B'] };
}

/**
 * Invoke python/bridge_cli.py deterministically over stdin/stdout JSON with PYTHONDONTWRITEBYTECODE=1.
 */
export function callPythonBridge(action, payload = {}, { timeoutMs = 20000, edagentRoot = null } = {}) {
  const { cmd, prefixArgs } = resolvePythonCommand();
  const inputJson = JSON.stringify({ action, payload });
  const env = {
    ...process.env,
    PYTHONDONTWRITEBYTECODE: '1',
    PYTHONIOENCODING: 'utf-8',
    PYTHONUTF8: '1',
    EDAGENT_ROOT: resolveEdagentRoot(edagentRoot),
  };

  return new Promise((resolve, reject) => {
    const child = execFile(
      cmd,
      [...prefixArgs, BRIDGE_CLI],
      {
        cwd: BRIDGE_ROOT,
        env,
        timeout: timeoutMs,
        maxBuffer: 16 * 1024 * 1024,
        windowsHide: true,
      },
      (err, stdout, stderr) => {
        if (err && !stdout) {
          reject(new Error(`Python bridge process failed (${action}): ${stderr || err.message}`));
          return;
        }
        let parsed;
        try {
          parsed = JSON.parse(stdout);
        } catch (parseErr) {
          reject(
            new Error(
              `Python bridge returned non-JSON for action=${action}: ${stdout.slice(0, 300)} | stderr=${stderr.slice(0, 300)}`,
            ),
          );
          return;
        }
        if (!parsed.ok) {
          const bridgeErr = new Error(`${parsed.error_type || 'BridgeError'}: ${parsed.error}`);
          bridgeErr.errorType = parsed.error_type || 'BridgeError';
          reject(bridgeErr);
          return;
        }
        resolve(parsed.result);
      },
    );
    child.stdin.write(inputJson, 'utf8');
    child.stdin.end();
  });
}
