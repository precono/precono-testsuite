#!/usr/bin/env ruby
# frozen_string_literal: true

# Structural sanity check for the Precono conformance vectors:
# every vector file parses, case ids are unique, and profile references resolve.
# Stdlib only. Exit status 0 when valid, 1 otherwise.

require "json"

ROOT = File.expand_path("..", __dir__)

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
      fail!(failures, "#{id}: input must be an object") unless kase["input"].is_a?(Hash)
      if kind == "invalid"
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
      elsif %w[roundtrip unmapped].include?(kind)
        fail!(failures, "#{id}: output must be an object") unless kase["output"].is_a?(Hash)
      end
      fail!(failures, "#{id}: unmapped must be an object") if kind == "unmapped" && !kase["unmapped"].is_a?(Hash)
    end
  end
end

enums = JSON.parse(File.read(File.join(ROOT, files["enums"].to_s)))["enums"] || {}
%w[severity level status].each do |enum_name|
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
