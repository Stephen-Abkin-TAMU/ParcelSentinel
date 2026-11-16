// Offline software baseline. Never opens a serial port or contacts production.
import { spawnSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, '.wrangler', 'integration');
const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
mkdirSync(output, { recursive: true });
const runId = new Date().toISOString().replace(/[:.]/g, '-');
const junit = path.join(output, `${runId}-controller.xml`);
const checks = [
  ['website', process.execPath, ['--test', '--test-reporter=tap', 'tests/auth.test.mjs', 'tests/camera.test.mjs', 'tests/device.test.mjs']],
  ['camera-bridge', python, ['-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py']],
  ['controller-and-firmware', python, ['-m', 'pytest', '-q',
    'architecture/parcelsentinel/parcelsentinel/tests', `--junitxml=${junit}`]],
];
const results = [];
for (const [name, executable, args] of checks) {
  console.log(`Running ${name}...`);
  const result = spawnSync(executable, args, {
    cwd: root, encoding: 'utf8', timeout: 180_000, maxBuffer: 8 * 1024 * 1024,
    env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1', PARCELSENTINEL_HAL: 'mock', PARCELSENTINEL_DEMO: '' },
  });
  const log = `${result.stdout || ''}\n${result.stderr || ''}\n${result.error?.message || ''}`;
  const logPath = path.join(output, `${runId}-${name}.log`);
  writeFileSync(logPath, log);
  let status = result.status === 0 && !result.error ? 'PASS' : 'FAIL';
  if (status === 'PASS' && name === 'controller-and-firmware') {
    // Missing host compiler skips firmware tests. That is incomplete evidence.
    try {
      if (/<skipped\b/.test(readFileSync(junit, 'utf8'))) status = 'INCOMPLETE';
    } catch { status = 'INCOMPLETE'; }
  }
  if (status === 'PASS' && name === 'website' && /# (?:skipped|todo) [1-9]/.test(log)) {
    status = 'INCOMPLETE';
  }
  results.push({ name, status, exitCode: result.status, log: path.relative(root, logPath) });
  console.log(`${status}: ${name} (${path.relative(root, logPath)})`);
}
const revision = spawnSync('git', ['rev-parse', 'HEAD'], { cwd: root, encoding: 'utf8' });
const report = {
  generatedAt: new Date().toISOString(), commit: revision.stdout?.trim() || null,
  scope: 'Offline software tests only; physical hardware and production are unverified.',
  results,
};
writeFileSync(path.join(output, 'latest.json'), JSON.stringify(report, null, 2) + '\n');
console.log('Report: .wrangler/integration/latest.json');
process.exitCode = results.every(r => r.status === 'PASS') ? 0 : 1;
