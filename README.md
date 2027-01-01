# Precono conformance testsuite

Shared cross-runtime test vectors for **Precono** schema 0.3.0.

Every Precono runtime (`precono-rs`, `precono-ruby`, `precono-python`,
`precono-ts`, `precono-go`) consumes this repository as a `testsuite/` submodule
and runs the same vectors against its public API. A new vector added here must
pass in every runtime.

## Layout

| Path | Content |
|---|---|
| `manifest.json` | Suite version, schema version, and the index of vector files. |
| `vectors/valid.json` | Inputs that must validate and parse. |
| `vectors/invalid.json` | Inputs that must fail validation with the listed errors. |
| `vectors/roundtrip.json` | `parse(input) -> serialize` must equal `output` (and be idempotent). |
| `vectors/unmapped.json` | Unknown-field capture in `unmapped` and write-back on serialize. |
| `vectors/enums.json` | Accepted / rejected values for the shared enums. |
| `vectors/profiles.json` | Profile fragment validation and profile-registry validation. |
| `vectors/jsonld.json` | Messages carrying JSON-LD keywords (`@context`, `@type`, `@id`) round-trip as first-class fields. |
| `vectors/canonical.json` | RFC 8785 (JCS) canonical JSON goldens. |
| `vectors/projections.json` | Golden SARIF, LSP, LSP code-action and OTLP projection outputs. |
| `vectors/derived.json` | Golden derived computations: content keys, baselines, multiplicity, profile digests, attestations, code resolution, profile descriptions. |
| `vectors/policy.json` | Policy evaluation goldens (`evaluate_policy` / `apply_policy`). |
| `vectors/stream.json` | Stream helper goldens (`encode_stream`, `decode_stream`, env discovery). |
| `vectors/federation.json` | Federation helpers: schema-version negotiation and signed-profile trust status. |
| `vectors/fixes.json` | Machine-applicable fix applier goldens (`apply_fixes`). |
| `vectors/agent.json` | Agent context projection goldens (`to_agent_context`). |
| `vectors/migrate.json` | Schema migration goldens (`migrate`). |
| `vectors/ci_outputs.json` | CI-native projections: GitHub Actions annotations, JUnit XML, Checkstyle XML, Code Climate JSON. |
| `vectors/sarif_import.json` | SARIF 2.1.0 ingestion goldens (`from_sarif`). |
| `scripts/check_vectors.rb` | Structural sanity check of the vector files. |

## Runtime contract

### Validation errors

Every validation problem is reported as an object with:

- `pointer` — a JSON Pointer (RFC 6901) into the validated input, relative to its
  root (`""` is the root itself). For a missing required property the pointer is
  the pointer of the **missing property** (e.g. `/code`, `/diagnostics/1/severity`).
- `keyword` — the JSON Schema keyword that failed (`type`, `required`, `enum`,
  `pattern`, `minLength`, `minimum`, `maximum`, `minProperties`, `format`,
  `additionalProperties`), or one of the Precono extension keywords (`namespace`,
  `const`, `unregistered_source`, `undeclared_extension`, `unknown_code`,
  `deprecated_code`).
- `message` — optional human-readable text.

Invalid cases list the `(pointer, keyword)` pairs a runtime **must** include in
its error list; additional errors are allowed.

### Schema validation subset

Validation is driven by the schema files in
[`precono-schema`](https://github.com/precono/precono-schema) (loaded from the
`schema/` submodule). The keywords used by Precono schemas:

| Keyword | Behaviour |
|---|---|
| `type` | JSON types `object`, `array`, `string`, `integer`, `number`, `boolean`, `null`. A type failure stops descent into that value. |
| `required` | A missing property is an error at the property pointer with keyword `required`. Presence with a `null` value is a `type` error, not `required`. |
| `properties` | Validate present properties. |
| `additionalProperties` | `true`/absent: allowed; `false`: error at the extra property pointer with keyword `additionalProperties`; schema: validate each extra property against it. |
| `items` | Validate each array item at `<pointer>/<index>`. |
| `enum` | Value not in the list → `enum`. |
| `pattern` | ECMA-262 regex, **search** (unanchored) semantics. |
| `minLength` | String length lower bound. |
| `minimum` | Numeric lower bound. |
| `maximum` | Numeric upper bound. |
| `minProperties` | Object size lower bound. |
| `format: date-time` | **Enforced**: RFC 3339 timestamp matching `^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})$`. Other `format` values (`uri-reference` on `Location.artifact`) are annotations only. |
| `$ref: "<file>.schema.json"` | Resolve relative to the schema directory and validate against that schema; the referenced document becomes the root for fragment refs. |
| `$ref: "#/$defs/<name>"` | Resolve the JSON Pointer fragment against the root schema document and validate against that subschema. |

