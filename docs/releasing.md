# Release procedure

## Publishing a clean snapshot

A snapshot is one root commit with no development history. If a proposed push includes a
development branch, private data or a planning file, then the procedure shall stop.

1. Finish and review the changes in an isolated worktree.
2. Create a local branch without parents from the reviewed tree. Keep any private copy
   of the project and all development branches local.
3. Scan the index and all tracked files, including decompressed fixtures, with your own
   `.personal-patterns` list. Check that the author,
   committer and message of the commit, trailers included, carry no address the owner has not approved for
   publication.
4. Commit and verify `git rev-list --count HEAD` prints `1` and
   `git rev-list --parents HEAD` lists no parent. Inspect the complete tracked file list.
5. Clone that branch locally with `--single-branch --no-tags --no-local`. Copy your
   `.personal-patterns` into the clone, which does not carry it. Run the full
   offline suite and the privacy scan with the user-id and contact variables unset. Run
   the CLI smoke workflow on invented data in an ignored temporary directory.
6. Confirm the destination is private and empty. Push only the snapshot commit to
   `refs/heads/main` with an explicit refspec. Never use `--all` or `--mirror`.
7. Read the remote commit and the CI result. Configure the protections your plan offers
   and note any refused feature in the tracking issue without changing visibility.
8. Move your local data into the new clone only after verification. Close sessions using
   the old folders before renaming them.

## Subsequent releases

Use a dedicated worktree and pull request. Update the version and changelog as
described in `cli.md`, complete all required checks, and tag the reviewed commit.
Never put personal data into release notes, screenshots, logs or attachments.
