# Precono conformance testsuite

Shared cross-runtime test vectors for **Precono** schema 0.2.0.

Every Precono runtime (`precono-rs`, `precono-ruby`, `precono-python`,
`precono-ts`) consumes this repository as a `testsuite/` submodule and runs the
same vectors against its public API. A new vector added here must pass in every
runtime.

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
| `scripts/check_vectors.rb` | Structural sanity check of the vector files. |

## Runtime contract

### Validation errors

Every validation problem is reported as an object with:

- `pointer` — a JSON Pointer (RFC 6901) into the validated input, relative to its
  root (`""` is the root itself). For a missing required property the pointer is
  the pointer of the **missing property** (e.g. `/code`, `/diagnostics/1/severity`).
- `keyword` — the JSON Schema keyword that failed (`type`, `required`, `enum`,
  `pattern`, `minLength`, `minimum`, `minProperties`, `format`,
  `additionalProperties`), or one of the Precono extension keywords (`namespace`,
  `const`, `unregistered_source`, `undeclared_extension`).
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
| `minProperties` | Object size lower bound. |
| `format: date-time` | **Enforced**: RFC 3339 timestamp matching `^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})$`. Other `format` values (`uri-reference` on `Location.artifact`) are annotations only. |
| `$ref: "<file>.schema.json"` | Resolve relative to the schema directory and validate against that schema; the referenced document becomes the root for fragment refs. |
| `$ref: "#/$defs/<name>"` | Resolve the JSON Pointer fragment against the root schema document and validate against that subschema. |

### Targets

`target` names the schema to validate against: `diagnostic`, `location`,
`channel`, `log_event`, `diagnostics`.

### Parse / serialize model semantics

A runtime exposes frozen value objects for `Diagnostic`, `Location`, `Channel`,
`LogEvent` and `Diagnostics`.

- **Defaults.** `schema_version` is optional on input; parsing materialises
  `"0.2.0"` when absent. Serialization always writes `schema_version`.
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
- **Round-trip.** `parse(input)` followed by `serialize` deep-equals `output`
  (key order is irrelevant; JSON objects compare by members). Serializing the
  parsed `output` again is idempotent.

### Canonical JSON (`vectors/canonical.json`)

Every runtime exposes an RFC 8785 JSON Canonicalization Scheme (JCS) entry point
(`Precono.canonical_json` in Ruby, `precono::canonical_json` in Rust,
`precono.canonical_json` in Python, `canonicalJson` in TypeScript). For each
canonical case, `canonical(input)` must equal `output` byte for byte:

- object keys sorted by UTF-16 code units (`"a" < "𝄞" < "＀"`);
- ECMAScript number formatting (`1e+21`, `1e-7`, `0.000001`, `0` for `-0`);
- minimal JSON string escaping (control characters as lowercase `\u00xx`, `"`,
  `\`, `\b`, `\f`, `\n`, `\r`, `\t`; other characters literal).

### Enum vocabularies

The runtime exposes the schema's enum values as constants (`severity`,
`level`, `status`). Each enum case lists `accepted` (the exact runtime set) and
`rejected` values; a rejected value placed in its natural attribute (severity /
status on a Diagnostic, level on a Channel or LogEvent) must fail validation
with keyword `enum`.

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

In `profiles.json`, registry cases name their profiles in `profile_refs`.

## Running the vectors

Each runtime has a conformance test that walks every file in `vectors/`. To
check the vectors themselves:

```sh
ruby scripts/check_vectors.rb
```