### Targets

`target` names the schema to validate against: `diagnostic`, `location`,
`channel`, `log_event`, `diagnostics`, `provenance`, `stream_envelope`,
`policy`.

**Target dispatch.** The message target of a JSON object is detected by this
rule, in order:

1. `diagnostics` key present → `diagnostics`;
2. `severity` or `code` key present → `diagnostic`;
3. `channel` or `timestamp` key present → `log_event`;
4. `name` key present, or `level` and `source` keys present → `channel`;
5. otherwise no message target.

**Stream envelope target.** Validating a `stream_envelope` validates the
envelope against `stream_envelope.schema.json`, then validates `message`
against its message target by the dispatch rule above. Errors inside `message`
are reported at `/message/<pointer>`. A `message` that matches no target (or
is not an object) is a `type` violation at `/message`.

**CLI document target.** `precono validate FILE` detects the target of a
document by this rule, in order:

1. `message` is an object and none of `diagnostics`, `code`, `severity`,
   `name`, `level`, `source` is present → `stream_envelope` (an envelope may
   carry `timestamp` or `correlation_id`, so it is checked first);
2. else the message target above;
3. else `tool` or `input_digest` present → `provenance`;
4. else any of `filter`, `routing`, `escalations`, `suppressions`, `sampling`,
   `budget` present → `policy`;
5. else the document target cannot be determined (exit 1).

### Parse / serialize model semantics

A runtime exposes frozen value objects for `Diagnostic`, `Location`, `Channel`,
`LogEvent` and `Diagnostics`.

- **Defaults.** `schema_version` is optional on input; parsing materialises
  `"0.3.0"` when absent. Serialization always writes `schema_version`.
- **Optionals.** Absent optional attributes stay absent; present empty arrays
  (e.g. `notes: []`) stay present. Optional attributes are never serialized as
  `null`.
- **`unmapped`.** Unknown top-level fields are captured into the model's
  `unmapped` map. An explicit input `unmapped` object is merged into the same
  map. On serialization, `unmapped` entries are written back as **top-level**
  fields; the literal `unmapped` key never appears on the wire. If an unmapped
  key collides with a declared attribute, the declared attribute wins. A
  `Location` carries its own `unmapped` map the same way (namespaced extension
  attributes such as `metanorma.element_id` survive parse and serialize).
- **Location 0.2.** `Location` is the abstract locator: `artifact` (RFC 3986
  URI reference), `range` of positions (`offset` 0-based Unicode scalar values;
  `line`/`column` 1-based; at least one coordinate per position), `pointer` and
  `pointer_scheme`, `symbol`, `context`, plus profile extension attributes
  keyed `<profile>.<attribute>` (the dot form; e.g. `metanorma.element_id`).
  Unknown fields of nested locations are preserved.
- **JSON-LD keywords.** `@context`, `@type` and `@id` are declared properties,
  not unknown fields: parsing keeps them as first-class attributes (they never
  land in `unmapped`) and serialization writes them back unchanged. The
  `jsonld` vectors pin this: `input` validates, parses and serializes to
  `output`.
- **Recursion.** `Diagnostics` parsing applies the same defaults and `unmapped`
  rules to each `Diagnostic` item.
- **0.3.0 attributes.** `Diagnostic.fix` and `Diagnostic.classification`,
  `Channel.classification`, `LogEvent.classification` and
  `Diagnostics.provenance` are first-class declared attributes: they are
  schema-validated, never land in `unmapped`, and are preserved on parse and
  written on serialize. Unknown fields *inside* `fix` (or `provenance`) stay
  inside that attribute; they are not promoted to the parent's `unmapped`.
- **StreamEnvelope.** `target: "stream_envelope"` objects are parsed and
  serialized with the same rules: envelope `schema_version` defaults to
  `"0.3.0"` and is always serialized; the envelope's unknown top-level fields
  are captured in the envelope `unmapped` map and written back at envelope top
  level; `message` is parsed into its model type (so a message without
  `schema_version` also gains the default on serialization) and its unknown
  fields belong to the message's own `unmapped`; envelope `@context`, `@type`
  and `@id` are first-class envelope attributes.
