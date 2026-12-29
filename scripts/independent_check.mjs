#!/usr/bin/env node
// Independent conformance check using Ajv (JSON Schema draft 2020-12) with
// ajv-formats (date-time only). CI-only cross-check; not a runtime dependency.
//
// Usage: node scripts/independent_check.mjs [--schema-dir ../precono-schema] [--vectors-dir vectors]

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
let schemaDir = path.resolve(root, "..", "precono-schema");
let vectorsDir = path.join(root, "vectors");
for (let i = 0; i < args.length; i += 1) {
  if (args[i] === "--schema-dir") schemaDir = path.resolve(args[++i]);
  else if (args[i] === "--vectors-dir") vectorsDir = path.resolve(args[++i]);
}

const TARGETS = {
  diagnostic: "diagnostic.schema.json",
  location: "location.schema.json",
  channel: "channel.schema.json",
  log_event: "log_event.schema.json",
  diagnostics: "diagnostics.schema.json",
  provenance: "provenance.schema.json",
  stream_envelope: "stream_envelope.schema.json",
  policy: "policy.schema.json",
  profile: "profile.schema.json",
};
const LINT_KEYWORDS = new Set(["namespace", "const"]);

const ajv = new Ajv2020({ allErrors: true, strict: false, validateFormats: true });
addFormats(ajv, ["date-time"]);

const schemaPath = fs.existsSync(path.join(schemaDir, "schema"))
  ? path.join(schemaDir, "schema")
  : schemaDir;
const docs = {};
for (const name of fs.readdirSync(schemaPath).sort()) {
  if (!name.endsWith(".json")) continue;
  const doc = JSON.parse(fs.readFileSync(path.join(schemaPath, name), "utf8"));
  docs[name] = doc;
  if (doc.$schema && doc.$id) ajv.addSchema(doc);
}

function loadVectors(name) {
  return JSON.parse(fs.readFileSync(path.join(vectorsDir, `${name}.json`), "utf8"));
}

function validatorFor(target) {
  const file = TARGETS[target];
  if (!file) throw new Error(`unknown target ${target}`);
  const validate = ajv.getSchema(docs[file].$id);
  if (!validate) throw new Error(`no ajv schema for ${file}`);
  return validate;
}

function errorPairs(errors) {
  const pairs = new Set();
  for (const err of errors || []) {
    const base = err.instancePath || "";
    if (err.keyword === "required") {
      pairs.add(`${base}/${err.params.missingProperty}|required`);
    } else if (err.keyword === "additionalProperties") {
      pairs.add(`${base}/${err.params.additionalProperty}|additionalProperties`);
    } else {
      pairs.add(`${base}|${err.keyword}`);
    }
  }
  return pairs;
}

function detectMessageTarget(message) {
  if (!message || typeof message !== "object" || Array.isArray(message)) return null;
  if ("diagnostics" in message) return "diagnostics";
  if ("severity" in message || "code" in message) return "diagnostic";
  if ("channel" in message || "timestamp" in message) return "log_event";
  if ("name" in message || ("level" in message && "source" in message)) return "channel";
  return null;
}

function validatePairs(target, value) {
  const validate = validatorFor(target);
  const ok = validate(value);
  const pairs = errorPairs(ok ? [] : validate.errors);
  if (target === "stream_envelope" && value && typeof value === "object" && "message" in value) {
    const messageTarget = detectMessageTarget(value.message);
    if (!messageTarget) {
      pairs.add("/message|type");
    } else {
      const validateMessage = validatorFor(messageTarget);
      const messageOk = validateMessage(value.message);
      for (const pair of errorPairs(messageOk ? [] : validateMessage.errors)) {
        pairs.add(`/message${pair}`);
      }
    }
  }
  return pairs;
}

const toPair = (entry) => `${entry.pointer}|${entry.keyword}`;
const failures = [];
let checked = 0;

for (const name of ["valid", "roundtrip", "unmapped", "jsonld"]) {
  for (const kase of loadVectors(name).cases || []) {
    checked += 1;
    const pairs = validatePairs(kase.target, kase.input);
    if (pairs.size > 0) {
      failures.push(`${kase.id}: expected valid, ajv reported ${[...pairs].sort().join(", ")}`);
    }
  }
}

for (const kase of loadVectors("invalid").cases || []) {
  checked += 1;
  const expected = new Set(kase.errors.map(toPair));
  const pairs = validatePairs(kase.target, kase.input);
  if (pairs.size === 0) {
    failures.push(`${kase.id}: expected invalid, ajv reported no errors`);
    continue;
  }
  const missing = [...expected].filter((pair) => !pairs.has(pair));
  if (missing.length > 0) {
    failures.push(`${kase.id}: ajv missing expected errors ${missing.sort().join(", ")}`);
  }
}

const profilesDoc = loadVectors("profiles");
let skipped = 0;
for (const kase of profilesDoc.cases || []) {
  const mode = kase.validate;
  if (mode === "profile") {
    checked += 1;
    const profile = typeof kase.profile === "string" ? profilesDoc.profiles[kase.profile] : kase.profile;
    const validate = validatorFor("profile");
    const ok = validate(profile);
    const pairs = errorPairs(ok ? [] : validate.errors);
    const expected = new Set(kase.errors.map(toPair));
    if (expected.size === 0) {
      if (pairs.size > 0) {
        failures.push(`${kase.id}: expected valid profile, ajv reported ${[...pairs].sort().join(", ")}`);
      }
    } else {
      const schemaExpected = [...expected].filter((pair) => !LINT_KEYWORDS.has(pair.split("|").pop()));
      const missing = schemaExpected.filter((pair) => !pairs.has(pair));
      if (missing.length > 0) {
        failures.push(`${kase.id}: ajv missing expected profile errors ${missing.sort().join(", ")}`);
      }
    }
  } else if (mode === "registry") {
    skipped += 1;
  }
}

if (failures.length > 0) {
  console.log(`independent_check.mjs (ajv): ${failures.length} failure(s)`);
  for (const failure of failures.slice(0, 50)) console.log(`  - ${failure}`);
  process.exit(1);
}
console.log(
  `independent_check.mjs (ajv): OK (${checked} cases checked, ${skipped} registry cases skipped as runtime semantics)`,
);
