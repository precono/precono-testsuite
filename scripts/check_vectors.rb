#!/usr/bin/env ruby
# frozen_string_literal: true

# Structural sanity check for the Precono conformance vectors:
# every vector file parses, case ids are unique, and profile references resolve.
# Stdlib only. Exit status 0 when valid, 1 otherwise.

require "json"

ROOT = File.expand_path("..", __dir__)

def check_extra_kind(kind, kase, id, failures)
  fail!(failures, "#{id}: missing output") unless kase.key?("output")
  case kind
  when "projections"
    target = kase["target"]
    allowed = %w[sarif lsp lsp_code_actions otlp]
    fail!(failures, "#{id}: target must be one of #{allowed.join(', ')}") unless allowed.include?(target)
    fail!(failures, "#{id}: input must be an object") unless kase["input"].is_a?(Hash)
    if kase.key?("documents") && !kase["documents"].is_a?(Hash)
      fail!(failures, "#{id}: documents must be an object")
    end
    fail!(failures, "#{id}: output must be an object or array") unless kase["output"].is_a?(Hash) || kase["output"].is_a?(Array)
  when "derived"
    ops = %w[content_key filter_by_artifacts baseline_diff baseline_update escalate_multiplicity profile_digest
             attestation resolve_code describe_profile]
    fail!(failures, "#{id}: operation must be one of #{ops.join(', ')}") unless ops.include?(kase["operation"])
  when "policy"
    ops = %w[evaluate_policy apply_policy]
    fail!(failures, "#{id}: operation must be one of #{ops.join(', ')}") unless ops.include?(kase["operation"])
    fail!(failures, "#{id}: policy must be an object") unless kase["policy"].is_a?(Hash)
    fail!(failures, "#{id}: now must be a string") unless kase["now"].is_a?(String)
    if kase["operation"] == "apply_policy"
      fail!(failures, "#{id}: messages must be an array") unless kase["messages"].is_a?(Array)
    else
      fail!(failures, "#{id}: message must be an object") unless kase["message"].is_a?(Hash)
    end
  when "stream"
    ops = %w[encode_stream decode_stream sink_from_env correlation_id_from_env]
    fail!(failures, "#{id}: operation must be one of #{ops.join(', ')}") unless ops.include?(kase["operation"])
    if %w[sink_from_env correlation_id_from_env].include?(kase["operation"])
      fail!(failures, "#{id}: env must be an object") unless kase["env"].is_a?(Hash)
    end
  when "federation"
    op = kase["operation"]
    fail!(failures, "#{id}: operation must be negotiate_schema or profile_trust") unless %w[negotiate_schema profile_trust].include?(op)
    if op == "negotiate_schema"
      fail!(failures, "#{id}: offered must be an array") unless kase["offered"].is_a?(Array)
      fail!(failures, "#{id}: supported must be an array") unless kase["supported"].is_a?(Array)
      fail!(failures, "#{id}: output must be a string or null") unless kase["output"].nil? || kase["output"].is_a?(String)
    else
      fail!(failures, "#{id}: profile must be an object") unless kase["profile"].is_a?(Hash)
      fail!(failures, "#{id}: trusted_keys must be an object") unless kase["trusted_keys"].is_a?(Hash)
      fail!(failures, "#{id}: revoked_keyids must be an array") unless kase["revoked_keyids"].is_a?(Array)
      statuses = %w[unsigned revoked unknown_key digest_mismatch trusted]
      fail!(failures, "#{id}: output must be one of #{statuses.join(', ')}") unless statuses.include?(kase["output"])
    end
  when "fixes"
    fail!(failures, "#{id}: sources must be an object") unless kase["sources"].is_a?(Hash)
    fail!(failures, "#{id}: diagnostics must be an array") unless kase["diagnostics"].is_a?(Array)
    out = kase["output"]
    unless out.is_a?(Hash) && out["sources"].is_a?(Hash) && out["applied"].is_a?(Integer) && out["skipped"].is_a?(Integer)
      fail!(failures, "#{id}: output must have sources, applied and skipped")
    end
  when "agent"
    fail!(failures, "#{id}: diagnostics must be an array") unless kase["diagnostics"].is_a?(Array)
    unless kase["budget"].nil? || kase["budget"].is_a?(Integer)
      fail!(failures, "#{id}: budget must be an integer or null")
    end
    fail!(failures, "#{id}: output must be a string") unless kase["output"].is_a?(String)
  when "migrate"
    fail!(failures, "#{id}: input must be an object") unless kase["input"].is_a?(Hash)
    fail!(failures, "#{id}: output must be an object") unless kase["output"].is_a?(Hash)
  when "ci_outputs"
    ops = %w[github_annotations junit checkstyle codeclimate]
    fail!(failures, "#{id}: operation must be one of #{ops.join(', ')}") unless ops.include?(kase["operation"])
    fail!(failures, "#{id}: diagnostics must be an array") unless kase["diagnostics"].is_a?(Array)
    fail!(failures, "#{id}: output must be a string") unless kase["output"].is_a?(String)
  when "sarif_import"
    fail!(failures, "#{id}: input must be an object or array") unless kase["input"].is_a?(Hash) || kase["input"].is_a?(Array)
    out = kase["output"]
    unless out.is_a?(Hash) && out["schema_version"] == "0.3.0" && out["diagnostics"].is_a?(Array)
      fail!(failures, "#{id}: output must have schema_version 0.3.0 and a diagnostics array")
    end
  end