- **Round-trip.** `parse(input)` followed by `serialize` deep-equals `output`
  (key order is irrelevant; JSON objects compare by members). Serializing the
  parsed `output` again is idempotent.

### Canonical JSON (`vectors/canonical.json`)

Every runtime exposes an RFC 8785 JSON Canonicalization Scheme (JCS) entry point
(`Precono.canonical_json` in Ruby, `precono::canonical_json` in Rust,
`precono.canonical_json` in Python, `canonicalJson` in TypeScript). For each
canonical case, `canonical(input)` must equal `output` byte for byte:

- object keys sorted by UTF-16 code units (`"a" < "𝄞" < "＀"`);
- ECMAScript number formatting (`1e+21`, `1e-7`, `0.000001`, `0` for `-0`),
  with every number treated as an IEEE 754 double per the ECMAScript data
  model: integers outside the exact double range (|n| > 2^53) round to the
  nearest double (`12345678901234567890` → `12345678901234567000`,
  `9007199254740993` → `9007199254740992`);
- minimal JSON string escaping (control characters as lowercase `\u00xx`, `"`,
  `\`, `\b`, `\f`, `\n`, `\r`, `\t`; other characters literal).

### Enum vocabularies

The runtime exposes the schema's enum values as constants (`severity`,
`level`, `status`, `classification`, `applicability`). Each enum case lists
`accepted` (the exact runtime set) and `rejected` values; a rejected value
placed in its natural attribute (severity / status / classification on a
Diagnostic, level on a Channel or LogEvent, classification on a Channel or
LogEvent, applicability in `Diagnostic.fix.applicability`) must fail
validation with keyword `enum`.

### Profile validation (`validate: profile`)

1. Validate the fragment against `schema/profile.schema.json`.
2. Apply the namespace lint rules:
   - a code must start with `source` uppercased plus `_` or an entry of
     `code_prefixes` → `/codes/<CODE>` `namespace`;
   - an extension key must be `<profile>.<attribute>` → `/extensions/<key>`
     `namespace`;
   - a channel's first name segment must equal `source` or `profile` →
     `/channels/<index>/name` `namespace`;
   - a channel's `source` must equal the profile's `source` →
     `/channels/<index>/source` `const`.

In `profiles.json`, a case's `profile` is either a string key into the
top-level `profiles` map or an inline profile object.

### Registry validation (`validate: registry`)

`validate_with_registry(target, input, profiles)`:

1. Run `validate(target, input)` and keep its errors.
2. Build the registry from the profiles: `source → profile`, allowed code
   prefixes per source (`code_prefixes` plus the implicit `SOURCE_`), and the
   merged extension declarations (`<profile>.<attribute> → {type, ...}`).
3. For a `diagnostic` input:
   - `source` must be a registered profile source → `/source`
     `unregistered_source` (skip the code check when it is not);
   - `code` must start with an allowed prefix of that source → `/code`
     `namespace`;
   - for each `metadata` key matching `^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$`:
     - must be declared in the merged extension declarations → `/metadata/<key>`
       `undeclared_extension`;
     - its JSON value type must match the declared `type` (JSON types `string`,
       `integer`, `number`, `boolean`, `object`, `array`) → `/metadata/<key>`
       `type`.
   - plain (unnamespaced) metadata keys are free-form and never rejected.
   - for the `location` object's unknown fields: each key matching
     `^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$` (extension keys are the dot form
     `<profile>.<attribute>`):
     - must be declared in the merged extension declarations → `/location/<key>`
       `undeclared_extension`;
     - its JSON value type must match the declared `type` → `/location/<key>`
       `type`.
   - plain (unnamespaced) location fields are free-form and never rejected.
4. **Strict mode** (`strict: true`; a registry case carries `"strict": true`).
   Non-strict behavior is unchanged. In strict mode, for a `diagnostic` input
   whose `source` has a registered profile that declares a non-empty `codes`
   map:
   - declared codes = the keys of the profile's `codes` map plus every `aliases`
     entry of every code entry;
   - a `code` not declared and not an alias → `/code` `unknown_code`;
   - a `code` that resolves (itself or as an alias) to an entry with
     `deprecated: true` → `/code` `deprecated_code`.
   A profile without a non-empty `codes` map adds no strict errors.

In `profiles.json`, registry cases name their profiles in `profile_refs` and
set `"strict": true` for strict-mode cases.


## Projections (`vectors/projections.json`)

Each case names a `target` (`sarif`, `lsp`, `lsp_code_actions`, `otlp`), an
`input` Diagnostics payload (`{"diagnostics": [...]}`), an optional `documents`
map (`{"<artifact URI>": "<text>"}`) and a golden `output` object/array.

- **`to_sarif(diagnostics)`** — SARIF 2.1.0:
  `{"$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0", "runs": [{"tool": {"driver": {"name": "precono", "informationUri": "https://www.precono.org", "rules": [...]}}, "results": [...]}]}`.
  Rules: one per distinct `code` in order of first appearance,
  `{"id": code, "shortDescription": {"text": <message of the first diagnostic with that code>}}`.
  Each result: `ruleId` = code; `level` error→`error`, warning→`warning`,
  info/hint→`note`; `message` `{"text": message}`; `partialFingerprints`
  `{"precono/v1": content_key(diagnostic)}` (no input digest);
  `locations` present only when `location` is present, one entry
  `{"physicalLocation": {...}}` with `artifactLocation` `{"uri": artifact}`
  when `artifact` is present and `region` when `range` has any line/column
  (`startLine`, `startColumn`, `endLine`, `endColumn`, only those present);
  `fixes` present only when `fix` is present:
  `[{"artifactChanges": [{"artifactLocation": {"uri": ...}, "replacements": [{"deletedRegion": region, "insertedContent": {"text": replacement or ""}}]}]}]`,
  one artifactChange per edit, artifact from the edit location falling back to
  the diagnostic location (edits with no resolvable artifact are skipped;
  omit `fixes` when none remain; `deletedRegion` included when the edit range
  has line/column).
- **`to_lsp(diagnostics, documents = {})`** — array of LSP 3.17 Diagnostic
  objects for diagnostics whose `location` has a `range` (others are omitted):
  `{"range": {"start": {"line": n, "character": n}, "end": {...}}, "severity": 1|2|3|4, "code": code, "source": source, "message": message}`
  with error→1, warning→2, info→3, hint→4. Position conversion: when
  `documents[location.artifact]` text is given and the position has `offset`,
  compute 0-based line and 0-based UTF-16 code-unit character from the offset
  over the text with LF normalisation (`\r\n` and `\r` → `\n`; the offset
  counts Unicode scalar values); else when the position has `line`, line =
  line − 1 and character = (column or 1) − 1; else line 0, character 0.
- **`to_lsp_code_actions(diagnostics, documents = {})`** — for each diagnostic
  with a `fix` (in diagnostic order) that yields at least one edit with an
  artifact and a range:
  `{"title": "Apply fix for <code>", "kind": "quickfix", "edit": {"changes": {"<artifact>": [{"range": ..., "newText": replacement or ""}]}}}`.
  Edits without an artifact (or without a range) are skipped; artifacts keep
  first-appearance order; ranges convert as in `to_lsp`.
- **`to_otlp(diagnostics)`** — OTLP JSON logs:
  `{"resourceLogs": [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "precono"}}]}, "scopeLogs": [{"scope": {"name": "precono"}, "logRecords": [...]}]}]}`.
  Each LogRecord: `severityNumber`/`severityText` error→17/`ERROR`,
  warning→13/`WARN`, info→9/`INFO`, hint→5/`DEBUG`; `body` `{"stringValue": message}`;
  `attributes` in this order, only when present:
  `precono.code`, `precono.severity`, `precono.source`,
  `precono.correlation_id` (stringValue),
  `precono.location.artifact`, `precono.location.pointer`,
  `precono.location.pointer_scheme`, `precono.location.symbol` (stringValue),
  `precono.location.range.start.offset|line|column` and
  `precono.location.range.end.offset|line|column` (intValue as a JSON string,
  e.g. `{"intValue": "1200"}`; order offset, line, column).

## Derived computations (`vectors/derived.json`)

Each case has an `operation` and an `output`.

- **`content_key`** — `content_key(diagnostic, input_digest = nil)` is the
  lowercase hex SHA-256 of the RFC 8785 canonical JSON of an object holding
  `code` (always), `input_digest` (only when given) and `location` (only when
  the diagnostic has one).
- **`filter_by_artifacts`** — `filter_by_artifacts(diagnostics, artifacts)`
  keeps diagnostics whose `location.artifact` is in `artifacts`.
- **`baseline_diff`** — `Baseline#diff(diagnostics, input_digest = nil)` →
  `{"new": [sorted keys], "resolved": [sorted keys], "unchanged": [sorted keys], "counts": {key: run_count}}`.
  A `Baseline` is the JSON document
  `{"schema_version": "0.3.0", "keys": {"<hex>": <count>}}`; new = run keys
  absent from the baseline, resolved = baseline keys absent from the run,
  unchanged = in both, counts = every run key with its occurrence count.
