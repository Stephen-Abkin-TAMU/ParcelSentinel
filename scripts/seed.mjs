#!/usr/bin/env node
// Create a resident login in D1 (and optionally a few demo events locally).
//   node scripts/seed.mjs --local  --email you@example.com [--demo]
//   node scripts/seed.mjs --remote --email you@example.com
// Prompts for the password (or reads SEED_PASSWORD). Only a PBKDF2 hash is written.
import { execFileSync } from "node:child_process";
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { hashPassword } from "../src/lib/crypto.js";

const args = process.argv.slice(2);
const flag = (name) => args.includes(`--${name}`);
const value = (name) => {
  const i = args.indexOf(`--${name}`);
  return i >= 0 ? args[i + 1] : undefined;
};

const target = flag("remote") ? ["--remote"] : ["--local", "--env", "local"];
const email = (value("email") || "").trim().toLowerCase();
if (!email.includes("@")) {
  console.error("usage: node scripts/seed.mjs (--local|--remote) --email you@example.com [--demo]");
  process.exit(1);
}

async function askPassword() {
  if (process.env.SEED_PASSWORD) return process.env.SEED_PASSWORD;
  const rl = createInterface({ input: process.stdin, output: process.stdout, terminal: true });
  rl._writeToOutput = (s) => rl.output.write(s.includes("Password") ? s : "");
  const pw = await new Promise((resolve) => rl.question("Password for the resident login: ", resolve));
  rl.close();
  process.stdout.write("\n");
  return pw;
}

const sqlString = (s) => `'${String(s).replace(/'/g, "''")}'`;
const password = await askPassword();
if (password.length < 10) {
  console.error("Use at least 10 characters.");
  process.exit(1);
}
const hash = await hashPassword(password);
const now = Date.now();
const statements = [
  `INSERT INTO users (email, password_hash, created_at) VALUES (${sqlString(email)}, ${sqlString(hash)}, ${now})
   ON CONFLICT(email) DO UPDATE SET password_hash = excluded.password_hash, failed_logins = 0, locked_until = 0;`,
];

if (flag("demo") && !flag("remote")) {
  const dir = new URL("../shared/samples/valid/", import.meta.url);
  for (const file of readdirSync(dir)) {
    const rec = JSON.parse(readFileSync(new URL(file, dir), "utf8"));
    statements.push(
      `INSERT OR IGNORE INTO events (event_id, device_id, t_start, t_end, event_class, trigger, record_json, received_at)
       VALUES (${sqlString(rec.event_id)}, ${sqlString(rec.device_id || "demo")}, ${rec.t_start}, ${rec.t_end},
               ${sqlString(rec.event_class)}, ${sqlString(rec.trigger)}, ${sqlString(JSON.stringify(rec))}, ${now});`,
    );
  }
}

const tmp = mkdtempSync(join(tmpdir(), "ps-seed-"));
const file = join(tmp, "seed.sql");
writeFileSync(file, statements.join("\n"));
try {
  execFileSync("npx", ["wrangler", "d1", "execute", "parcelsentinel-db", ...target, `--file=${file}`], { stdio: "inherit" });
  console.log(`Resident login ready for ${email.replace(/(.).*@/, "$1***@")}`);
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
