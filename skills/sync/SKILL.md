---
name: sync
description: Pull your BAR matches and events from the Gex API into data/raw and SQLite. Run after a play session. Polite by design -- a fixed request budget per run; re-run later to continue.
---

# sync -- Fetch matches from Gex

Talk in the language the user writes in. Run the ingest, then report what
changed.

## Preconditions

`BARCOACH_USER_ID` must be set in the environment. If it is not, run
`python -m barcoach resolve-user <name>` with the user's BAR name, show the
result, and ask them to set the variable -- do not guess an id.

`BARCOACH_CONTACT` must also be set: the Gex API policy asks every client for
contact info in the User-Agent (for example `discord: yourname` or an e-mail
address). If it is missing, ask the user for their own; never invent one.

## Flow

1. Run from the repo root, in this order:

   ```
   python -m barcoach sync
   python -m barcoach compute
   python -m barcoach explore
   python -m barcoach render
   ```

   Accept an optional argument `--budget N` and pass it through to `sync`
   when the user asks for a bigger or smaller run. `compute` needs no
   arguments; it only touches matches whose metrics are missing or stale.

   For one match the user watched or names by id, run `sync --match <id>` instead
   (the full id from the address of its Gex page), then the other three commands.
   Pending above 0 in its summary means Gex has not simulated that match yet: say so
   and stop, there is nothing to analyze.

2. Read the printed summary and relay it in two or three sentences:
   how many matches are in the database and how many of the in-scope ones
   have events in total, how many gained events this run, how many are
   still pending simulation on Gex's side, and whether the budget ran out.

3. Exit code 3 means some event fetches failed; the errors are printed.
   Show them verbatim. If the run aborted after consecutive failures, say
   so and suggest trying again later -- the server may be struggling.

3a. Except for the pending single match of step 1, always run `compute` after `sync`, even when `sync` exited 3 -- it is
    idempotent and only touches missing or stale matches. `compute` exit
    code 5 means one or more matches failed to compute; the errors are
    printed. Show them verbatim. Metrics for the other matches are in place.
    Always run `explore` after `compute` too; its exit 6 ("run compute")
    only means nothing is computed yet. Relay nothing from its table unless
    the user asks -- the `analyze` skill uses it. Any other non-zero exit from
    `explore` -- show stderr verbatim and stop, the same as a `compute`
    failure.

3b. After `explore`, run `render`: it rewrites the local playbook page
    (`build/playbooks.html`, one tab per position with the current numbers)
    and prints its path. End the summary with that path in one line. Exit 7
    is a malformed playbook (the file and line are printed) -- show it
    verbatim; the sync itself is done and stays done. Exit 6 means nothing
    is computed yet, or the user has written no playbooks: playbooks are
    optional and personal (`docs/playbooks.md`), so in that case say so in
    one line and do not treat it as a failure.

4. If the budget ran out, say so plainly and suggest running the `sync` skill
   again later. Do not loop or re-run on your own -- the budget exists to
   keep load on gex.honu.pw at a personal scale.

5. On any other failure, show the error verbatim. Do not retry.
   Exit code 4 means the API or network failed before any match was
   processed; exit 2 with a `BARCOACH_USER_ID` message means the variable
   is missing -- follow Preconditions; the same exit with a `BARCOACH_CONTACT`
   message means the contact info is missing or not 3 to 100 printable ASCII characters. Exit code 5 from `sync` means the Gex
   API changed shape; stop and report -- do not retry.

## Do not

- Change the budget default, User-Agent or rate limit in code, or set a contact
  the user did not give you.
- Fetch anything from gex.honu.pw yourself; only the CLI talks to it.
- Pass `--budget` above 300 (the CLI rejects it) or raise it without the
  user naming the number.