- **`baseline_update`** — `Baseline#update(diagnostics, input_digest = nil)` →
  new baseline whose `keys` are the run keys with their run counts (baseline
  keys absent from the run are dropped).
- **`escalate_multiplicity`** — `escalate_multiplicity(diagnostics, input_digest = nil)`
  returns the diagnostics in input order with severity escalated one step per
  additional occurrence of the same content key, capped at `error`
  (`hint < info < warning < error`; count 1 unchanged, count 2 +1 step, …).
- **`profile_digest`** — `profile_digest(profile)` is the lowercase hex SHA-256
  of the canonical JSON of the profile object with the top-level `signature`
  member removed (same digest with or without a signature).
- **`attestation`** — `attestation(diagnostics, tool: {name, version?}, input_digest)`:
  `{"_type": "https://in-toto.io/Statement/v1", "subject": [{"name": "precono-diagnostics", "digest": {"sha256": <hex of canonical JSON of the serialized Diagnostics payload>}}], "predicateType": "https://precono.org/attestation/v1", "predicate": {"tool": tool, "schema_version": "0.3.0", "input_digest": {"algorithm": "sha256", "value": input_digest}, "diagnostic_count": n, "content_keys": [sorted content_key(d) for each diagnostic]}}`.
- **`resolve_code`** — `Registry#resolve_code(code)` returns the canonical code
  (entry key) for a declared code or one of its `aliases`, else `nil`.
