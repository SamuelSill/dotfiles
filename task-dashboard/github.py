"""Reads pull requests from GitHub through the `gh` command."""

import json
import subprocess

FAILURES = (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError)

_PULL_REQUEST_QUERY = """
query($url: URI!) {
  viewer { login }
  resource(url: $url) {
    ... on PullRequest {
      title
      state
      headRefName
      author { login }
      reviewRequests(first: 50) { nodes { requestedReviewer { ... on User { login name } } } }
      reviews(last: 100) { nodes { author { login } state submittedAt } }
      commits(last: 1) { nodes { commit { committedDate } } }
      timelineItems(last: 100, itemTypes: REVIEW_REQUESTED_EVENT) {
        nodes { ... on ReviewRequestedEvent { requestedReviewer { ... on User { login name } } } }
      }
    }
  }
}
"""


def find_requested_reviews():
    """Return the open pull requests that request a review from the user by name."""
    return _run_gh("search", "prs", "user-review-requested:@me", "--state=open", "--limit=100", "--json=url,title")


def read_pull_request(url):
    """Return the columns of a pull request's link."""
    data = _run_gh("api", "graphql", "-f", f"query={_PULL_REQUEST_QUERY}", "-f", f"url={url}")["data"]
    pull_request = data["resource"]
    user = data["viewer"]["login"]
    pending = _reviewers(pull_request["reviewRequests"])
    details = {
        "title": pull_request["title"],
        "state": pull_request["state"],
        "head_branch": pull_request["headRefName"],
        "review_requested": user in pending,
        "awaited_reviewers": "",
        "new_reviewers": "",
    }
    if (pull_request["author"] or {}).get("login") == user:
        details.update(_describe_own_reviews(pull_request, user, pending))

    return details


def _reviewers(requests):
    """Return the requested people as {login: name}. Requested teams and bots have no login here."""
    reviewers = [request["requestedReviewer"] or {} for request in requests["nodes"]]

    return {reviewer["login"]: reviewer["name"] or reviewer["login"] for reviewer in reviewers if "login" in reviewer}


def _describe_own_reviews(pull_request, user, pending):
    """Tell whose review the user waits for, and who reviewed after the user's last review or commit.

    Only people who were requested count, because bots also submit reviews.
    """
    requested = _reviewers(pull_request["timelineItems"]) | pending
    reviews = [review for review in pull_request["reviews"]["nodes"] if review["author"] and review["submittedAt"]]
    last_reviews = {review["author"]["login"]: review for review in reviews}
    answered_at = max(
        pull_request["commits"]["nodes"][0]["commit"]["committedDate"],
        last_reviews[user]["submittedAt"] if user in last_reviews else "",
    )
    responses = {
        login: last_reviews[login]["state"]
        for login in requested
        if login in last_reviews and login not in pending and last_reviews[login]["submittedAt"] > answered_at
    }
    needs_answer = [login for login, state in responses.items() if state not in ("APPROVED", "DISMISSED")]
    if pending and not needs_answer:
        return {"awaited_reviewers": ", ".join(pending.values())}

    return {"new_reviewers": ", ".join(requested[login] for login, state in responses.items() if state != "DISMISSED")}


def _run_gh(*arguments):
    result = subprocess.run(["gh", *arguments], capture_output=True, text=True, timeout=20, check=True)

    return json.loads(result.stdout)
