import json
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

USAGE = "Usage: python3 python/mitchi.py [channels | draft --approve-draft]"
IDENTIFIER = r"[A-Za-z0-9_-]{1,128}"


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def safe_code(value):
    return value if matches(IDENTIFIER, value) else "unknown"


class RejectRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request_json(opener, origin, key, path, body=None, operation_key=None):
    headers = {"Accept": "application/json", "Authorization": f"Bearer {key}"}
    data = None
    if operation_key:
        headers.update({"Idempotency-Key": operation_key, "Content-Type": "application/json"})
        data = json.dumps(body).encode()
    request = Request(origin + path, headers=headers, data=data)
    try:
        with opener.open(request, timeout=15) as response:
            result = json.load(response)
    except HTTPError as error:
        with error:
            try:
                payload = json.load(error)
            except ValueError:
                payload = {}
        payload = payload if isinstance(payload, dict) else {}
        code = safe_code(payload.get("code"))
        request_id = safe_code(payload.get("requestId") or error.headers.get("x-request-id"))
        raise ValueError(f"Mitchi HTTP {error.code} ({code}, request {request_id}).") from None
    except (URLError, TimeoutError):
        raise ValueError("Mitchi request failed or timed out.") from None
    if not isinstance(result, dict):
        raise ValueError("Mitchi did not return a JSON object.")
    return result


def output(value):
    print(json.dumps(value), flush=True)


def list_channels(request):
    cursor = None
    seen_cursors = set()
    for _ in range(50):
        query = {"limit": 30}
        if cursor is not None:
            query["cursor"] = cursor
        page = request("/channels?" + urlencode(query))
        if not isinstance(page.get("items"), list) or "nextCursor" not in page:
            raise ValueError("Mitchi returned an invalid channels page.")
        for item in page["items"]:
            output({field: item[field] for field in ("id", "name", "provider", "state")})
        cursor = page["nextCursor"]
        if cursor is None:
            return
        if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
            raise ValueError("Mitchi returned an invalid or repeated channel cursor.")
        seen_cursors.add(cursor)
    raise ValueError("Stopped after 50 channel pages.")


def save_draft(request, env):
    channel_id = env.get("MITCHI_CHANNEL_ID", "")
    text = env.get("MITCHI_DRAFT_TEXT", "")
    operation_id = env.get("MITCHI_OPERATION_ID", "")
    if not matches(IDENTIFIER, channel_id) or not text.strip() or not matches(r"[A-Za-z0-9_-]{16,112}", operation_id):
        raise ValueError("Set MITCHI_CHANNEL_ID, MITCHI_DRAFT_TEXT and a stable MITCHI_OPERATION_ID (16–112 letters, digits, hyphens or underscores).")
    channel = request("/channels/" + channel_id)
    if channel.get("id") != channel_id or channel.get("state") != "connected" or channel.get("provider") != "bluesky":
        raise ValueError("Select a connected Bluesky channel in this workspace.")
    caps = request("/channels/" + channel_id + "/capabilities")
    if not any(item["feature"] == "text" and item["available"] is True for item in caps.get("features", [])):
        raise ValueError("This channel does not support text posts.")

    draft = request("/posts", {
        "title": "API example draft",
        "sharedContent": {"segments": [{"text": text, "media": []}]},
        "targets": [{"channelId": channel_id, "settings": {"provider": "bluesky"}}],
    }, operation_id + "-create")
    post_id, revision, state = draft.get("id"), draft.get("revision"), draft.get("state")
    if not matches(IDENTIFIER, post_id) or type(revision) is not int or revision < 1 or state != "draft":
        raise ValueError("Mitchi returned an invalid draft receipt.")
    output({"id": post_id, "revision": revision, "state": state})

    report = request(f"/posts/{post_id}/validate", {"expectedRevision": revision}, operation_id + "-validate")
    if report.get("postId") != post_id or type(report.get("revision")) is not int or report["revision"] != revision or type(report.get("valid")) is not bool or not isinstance(report.get("issues"), list):
        raise ValueError("Mitchi returned an invalid validation receipt.")
    output({
        "postId": post_id,
        "revision": revision,
        "valid": report["valid"],
        "issues": [{field: issue[field] for field in ("code", "path", "severity")} for issue in report["issues"]],
    })
    return 0 if report["valid"] else 1


def main(args, env):
    if args == ["--help"]:
        print(USAGE)
        return 0
    if args not in ([], ["channels"], ["draft", "--approve-draft"]):
        raise ValueError(USAGE)
    key = env.get("MITCHI_REST_KEY", "")
    if not matches(r"[A-Za-z0-9_-]+", key):
        raise ValueError("Set MITCHI_REST_KEY to a workspace REST key.")
    origin = "https://publisher.mitchi.app/v1"
    port = env.get("MITCHI_TEST_PORT")
    if port:
        if key != "fixture-key" or not matches(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
            raise ValueError("The loopback test requires the synthetic fixture key and a valid port.")
        origin = f"http://127.0.0.1:{int(port)}/v1"
    opener = build_opener(RejectRedirect())

    def request(path, body=None, operation_key=None):
        return request_json(opener, origin, key, path, body, operation_key)

    if args == ["draft", "--approve-draft"]:
        return save_draft(request, env)
    list_channels(request)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:], os.environ))
    except json.JSONDecodeError:
        sys.exit("Mitchi returned invalid JSON.")
    except (KeyError, TypeError):
        sys.exit("Mitchi returned an unexpected response shape.")
    except ValueError as error:
        sys.exit(str(error))