- **`describe_profile`** — `describe_profile(profile)` returns
  `{"profile", "profile_version" (declared or "0.3.0"), "source", "schema_version", "codes": [sorted keys], "channels": [channel names in declared order], "extensions": [sorted keys], "code_prefixes": [...]}`.

## Policy evaluation (`vectors/policy.json`)

Each case has `operation` (`evaluate_policy` or `apply_policy`), the `policy`
object, the message(s) and `now` (RFC 3339 string).

- **Selectors.** A selector is `.`-separated segments, each `*` or a literal
  matching `[A-Za-z_][A-Za-z0-9_]*`. It matches a name when its segment count
  is ≤ the name's and each segment is `*` or equal to the corresponding name
  segment. Candidate names: Diagnostic `[code, source]`, LogEvent
  `[channel, first segment of channel]`, Channel `[name, source]`, else `[]`.
  Among matching selectors the most specific wins (most segments; ties: last).
- **Filter** (`selector=level` rules, comma-separated): effective level is the
  diagnostic's (escalated) severity mapped `hint→debug, info→info,
  warning→warn, error→error`, or the LogEvent `level`. If a rule matches and
  its threshold is above the effective level the message is filtered
  (`emit: false`, `reason: "filter"`). No match → passes.
- **Routing** (`selector=>sink` rules, comma-separated): `sinks` is `[sink]`
  of the most specific matching rule, or `[]`.
- **Escalations** (`{selector, severity}`): most specific matching entry;
  promote a diagnostic's severity only if strictly higher
  (`hint < info < warning < error`). Escalation is applied before the filter.
- **Suppressions** (`{selector, owner, expires, reason?}`): a matching entry
  whose `expires` is ≥ `now` (instant comparison) suppresses the message.
  Expired entries are ignored.
- **Order of checks:** filter → suppression → sampling; `reason` is the first
  failing check (`"filter"`, `"suppression"`, `"sampling"`) or `null`.
- **Sampling** (`rate`): `v` = first 8 hex characters of
  `SHA-256(canonical JSON of the input message object)` as big-endian uint32;
  emit iff `v / 4294967296.0 < rate`.
- **Decision:** `{"emit": bool, "sinks": [...], "severity": <Diagnostic effective severity after escalation, else null>, "reason": <string or null>}`.
- **apply_policy(policy, messages, now):** one decision per message in order;
  at most `budget.max` decisions may have `emit: true`; later otherwise-emitting
  messages get `emit: false, reason: "budget"`.

## Stream helpers (`vectors/stream.json`)

Each case has an `operation` and an `output`.

- **`encode_stream(messages, process: nil, correlation_id: nil, timestamp: nil, start_seq: 0)`**
  — LF-terminated JSONL, one canonical JSON (RFC 8785) envelope per message:
  `{"schema_version": "0.3.0", "seq": <start_seq + index>, "timestamp": ..., "correlation_id": ..., "process": ..., "message": <serialized message>}`
  (options included only when given; `timestamp` defaults to the current UTC
  time). The decision object of the vectors supplies `options` for these
  arguments.
- **`decode_stream(jsonl)`** — array of parsed envelope objects (serialized
  models; defaults materialised, unknown envelope fields back at top level,
  message unknown fields back at message top level); blank lines are ignored;
  invalid lines raise a validation error.
- **`sink_from_env(env)`** — `PRECONO_ENDPOINT` if set and non-empty, else
  `PRECONO_SINK` if set and non-empty, else `"jsonl://stdout"`.
- **`correlation_id_from_env(env)`** — `PRECONO_CORRELATION_ID` if set and
  non-empty; else the trace-id (field 2) of `TRACEPARENT` when it has the
  4-field `00-<32 hex trace-id>-<16 hex span-id>-<flags>` form; else `nil`.

## Federation helpers (`vectors/federation.json`)

Each case has an `operation` and an `output`.

- **`negotiate_schema(offered, supported)`** — `offered` and `supported` are
  arrays of schema-version strings. Entries that do not match
  `^[0-9]+\.[0-9]+\.[0-9]+$` are ignored. Compatibility is by
  `<major>.<minor>`; the result is the highest common `<major>.<minor>` compared
  numerically (`0.10` > `0.9`), formatted `"<major>.<minor>"`, or `null` when
  no version overlaps.
- **`profile_trust(profile, trusted_keys, revoked_keyids)`** — returns one of:
  `unsigned` (profile has no `signature` object), `revoked` (signature `keyid`
  is listed in `revoked_keyids`), `unknown_key` (keyid absent from
  `trusted_keys`), `digest_mismatch` (`profile_digest(profile)` differs from
  `trusted_keys[keyid]`, compared case-insensitively), or `trusted`. The
  precedence is exactly that order. `trusted_keys` maps keyid to an expected
  hex `profile_digest`; `revoked_keyids` is an array of keyids. Cryptographic
  signature verification is out of scope of the data model: the pinned digest
  is the trust anchor.

## Fix applier (`vectors/fixes.json`)

Each case has `sources` (artifact string -> text), `diagnostics` (array of
Diagnostic values), an optional boolean `unsafe` (default `false`), and an
`output` object.

- **`apply_fixes(sources, diagnostics, unsafe = false)`** — returns
  `{"sources": {<every input artifact>: <resulting text>}, "applied": n, "skipped": n}`.
  Diagnostics are processed in array order and each `fix.edits` entry in order.
  An edit is applied only when `fix.applicability` is `safe`, or `unsafe` when
  the `unsafe` flag is true (`manual` is never applied); its `location` has an
  `artifact` present in `sources`; and its `range` uses offsets (`start.offset`,
  `end.offset`, integers counting Unicode scalar values, `0 <= start <= end <= text length`).
  Line/column-only ranges are skipped. An absent or empty `replacement` deletes
  the half-open range. An edit that overlaps an already accepted edit on the
  same artifact (`start < other.end && other.start < end`, or `start == other.start`)
  is skipped. `applied` counts accepted edits; `skipped` counts rejected edits
  (manual, unsafe-when-not-enabled, unknown artifact, unsupported range,
  out-of-range and conflicting edits). Diagnostics without `fix` or with empty
  `edits` count towards neither. Accepted edits are applied to the Unicode
  scalar sequence of the source text.
- **CLI (`precono fix`)** — `precono fix [--unsafe] [--in-place] DIAGNOSTICS_FILE ARTIFACT_FILE...`.
  `DIAGNOSTICS_FILE` is either a Diagnostics payload or a JSON array of
  diagnostics; each `ARTIFACT_FILE` is read as UTF-8 and keyed by its path as
  given on the command line. The command prints the canonical JSON of the
  result plus a newline; with `--in-place` it also rewrites each changed
  artifact file. Exit codes: `0` success, `1` parse error, `2` usage/IO error.

## Agent context (`vectors/agent.json`)

Each case has `diagnostics` (array of Diagnostic values), `budget` (integer or
`null`) and `output` (string).

- **`to_agent_context(diagnostics, budget = null)`** — deterministic text:
  - header line `precono diagnostics: <shown> of <total>\n`;
  - one block per shown diagnostic, in input order:
    `- [<severity>] <code>: <message>\n` (CR and LF in `message` are replaced by a space);
    optional `  at <artifact><position>\n` line when `location` is present
    (`artifact`, or `<unknown>` when absent/empty; `<position>` is `:<line>:<column>`
    when `range.start.line` is present, appending `:<column>` only when
    `range.start.column` is present, else `+<offset>` when
    `range.start.offset` is present, else empty);
    optional `  fix(<applicability>): <rationale>\n` line when `fix` is present
    with a string `applicability` (without `: <rationale>` when `rationale` is
    absent or empty).
  - `budget`: when `null`, all diagnostics are shown. Otherwise tokens are
    `ceil(length_in_Unicode_scalar_values / 4)` = `(chars + 3) / 4` integer
    division; the shown count is the largest `k` in `0..total` such that the
    rendered text for `k` shown diagnostics fits `budget`; if none fits,
    `k = 0` (the header is always rendered).

## Schema migration (`vectors/migrate.json`)

Each case has an `input` document and its migrated `output`.

- **`migrate(document)`** — returns a deep-copied migrated document:
  - every object whose `schema_version` is a string matching `^0\.[12]\.[0-9]+$`
    gets `"schema_version": "0.3.0"`;
  - a Location object is migrated when it is the value of a `location` member
    (at any depth: diagnostics, related diagnostics, `fix.edits`, stream
    envelope messages) or when the document root is a location object (it has
    at least one of `document`, `element_id`, `line`, `column`, `span` and its
    keys are location attributes, JSON-LD keywords, `unmapped` or
    dot-namespaced extension keys):
    - `document` -> `artifact` (kept unchanged if `artifact` is already present);
    - `element_id` -> `pointer` plus `pointer_scheme: "element-id"` (kept unchanged if `pointer` is already present);
    - `span` `{"start": <int>, "end": <int>}` -> `range: {"start": {"offset": <start>}, "end": {"offset": <end>}}`;
    - `line`/`column` (integers) -> `range` whose `start` and `end` are the same position object holding the present coordinates;
    - the legacy keys `document`, `element_id`, `line`, `column`, `span` are removed;
      if both `span` and `line`/`column` are present, `span` wins; other
      attributes are preserved.
  - objects that are not locations (for example a `metadata` map containing a
    `document` key) are traversed but their keys are never rewritten.
- **CLI (`precono migrate`)** — `precono migrate FILE` prints the canonical
  JSON of the migrated document plus a newline. Exit codes: `0` success, `1`
  parse error, `2` usage/IO error.

## CI-native outputs (`vectors/ci_outputs.json`)

Each case has an `operation`, `diagnostics` (array of Diagnostic values) and an
`output` string. All formats iterate diagnostics in input order and emit LF
line endings.

- **`to_github_annotations(diagnostics)`** — one line per diagnostic:
  `::<command> <props>::<message>\n`, command `error` (severity `error`),
  `warning` (`warning`) or `notice` (`info`/`hint`); props are comma-separated
  `key=value` in the order `file` (`location.artifact`), `line` and `col`
  (`location.range.start.line`/`.column`, when integers), `title` (`code`);
  message escapes `%`, CR, LF as `%25`, `%0D`, `%0A`; property values also
  escape `:` as `%3A` and `,` as `%2C`. Empty input -> empty string.
- **`to_junit(diagnostics)`** — XML:
  `<testsuite name="precono" tests="<N>" failures="<errors>" skipped="<non-errors>">`
  then per diagnostic `  <testcase classname="<artifact or precono>" name="<code>">`,
  error diagnostics containing
  `    <failure message="<message>" type="<severity>"><location></failure>`,
  non-error diagnostics `    <skipped message="<message>"/>`, `  </testcase>`,
  and `</testsuite>`; `<location>` is `artifact[:line[:col]]` using
  `location.artifact` and `location.range.start`, otherwise empty; escape
  `& < > " '` as `&amp; &lt; &gt; &quot; &apos;`. Empty input is
  `<testsuite name="precono" tests="0" failures="0" skipped="0">\n</testsuite>\n`.