end


def fail!(failures, message)
  failures << message
end

manifest = JSON.parse(File.read(File.join(ROOT, "manifest.json")))
failures = []
ids = {}
files = manifest["files"] || {}

files.each do |kind, rel_path|
  path = File.join(ROOT, rel_path)
  unless File.file?(path)
    fail!(failures, "#{kind}: missing file #{rel_path}")
    next
  end
  doc = JSON.parse(File.read(path))
  fail!(failures, "#{kind}: kind field #{doc['kind'].inspect} != #{kind.inspect}") unless doc["kind"] == kind
  next if kind == "enums"

  if kind == "profiles"
    profiles = doc["profiles"] || {}
    cases = doc["cases"] || []
  else
    profiles = {}
    cases = doc["cases"] || []
  end
  fail!(failures, "#{kind}: no cases") if cases.empty?

  cases.each do |kase|
    id = kase["id"]
    if !id.is_a?(String) || id.empty?
      fail!(failures, "#{kind}: case without id")
      next
    end
    fail!(failures, "duplicate case id #{id}") if ids.key?(id)
    ids[id] = kind

    if kind == "profiles"
      mode = kase["validate"]
      if mode == "profile"
        profile = kase["profile"]
        if profile.is_a?(String) && !profiles.key?(profile)
          fail!(failures, "#{id}: unknown profile reference #{profile.inspect}")
        elsif !profile.is_a?(String) && !profile.is_a?(Hash)
          fail!(failures, "#{id}: profile must be a name or an inline object")
        end
      elsif mode == "registry"
        refs = Array(kase["profile_refs"])
        refs.each do |ref|
          fail!(failures, "#{id}: unknown profile_ref #{ref.inspect}") unless profiles.key?(ref)
        end
        fail!(failures, "#{id}: registry case needs an input") unless kase["input"].is_a?(Hash)
      else
        fail!(failures, "#{id}: validate must be profile or registry")
      end
      fail!(failures, "#{id}: errors must be an array") unless kase["errors"].is_a?(Array)
    else
      if kind == "canonical"
        fail!(failures, "#{id}: canonical case needs an input") unless kase.key?("input")
        unless kase["output"].is_a?(String)
          fail!(failures, "#{id}: canonical output must be a string")
        end
        next
      end
      if %w[projections derived policy stream federation fixes agent migrate ci_outputs sarif_import].include?(kind)
        check_extra_kind(kind, kase, id, failures)
        next
      end
      fail!(failures, "#{id}: input must be an object") unless kase["input"].is_a?(Hash)
      targets = %w[diagnostic location channel log_event diagnostics provenance stream_envelope policy]
      unless targets.include?(kase["target"])
        fail!(failures, "#{id}: target must be one of #{targets.join(', ')}")
      end
      case kind
      when "valid"
        nil
      when "invalid"
        errs = kase["errors"]
        if !errs.is_a?(Array) || errs.empty?
          fail!(failures, "#{id}: invalid case needs at least one expected error")
        else
          errs.each do |err|
            unless err.is_a?(Hash) && err["pointer"].is_a?(String) && err["keyword"].is_a?(String)
              fail!(failures, "#{id}: expected errors need pointer and keyword")
            end
          end
        end
      when "location"
        next unless kase.key?("errors")

        errs = kase["errors"]
        if !errs.is_a?(Array) || errs.empty?
          fail!(failures, "#{id}: location invalid case needs at least one expected error")
        else
          errs.each do |err|
            unless err.is_a?(Hash) && err["pointer"].is_a?(String) && err["keyword"].is_a?(String)
              fail!(failures, "#{id}: expected errors need pointer and keyword")
            end
          end
        end
      when "jsonld", "roundtrip"
        fail!(failures, "#{id}: output must be an object") unless kase["output"].is_a?(Hash)
      when "unmapped"
        fail!(failures, "#{id}: output must be an object") unless kase["output"].is_a?(Hash)
        fail!(failures, "#{id}: unmapped must be an object") unless kase["unmapped"].is_a?(Hash)
      else
        fail!(failures, "#{id}: unknown vector kind #{kind}")
      end
    end
  end
end


enums = JSON.parse(File.read(File.join(ROOT, files["enums"].to_s)))["enums"] || {}
%w[severity level status classification applicability].each do |enum_name|
  entry = enums[enum_name]
  unless entry.is_a?(Hash) && entry["accepted"].is_a?(Array) && !entry["accepted"].empty? &&
         entry["rejected"].is_a?(Array) && !entry["rejected"].empty?
    fail!(failures, "enums: #{enum_name} needs accepted and rejected arrays")
  end
end

if failures.empty?
  puts "precono testsuite #{manifest['suite_version']}: OK (#{ids.size} cases across #{files.size} files)"
  exit 0
else
  warn "precono testsuite: #{failures.size} problem(s)"
  failures.each { |failure| warn "  - #{failure}" }
  exit 1
end
