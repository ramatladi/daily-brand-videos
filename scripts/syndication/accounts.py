"""Read a managed account directory without creating, changing or posting to any profile."""
import json
import os
import re
import sys
from collections import Counter

from .common import setting
from .http import request, require
from .routes import PATTERNS, registered_pinterest, registry, routes
from .social import public_blog

SUPPORTED = ("dailymotion", "peertube", "tumblr")


def roster():
    # Use the publisher's own titles. Never query a public search index for candidates.
    titles = registered_pinterest()
    codes = {"WW": "world", "GB": "uk"}
    result = {}
    for key in registry():
        handle = "globalnewsflix" + codes.get(key, key.lower()) if len(key) == 2 else key
        result[key] = (titles[key]["name"], handle)
    for column in zip(*result.values()):
        require(len(set(column)) == len(result), "ambiguous-source-names")
    return result


def directory(provider):
    require(provider in SUPPORTED, "unsupported-service")
    if provider == "dailymotion":
        token = request("POST", "https://oauth2.dailymotion.com/v2/token", form={
            "grant_type": "client_credentials", "client_id": setting("DM_CLIENT_ID"),
            "client_secret": setting("DM_CLIENT_SECRET"), "scope": "account.read"})["access_token"]
        require(isinstance(token, str) and token, "no-account-access")
        profiles = request("GET", "https://api.dailymotion.com/v2/me?fields=profiles", token=token)["profiles"]
        return [(p["name"], p["profile_id"]) for p in profiles]
    if provider == "peertube":
        origin = setting("PEERTUBE_ORIGIN").rstrip("/")
        require(re.fullmatch(r"https://(?:[a-zA-Z0-9-]+\.)+[A-Za-z]{2,63}", origin), "bad-peertube-origin")
        user = request("GET", origin + "/api/v1/users/me", token=setting("PEERTUBE_TOKEN"))
        return [(c["displayName"], str(c["id"])) for c in user["videoChannels"]]
    info = request("GET", "https://api.tumblr.com/v2/user/info", token=setting("TUMBLR_TOKEN"))
    return [(b["name"], b["name"]) for b in info["response"]["user"]["blogs"]
            if public_blog(b) and b.get("admin", True) is True]


def review(provider, records, raw=None):
    """Return only source keys and status. No provider data belongs in the public output."""
    require(provider in SUPPORTED, "unsupported-service")
    bindings = routes(raw)
    names = Counter(title for title, _ in records)
    occurrences = Counter(str(value).casefold() for _, value in records)
    found = dict(records)
    owners = {row[provider].casefold(): k for k, row in bindings.items() if row[provider]}
    results = {}
    for key, labels in roster().items():
        expected = labels[1 if provider == "tumblr" else 0]
        target = found.get(expected)
        current = bindings[key][provider]
        if not names[expected]:
            status = "check mapping" if current else "missing"
        elif (names[expected] != 1 or not isinstance(target, str)
              or not re.fullmatch(PATTERNS[provider], target) or occurrences[target.casefold()] != 1):
            status = "review directory"
        elif owners.get(target.casefold(), key) != key or (current and current != target):
            status = "check mapping"
        else:
            status = "matches mapping" if current else "confirm destination"
        results[key] = status
    return results


def main():
    try:
        provider = os.environ["SERVICE"]
        results = review(provider, directory(provider))
        lines = [f"## Managed profiles · {provider}", "",
                 "Only exact titles or blog names from the managed directory qualify. "
                 "Confirm ownership and free access separately. No destinations were activated.", "",
                 "| Source | Result |", "| --- | --- |"]
        lines.extend(f"| {key} | {status} |" for key, status in results.items())
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
            print("\n".join(lines), file=output)
        return 0
    except Exception:
        # Never print an API response, key, URL or account identifier on a public runner.
        print("::error::Could not check the directory. Review the service, credentials and source mappings.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