- **`to_checkstyle(diagnostics)`** — XML:
  `<?xml version="1.0" encoding="utf-8"?>` then `<checkstyle version="4.3">`,
  one `  <file name="<artifact or empty>">` per diagnostic containing
  `    <error line=".." column=".." severity="<severity>" message="<message>" source="precono.<code>" />`
  (line/column attributes only when `location.range.start.line`/`.column` are
  integers), then `  </file>`, then `</checkstyle>`; XML escaping as above.
- **`to_codeclimate(diagnostics)`** — RFC 8785 canonical JSON of an array of
  Code Climate issues plus a trailing newline: each issue
  `{"type": "issue", "check_name": <code>, "description": <message>, "categories": ["Bug"] for error else ["Style"], "severity": error->"major", warning->"minor", else "info", "location": {"path": <artifact or "">, "lines": {"begin": <line or 1>, "end": <line or 1>}}, "fingerprint": content_key(diagnostic)}`;
  empty input -> `[]\n`.

## SARIF 2.1.0 ingestion (`vectors/sarif_import.json`)

Each case has an `input` (a SARIF 2.1.0 log object, or an array of logs) and an
`output` Diagnostics payload
`{"schema_version": "0.3.0", "diagnostics": [...]}`.

- **`from_sarif(sarif)`** — ingest SARIF 2.1.0 logs into Precono diagnostics.
  An array input is processed in order as concatenated logs; non-object entries
  and logs without a `runs` array contribute nothing. Each run is processed in
  order, each result in order.
