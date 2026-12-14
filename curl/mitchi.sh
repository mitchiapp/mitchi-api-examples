#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C

fail() { printf '%s\n' "$1" >&2; exit 1; }
usage='Usage: bash curl/mitchi.sh [channels | draft --approve-draft]'
case "$*" in
  --help) printf '%s\n' "$usage"; exit 0 ;;
  ''|channels|'draft --approve-draft') ;;
  *) fail "$usage" ;;
esac

key=${MITCHI_REST_KEY:-}
[[ $key =~ ^[A-Za-z0-9_-]+$ ]] || fail 'Set MITCHI_REST_KEY to a workspace REST key.'
origin=https://publisher.mitchi.app/v1
protocol='=https'
if [[ -n ${MITCHI_TEST_PORT:-} ]]; then
  port=$MITCHI_TEST_PORT
  if [[ $key != fixture-key || ! $port =~ ^[0-9]{1,5}$ ]] || (( 10#$port < 1 || 10#$port > 65535 )); then
    fail 'The loopback test requires the synthetic fixture key and a valid port.'
  fi
  origin="http://127.0.0.1:$((10#$port))/v1"
  protocol='=http'
fi

request() {
  local path=$1 body=${2:-} operation_key=${3:-} response result status
  local options=(--header 'Accept: application/json')
  if [[ -n $operation_key ]]; then
    options+=(--header 'Content-Type: application/json' --header "Idempotency-Key: $operation_key"
      --data-binary @-)
  fi
  response=$(printf '%s' "$body" | curl -q --silent --show-error --max-time 15 --proto "$protocol" \
    --header @<(printf 'Authorization: Bearer %s\n' "$key") \
    --write-out $'\n%{http_code}' "${options[@]}" "$origin$path") \
    || fail 'Mitchi request failed or timed out.'
  status=${response##*$'\n'}
  result=${response%$'\n'*}
  if [[ $status != 2?? ]]; then
    local details
    details=$(jq -r '
      def safe: if type == "string" and test("^[A-Za-z0-9_-]{1,128}$")
                then . else "unknown" end;
      "(\(.code | safe), request \(.requestId | safe))."
    ' <<< "$result" 2>/dev/null) || details=''
    fail "Mitchi HTTP $status ${details:-(unknown error).}"
  fi
  jq -e 'type == "object"' <<< "$result" >/dev/null 2>&1 || fail 'Mitchi did not return a JSON object.'
  printf '%s\n' "$result"
}

if [[ $# -eq 0 || $* == channels ]]; then
  cursor=''
  seen=$'\n'
  for (( page = 0; page < 50; ++page )); do
    query='limit=30'
    if [[ -n $cursor ]]; then
      query+="&cursor=$cursor"
    fi
    result=$(request "/channels?$query")
    jq -e '(.items | type == "array") and has("nextCursor")' <<< "$result" >/dev/null \
      || fail 'Mitchi returned an invalid channels page.'
    jq -c '.items[] | {id, name, provider, state}' <<< "$result"
    if jq -e '.nextCursor == null' <<< "$result" >/dev/null; then exit 0; fi
    cursor=$(jq -cer '.nextCursor | strings | select(length > 0) | @uri' <<< "$result") \
      || fail 'Mitchi returned an invalid channel cursor.'
    [[ $seen != *$'\n'"$cursor"$'\n'* ]] || fail 'Mitchi returned a repeated channel cursor.'
    seen+="$cursor"$'\n'
  done
  fail 'Stopped after 50 channel pages.'
fi

channel_id=${MITCHI_CHANNEL_ID:-}
draft_text=${MITCHI_DRAFT_TEXT:-}
operation_id=${MITCHI_OPERATION_ID:-}
if [[ ! $channel_id =~ ^[A-Za-z0-9_-]{1,128}$ || ! $draft_text =~ [^[:space:]] || ! $operation_id =~ ^[A-Za-z0-9_-]{16,112}$ ]]; then
  fail 'Set MITCHI_CHANNEL_ID, MITCHI_DRAFT_TEXT and a stable MITCHI_OPERATION_ID (16–112 letters, digits, hyphens or underscores).'
fi
channel=$(request "/channels/$channel_id")
jq -e --arg id "$channel_id" '.id == $id and .state == "connected" and .provider == "bluesky"' \
  <<< "$channel" >/dev/null || fail 'Select a connected Bluesky channel in this workspace.'
caps=$(request "/channels/$channel_id/capabilities")
jq -e 'any(.features[]; .feature == "text" and .available == true)' <<< "$caps" >/dev/null \
  || fail 'This channel does not support text posts.'

body=$(jq -nc --arg channel "$channel_id" --arg text "$draft_text" '{
  title: "API example draft",
  sharedContent: {segments: [{text: $text, media: []}]},
  targets: [{channelId: $channel, settings: {provider: "bluesky"}}]
}')
draft=$(request /posts "$body" "$operation_id-create")
post_id=$(jq -er '.id | strings | select(test("^[A-Za-z0-9_-]{1,128}$"))' <<< "$draft") \
  || fail 'Mitchi returned an invalid draft ID.'
revision=$(jq -er 'select(.state == "draft") | .revision | numbers | select(. >= 1 and . == floor)' <<< "$draft") \
  || fail 'Mitchi returned an invalid draft revision.'
jq -c '{id, revision, state}' <<< "$draft"

report=$(request "/posts/$post_id/validate" "{\"expectedRevision\":$revision}" "$operation_id-validate")
jq -ce --arg id "$post_id" --argjson revision "$revision" '
  select(.postId == $id and .revision == $revision and (.valid | type == "boolean") and (.issues | type == "array"))
  | {postId, revision, valid, issues: [.issues[] | {code, path, severity}]}
' <<< "$report" || fail 'Mitchi returned an invalid validation receipt.'
jq -e '.valid == true' <<< "$report" >/dev/null
