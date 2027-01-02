# Gex API use

bar-coach reads match data from Gex, a community-run statistics site for Beyond All
Reason. It talks to one host only: https://gex.honu.pw. No other network service is
contacted.

## The Gex author's usage policy

The author publishes the rules for API users in the description of Gex's own API
documentation (in the MIT-licensed source, `gex/Startup.cs` of github.com/Varunda/gex).
The policy asks for:

- A User-Agent that contains contact info, for example `project-name (discord:
  username)`. Projects without one may be blocked. bar-coach sends
  `bar-coach/<version> (<your contact>)` and refuses to run `sync` or `resolve-user`
  until you set `BARCOACH_CONTACT` (3 to 100 printable ASCII characters).
- Rate limits: a bucket of 300 requests refilled at 60 per minute, and at most one
  concurrent request. bar-coach sends one request at a time, at least 1.0 s apart,
  and a run spends at most 60 requests unless you raise `--budget` (up to 300).
- No needless repeats: do not request the same data again and again. bar-coach never
  re-fetches what `data/raw` already holds. Gex also offers webhooks as an alternative
  to polling; bar-coach does not use them.

The policy sets no attribution or description requirements for tools built on the
API. The Gex source is under the MIT license and bar-coach contains none of it.

## Whose matches

You may fetch any match, also one you only watched (`sync --match`). The request budget
and the other politeness limits below apply to every match alike.

## Endpoints

All requests are `GET` (`barcoach/gex.py`):

| Endpoint | Used by | Purpose |
|---|---|---|
| `/api/user/search/{name}` | `resolve-user` | find a user id by name |
| `/api/match/user/{user_id}` | `sync` | the player's match list with metadata and processing status, one request per run |
| `/api/match/{game_id}` | `sync --match` | metadata and processing status of one match, with the include flags `includeTeams`, `includeAllyTeams` and `includePlayers` |
| `/api/game-event/{game_id}` | `sync` | the event payload of one match, with the include flags `includeTeamStats`, `includeUnitsCreated`, `includeUnitDefs`, `includeUnitsKilled`, `includeFactoryUnitCreate`, `includeTeamDiedEvents`, `includeCommanderPositionUpdates` and `includeExtraStats` |

`sync` requests events only for matches that are in scope (8v8, game mode 3), already
processed by Gex, and not yet on disk. An event file on disk is never fetched again; a
204 answer is recorded and not retried.

## Politeness limits

Enforced in `barcoach/gex.py` with defaults from `barcoach/config.py`:

| Limit | Value |
|---|---|
| Request budget per `sync` run | 60 (`--budget` accepts 1 to 300) |
| Request budget of `resolve-user` | 1 |
| Minimum interval between requests | 1.0 s |
| Retries on 429 and 5xx | up to 5, exponential backoff (2, 4, 8, ... s) or the server's `Retry-After`, whichever is longer |
| Longest `Retry-After` honoured | 300 s; a longer one ends the run |
| Timeout | 120 s per request, 10 s to connect |
| User-Agent | `bar-coach/<version> (<BARCOACH_CONTACT>)` |

Every attempt, retries included, counts against the budget. A run that spends its
budget stops cleanly; the next run continues where it stopped. After three consecutive
failed event fetches a run gives up early.

## What you must not do

- Raise the request rate or the default budget, or remove the backoff.
- Re-fetch what `data/raw` already holds.
- Publish or share `data/raw`, the database or the rendered page: they contain other
  players' names and user ids.

The rendered page links to Gex player and match pages. Opening a link is an ordinary
browser visit, not an API call.