- **Source** — normalized from `run.tool.driver.name` (fallback `sarif`):
  lowercase ASCII alphanumerics, each run of other characters collapsed to
  `_`, leading/trailing `_` trimmed; if empty or not starting with `a-z`,
  prefix `sarif_` (or use `sarif` when empty).
- **Code** — from `result.ruleId`, else the `rules[result.ruleIndex].id`, else
  `SARIF_UNKNOWN`: uppercase ASCII alphanumerics, each run of other characters
  collapsed to `_`, trimmed; if empty use `SARIF_UNKNOWN`; if not starting with
  `A-Z`, prefix `SARIF_`. When the raw rule id differs from the normalized
  code, the diagnostic carries `metadata.sarif_rule_id` with the raw value.
- **Kind** — results with `kind` equal to `pass` or `notApplicable` are
  skipped; all other kinds are included.
- **Severity** — from `result.level`, else
  `rules[ruleIndex].defaultConfiguration.level`, else `warning`:
  `error` -> `error`, `warning` -> `warning`, `note` -> `info`,
  `none` -> `hint`; unknown levels become `warning`.
- **Message** — first non-empty string among `result.message.text`,
  `result.message.markdown`, `rule.shortDescription.text`,
  `rule.shortDescription.markdown`, and the normalized `code`.
