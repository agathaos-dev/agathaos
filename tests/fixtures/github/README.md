# GitHub fixtures

Recorded by hand from the current GitHub documentation (REST API version
2026-03-10, checked 2026-10-21; the `pull_request` payload checked again
2026-10-24) and trimmed to the fields `.github/cla/cla_check.py` and
`integrations/github-action/agatha_gate.py` read. Values are invented.

| File | Format source |
| --- | --- |
| `pull_request.synchronize.json` | Webhook payload of `pull_request`, action `synchronize` (`synchronize`: the head branch was updated); `pull_request` is the pull request object of "Get a pull request", whose `number`, `head.sha`, `base.sha` and `base.ref` `integrations/github-action/agatha_gate.py` reads: https://docs.github.com/en/webhooks/webhook-events-and-payloads#pull_request |
| `pull_request_target.opened.json` | Webhook payload of `pull_request` (the payload `pull_request_target` delivers): https://docs.github.com/en/webhooks/webhook-events-and-payloads#pull_request |
| `issue_comment.created.json` | Webhook payload of `issue_comment`: https://docs.github.com/en/webhooks/webhook-events-and-payloads#issue_comment |
| `pull.json` | Response of "Get a pull request": https://docs.github.com/en/rest/pulls/pulls#get-a-pull-request |
| `pulls_commits.json` | Response of "List commits on a pull request": https://docs.github.com/en/rest/pulls/pulls#list-commits-on-a-pull-request (`author` is `null` when the commit email is not linked to an account) |

Requests the check sends follow "Get repository content" / "Create or update
file contents" (https://docs.github.com/en/rest/repos/contents), the Git
database endpoints (https://docs.github.com/en/rest/git), "Create a commit
status" (https://docs.github.com/en/rest/commits/statuses) and issue comments
(https://docs.github.com/en/rest/issues/comments).