- **Location** — from the first `result.locations[].physicalLocation`:
  non-empty `artifactLocation.uri` becomes `artifact`; a region with integer
  `startLine` (and optional `startColumn`) becomes a
  `range` (`start` line/column, `end` line = `endLine` or `startLine`, end
  column = `endColumn`, or `startColumn` when the end line is the same as the
  start line and `endColumn` is absent). Empty locations are omitted.
- **Status** — a non-empty `result.suppressions` array sets
  `status: "suppressed"`.
- **Related** — each `relatedLocations` entry with a message and/or
  physical location becomes `{code: <outer code>, message?, location?}` using
  the same message and location rules.
- **Fix** — the first `result.fixes` entry is mapped to
  `fix: {applicability: "unsafe", rationale?, edits: [...]}`: each replacement
  with a non-empty artifact URI and a valid `deletedRegion` range becomes an
  edit `{location: {artifact, range}, replacement?}`; `replacement` is included
  only when `insertedContent.text` is a non-empty string. `rationale` comes
  from the fix `description.text`/`markdown`. Fixes with no valid edits are
  omitted.

## Running the vectors

Each runtime has a conformance test that walks every file in `vectors/`. To
check the vectors themselves:

```sh
ruby scripts/check_vectors.rb
```

For third-party or CLI-only runtimes, `scripts/conformance_cli.py` drives any
Precono-compatible CLI (`validate FILE` exiting 0/1 and printing
`/pointer [keyword]` violations, and `canonicalize FILE`):

```sh
python3 scripts/conformance_cli.py --command "my-precono" --cwd path/to/runtime
```

Independent checks and performance:

```sh
# projection goldens, including validation of SARIF outputs against the
# official OASIS SARIF 2.1.0 schema (checksum-pinned; --require-official-sarif
# makes an unavailable schema a failure)
python3 scripts/check_projections.py --require-official-sarif
# cross-runtime differential fuzzing across all five runtimes (validate + canonicalize)
python3 scripts/differential_fuzz.py --cases 60 --ruby "..." --rs "..." --py "..." --ts "..." --go "..."
# cross-runtime benchmarks with a generous per-invocation time budget
python3 scripts/benchmark.py --cases 20 --ruby "..." --rs "..." --py "..." --ts "..." --go "..."
```
