"""The keys of every answer in JSON, written down once.

No command reads this. Tests hold every document that ChartBook prints with
``--json`` to it (:func:`wrong_with`), and the reference page
``docs_src/reference/json.md`` is made from it: run this file to write the
tables there again.

- :data:`KEYS` has every key, with its type and what it says. A key has one
  type and one meaning, whichever command prints it.
- :data:`OBJECTS` has the objects that stand in lists and under other keys.
- :data:`RESULTS` has the ``result`` of each command. Where an option asks
  another question of a command, its answer stands beside, under the command
  with that option.

The fields of an object are a line of keys. ``key?`` may be null, and every
key is always there. ``key[name]`` is a list of the object ``name``,
``key{name}`` is one such object, and ``+name`` has the fields of ``name``.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import PurePosixPath, PureWindowsPath
from typing import Iterator, NamedTuple, Optional

#: Each type a key can have, and how the reference page says it
TYPES = {
    "text": "text",
    "id": "an ID",
    "time": "a time",
    "day": "a day",
    "path": "a path",
    "url": "a URL",
    "count": "a whole number",
    "bytes": "bytes",
    "flag": "true or false",
    "texts": "a list of texts",
    "ids": "a list of IDs",
    "paths": "a list of paths",
    "counts": "an object of whole numbers",
    "any": "any JSON",
    "object": "an object",
    "list": "a list of objects",
}

KEYS = {
    "added_assets": ("list", "What the second index has and the first has not"),
    "added_bytes": ("bytes", "The bytes in the snapshot's own folder, which it added to the store"),
    "adopted": ("flag", "Whether the review is of a snapshot of another pipeline, and counts here"),
    "after": ("any", "The value in the second index"),
    "agents": ("object", "The ChartBook section of the project's AGENTS.md; null where there is no project"),
    "already_there": ("list", "Snapshots that were there before, and are as they were"),
    "also_beside": ("list", "The citations of other values that are written as the number is: of which it is a copy cannot be told. One that the number differs from comes first, in `beside`"),
    "appendices": ("paths", "The files that `\\cbclaimsappendix` had written"),
    "arriving": ("texts", "Pipelines whose snapshots a sync is still bringing"),
    "asset_ids": ("ids", "The assets"),
    "assets": ("list", "The assets"),
    "auditor": ("text", "The name of an auditor of your own"),
    "auditors": ("list", "What the pipeline's own auditors found"),
    "before": ("any", "The value in the first index"),
    "beside": ("object", "The citation the number sits beside: one that writes the same number, or writes it with the other sign, or one whose unit it has and whose stored value it is within 5% of; null, with `--all`, for a number beside none"),
    "body": ("text", "What the claim says, as the manifest has it"),
    "bounds": ("any", "The lowest and the highest that the value could be"),
    "builds_on": ("text", "The complete snapshot, by its folder's name, that keeps the rest of an increment's files"),
    "by_hand": ("texts", "What is left for a person to change in the file"),
    "by_kind": ("counts", "How many matches there are of each kind"),
    "by_pipeline": ("counts", "How many matches there are in each pipeline"),
    "cache": ("path", "Where what is read from a remote store is kept"),
    "catalog": ("path", "The catalog's `catalog.toml`, or the `chartbook.toml` that `--catalog` named; null where no catalog was read"),
    "catalog_before": ("path", "The catalog that the settings named before"),
    "changed": ("flag", "Whether the command changed anything"),
    "changed_assets": ("list", "What both indexes have, and is not the same in them"),
    "changed_ids": ("ids", "The dataframes that changed, and the assets of dependencies whose pin did"),
    "changes": ("list", "The fields that changed"),
    "charts": ("list", "The charts"),
    "checked": ("text", "What was found when the files were hashed again"),
    "checks": ("list", "Each output in the lockfile, and how it compares"),
    "children": ("list", "What it was made from"),
    "ci": ("any", "The confidence interval"),
    "ci_folder": ("path", "The checkout that is trusted because `CI` is set"),
    "citation_count": ("count", "How many `\\cbcheck` citations were read; with none, `claims check-tex` checked nothing, and `warnings` says so"),
    "citations": ("list", "Each citation in the LaTeX files"),
    "cited": ("text", "The value as the text writes it, character for character: `4.26%`, `4.26\\%`, `December 31, 2025`"),
    "cited_count": ("count", "How many citations that write a number the files hold"),
    "claims": ("list", "The claims"),
    "clearable": ("object", "What `chartbook store gc` would move to the trash; null where there is nothing, or it cannot be told"),
    "code": ("text", "The auditor's own code for the finding"),
    "collection": ("text", "The collection a note is in"),
    "column": ("text", "The name of a column, as the data has it"),
    "columns": ("list", "The dataframe's columns, in order; null where no snapshot says them"),
    "commit": ("text", "The git commit, in full"),
    "compared_to": ("object", "The snapshot before this one, which `rows_changed` is told beside; null where no dataframe changed"),
    "complete": ("flag", "Whether the snapshot's own folder has every file of it"),
    "cone": ("list", "Everything the asset is made from: the commit it is pinned at, null for the pipeline's own, and its reviews"),
    "content_hash": ("text", "The hash of the asset's data; null while it is not built"),
    "converted_count": ("count", "How many notes of an earlier version were rewritten"),
    "copied": ("flag", "Whether anything was copied"),
    "current": ("flag", "Whether the review is of what is there now"),
    "current_method": ("list", "Reviews of how it is made that are current"),
    "current_numbers": ("list", "Reviews of its data, from before 0.9.2, that are current"),
    "current_text": ("list", "Reviews of its text that are current"),
    "data": ("any", "What else the auditor gave"),
    "data_format": ("text", "The format of the file with the values"),
    "dataframes": ("list", "The dataframes"),
    "date_col_drift": ("list", "Dataframes whose `date_col` is not the lockfile's"),
    "dead_links": ("list", "Links in the staged pages that lead nowhere"),
    "declared_path": ("text", "Where the manifest says its file is"),
    "deleted": ("flag", "Whether the lockfile was deleted, as nothing is left to lock"),
    "dependencies": ("list", "Each pipeline this one depends on, by its key in `[dependencies]`"),
    "dependency": ("text", "The key in `[dependencies]`"),
    "dependency_count": ("count", "How many dependencies there are"),
    "depends_on": ("ids", "What the manifest says it depends on, as written there"),
    "depth": ("count", "How many steps away it is"),
    "depth_capped": ("flag", "Whether there is more than was followed"),
    "description": ("text", "The one-line description"),
    "detail": ("text", "More about the status, for a person"),
    "details": ("any", "What else the auditor gave with the finding"),
    "diff": ("text", "The changes as a unified diff; empty where there are none"),
    "disabled": ("flag", "Whether the catalog hides the pipeline now"),
    "display_path": ("path", "The file a display-only table is shown from"),
    "documents_skipped": ("list", "Documents that are not in the snapshot"),
    "drift_source": ("text", "What differs: the definition or the data"),
    "dry_run": ("flag", "Whether nothing was moved, as `--dry-run` was given"),
    "dtype": ("text", "The type of the column, by its name in polars in lowercase, as `float64`"),
    "earlier_count": ("count", "How many earlier gcs are in the trash still"),
    "elsewhere_count": ("count", "How many of the snapshot's files are in another snapshot's folder"),
    "emptied_bytes": ("bytes", "What was in the trash for over 30 days, and is removed for good; with `--dry-run`, would be"),
    "events": ("list", "Each asset that is read, and what became of its pin"),
    "everything": ("flag", "Whether `CHARTBOOK_TRUST=all` is set, which trusts every folder"),
    "exhibit_count": ("count", "How many charts and tables the file has"),
    "exit_code": ("count", "The exit code of a verifier"),
    "expected": ("text", "What to write in place of `cited`: the stored value in the same unit, decimals and form; null where none would be right"),
    "expiration": ("day", "The day the license ends"),
    "expired": ("flag", "Whether that day has passed"),
    "fault": (
        "text",
        "What is wrong with a number that is cited, in a word: `value`, `date`, `sign`, `text`, `type`, `unit`, `missing_unit`, `form`, `query`, `ref`, "
        "`link`, `key`, `load`, or `unlisted` (a `.tex` file with citations that nothing checks, since it is not in `tex_files`); "
        "null for any other problem",
    ),
    "field": ("text", "The key in the manifest or the index"),
    "fields": ("any", "The fields the reviewer wrote"),
    "file": ("path", "The file it is in"),
    "file_count": ("count", "How many files there are"),
    "files": ("list", "The files that the manifests declare"),
    "findings": ("list", "What the auditor found"),
    "folder": ("path", "A project's folder; of an asset in a list, the folder whose `chartbook.toml` declares it, and null for one read from a snapshot"),
    "folders": ("list", "The folders that are trusted, each with the folders in it"),
    "forgotten": ("list", "The notes that are gone, or were to go"),
    "freed_bytes": ("bytes", "What moving all of it to the trash frees"),
    "gap_count": ("count", "How many places the lineage could not be followed"),
    "gaps": ("texts", "What could not be followed from here, and why"),
    "gc": ("object", "The answer of `chartbook store gc`, where `--gc` ran it"),
    "git": ("flag", "Whether it is a git repository with one commit"),
    "going": ("list", "The snapshots that go to the trash, or would"),
    "help": ("text", "The help, as a person reads it"),
    "hint": ("text", "What to do about it, a command to type on a line of its own; null where the message says it"),
    "holds": ("list", "The pipelines with a snapshot in the store"),
    "host": ("text", "The computer that wrote the note"),
    "id": ("id", "The asset or pipeline: `PIPELINE:KIND/NAME`, or the pipeline's ID"),
    "in_cone": ("flag", "Whether what is audited was made from it; null where everything was audited"),
    "in_use": ("flag", "Whether commands here use this store: false where `CHARTBOOK_STORE` names another"),
    "index_changes": ("list", "The fields of the index itself that changed"),
    "index_skipped": ("text", "Why the snapshot has no index; null where it has one"),
    "inline_errors": ("texts", "The values in the text that are not the stored ones"),
    "inline_passed": ("flag", "Whether the values in the text are the stored ones"),
    "inputs": ("list", "What was pinned for each project that ran"),
    "inputs_check": ("object", "Whether the pins are those the manifest asks for; null where only the outputs were checked"),
    "keep_days": ("any", "Every snapshot made in so many days stays"),
    "kept": ("list", "The snapshots that stay"),
    "kept_after_all": ("list", "Snapshots that were to go, and came into use before they were moved"),
    "kept_by": ("texts", "The snapshots, by their folders' names, whose file it is"),
    "key_cols": ("texts", "The columns that name a row"),
    "kind": ("text", "`dataframe`, `chart`, `table`, `notebook`, `note`, `model`, `file`, `claim` or `pipeline`"),
    "label": ("text", "What a person calls it"),
    "last_used": ("day", "The day the project was last run"),
    "lead_id": ("text", "The ID of the note a match in a collection is shown under"),
    "left_alone": ("list", "Pipelines of which nothing goes, as a file is missing, or a snapshot has no record yet"),
    "left_in": ("list", "The stores that hold the pipeline too and were left as they are, being somebody else's or ones you only read"),
    "left_over": ("list", "Files in a store that no snapshot names"),
    "let_through": ("texts", "Why the snapshot would have been refused, had it not been made with `--as-is`, in the words of the refusal; empty where nothing was let through, and of a snapshot made before 0.9.0, whose record does not say"),
    "level": ("text", "`run`, `render`, or null for not trusted"),
    "licenses": ("list", "Licenses that end soon or have ended"),
    "line": ("count", "The line it is on, counted from 1"),
    "linked": ("flag", "Whether the working folder is read, by `chartbook link`, in place of a snapshot"),
    "lock_date_col": ("text", "The `date_col` in the lockfile"),
    "lock_errors": ("texts", "What is wrong in the lockfile"),
    "lockfile": ("path", "The project's `chartbook.lock`"),
    "macro": ("text", "The LaTeX command"),
    "made": ("flag", "Whether it is new: false where it was there already"),
    "made_at": ("time", "When the snapshot was made"),
    "made_by": ("text", "`snapshot`, or `pin` for one made from a clone of the repository"),
    "manifest_date_col": ("text", "The `date_col` in the manifest"),
    "manifests": ("list", "The files that the upgrade is of"),
    "match_count": ("count", "How many matches there are, those not listed included"),
    "matches": ("flag", "Whether the number is right for the value stored now, as a link would be checked; for one written with the other sign, whether it would be with that sign"),
    "message": ("text", "What a person is told"),
    "method_review": ("text", "How the reviews of how it is made stand: `current`, `out of date` or `none`; null where it takes none"),
    "missing": ("text", "The first of the files that are missing"),
    "missing_count": ("count", "How many files are missing"),
    "models": ("list", "The models"),
    "moved": ("flag", "Whether anything was moved"),
    "moved_bytes": ("bytes", "How much was moved"),
    "moved_count": ("count", "How many snapshots were moved"),
    "n": ("any", "The number of observations"),
    "name": ("text", "The name a person gave it"),
    "needed": ("flag", "Whether there is something left to move"),
    "new": ("text", "The content hash it is pinned to now"),
    "new_versions": ("list", "New versions of assets that are kept for good (`keep = true`)"),
    "newest": ("time", "When the newest snapshot was made"),
    "newest_snapshot": ("object", "The snapshot that a pipeline which depends on this one gets by its next update"),
    "not_built": ("list", "What is declared and has no file yet"),
    "not_forgotten": ("list", "The notes that could not be removed"),
    "not_listed": ("list", "Records that this version of ChartBook cannot read, and folders of snapshots with no record yet"),
    "not_restored": ("list", "What could not be put back"),
    "not_staged": ("ids", "What is not in the folder, as its data is in a source and not in a file"),
    "note": ("text", "A remark on the value or the check"),
    "note_count": ("count", "How many notes of the collection match"),
    "notebooks": ("list", "The notebooks"),
    "notes": ("list", "The notes"),
    "number": ("count", "The number of the `\\cbcheck`, counted from 1; null for another command"),
    "numbers": ("list", "Each number cited in the pages or the paper that is not the stored one, as `chartbook run --check` gives it"),
    "numbers_review": ("text", "How the reviews of its data, from before 0.9.2, stand: `current`, `out of date` or `none`; null where there are none"),
    "object_count": ("count", "How many objects the store holds, each a file or a folder by its hash"),
    "old": ("text", "The content hash it was pinned to before"),
    "old_catalog": ("flag", "Whether it is a catalog of an earlier form, which `chartbook catalog migrate` reads"),
    "old_folder": ("path", "Where the folder of the earlier layout is kept"),
    "old_notes": ("list", "Notes of an earlier version that still keep snapshots, and that only their project can rewrite"),
    "older_ids": ("ids", "The outputs older than their data that the asset is, or rests on"),
    "older_outputs": ("list", "The outputs that were not written since data they are made from changed in a build"),
    "open_hole": ("flag", "Whether nobody has reviewed it since it changed"),
    "open_holes": ("ids", "What nobody has reviewed since it changed"),
    "opened": ("flag", "Whether a browser was opened at `url`"),
    "origin": ("text", "Why the pipeline ran: `asked`, `upstream` or `git`"),
    "orphans": ("list", "Outputs in the lockfile that the manifest no longer declares"),
    "other_id": ("text", "The ID by which it names the pipeline asked about, where that is another than the one it has: the same repository and folder before or after a rename, or a fork of it"),
    "outputs": ("list", "Each output, and what became of its lock"),
    "outputs_check": ("object", "Whether the outputs are those the lockfile has; null where they were not checked"),
    "own_reviews": ("object", "The reviews of the asset itself"),
    "owner": ("text", "Whose the store is, by their email in git"),
    "p_value": ("any", "The p-value"),
    "page": ("text", "The page the link is on"),
    "passed": ("flag", "Whether nothing was found wrong"),
    "passed_over": ("texts", "The read-only stores that the catalog lists before the one the snapshot is in, by their names; empty where `--store` or the catalog's `pipelines` says where it goes"),
    "path": ("path", "The file or the folder"),
    "paths": ("paths", "The files"),
    "pending": ("list", "What `chartbook lock outputs` would change, where `--check` or a missing file kept it from writing"),
    "person": ("text", "Whose the note is, by their email in git"),
    "pin_count": ("count", "How many assets are pinned"),
    "pins": ("object", "What was pinned, as `chartbook lock inputs` says it"),
    "pipeline": ("text", "The pipeline's ID; in a list of one kind and of `audit --impact`, that of the project the command was typed in, and null outside one"),
    "pipeline_count": ("count", "How many pipelines there are; of `audit --impact`, how many others of the catalog were looked at"),
    "pipeline_ids": ("texts", "The pipelines with a snapshot in the store"),
    "pipelines": ("list", "The pipelines"),
    "position": ("count", "Where on the line `cited` starts, counted from 1 in characters; null where the line does not have it as written"),
    "problems": ("list", "What is wrong"),
    "project": ("text", "The project, by its pipeline's ID"),
    "query": ("text", "What was searched for"),
    "ran": ("list", "Each pipeline whose script ran, in order"),
    "ran_at": ("time", "When the gc ran whose files were put back; null where there was none"),
    "range": ("any", "The range the value lies in"),
    "reachable": ("flag", "Whether the store can be read now"),
    "read_by": ("list", "Who reads which version, from the earliest made to the latest"),
    "read_files": ("paths", "The files that were read, in the order their numbers are listed"),
    "read_only": ("flag", "Whether the catalog only reads from the store"),
    "reader": ("id", "The pipeline that reads it"),
    "ref": ("text", "What the citation names, as `PIPELINE:claim/NAME#KEY`"),
    "refused": ("list", "Snapshots that were not copied"),
    "rehashed_count": ("count", "How many files were hashed again; null without `--check`"),
    "relative_to": ("path", "The folder that paths in the file are written from"),
    "removed_assets": ("list", "What the first index has and the second has not"),
    "removed_count": ("count", "How many entries were taken out"),
    "replaced_snapshot": ("object", "The newest snapshot until now, where it is of a later commit, of the main branch, or of a commit that this clone does not have, and a pipeline that depends on this one no longer gets it; null where this one comes after it"),
    "repositories": ("list", "The repositories of which every clone is trusted"),
    "repository": ("text", "The git repository's address"),
    "required": ("flag", "Whether the manifest asks for the outputs to be locked"),
    "requires_chartbook": ("text", "What `requires_chartbook` was written as or raised to; null where it is as it was"),
    "rerouted": ("flag", "Whether the catalog sends the pipeline's next snapshots there now, and did not before"),
    "resting_ids": ("ids", "The other outputs that are made from it"),
    "restored": ("list", "What was put back"),
    "results": ("list", "The matches, the best first"),
    "review": ("text", "The review's ID"),
    "review_count": ("count", "How many current reviews say it"),
    "review_rules_not_met_count": ("count", "How many review rules of the policy are not met, as `chartbook audit` says; null where the pipeline records no review and its policy asks for none, and where `reviews_problem` says why it is not known"),
    "reviewed_and_gone_count": ("count", "How many assets that are not there have reviews, which fails `chartbook audit`; null where the pipeline records no review and its policy asks for none, and where `reviews_problem` says why it is not known"),
    "reviews_not_staged": ("ids", "What has reviews that are not in the folder"),
    "reviews_out_of_date": ("list", "Assets no audited claim or table rests on that have a review out of date and none current"),
    "reviews_out_of_date_count": ("count", "How many reviews are out of date, as `chartbook audit` counts them; null where the pipeline records no review and its policy asks for none, and where `reviews_problem` says why it is not known"),
    "reviews_problem": ("text", "Why the reviews could not be read or checked, after a build that succeeded; null where they were"),
    "root": ("object", "The project, at the top of the lineage"),
    "routed": ("texts", "The pipelines whose next snapshots the catalog sends to the store"),
    "row_count": ("count", "How many rows the dataframe has; null where no snapshot says it"),
    "rows_changed": ("list", "Each dataframe whose rows are not those of the snapshot before, and how they differ"),
    "rows_not_hashed": ("list", "Dataframes of which only the file was hashed, and why"),
    "rule": ("text", "The rule in `[audit]` that is broken"),
    "run_count": ("count", "How many gcs are in the trash"),
    "said": ("texts", "What changed, as a person is told it"),
    "same": ("flag", "Whether the two are the same"),
    "scope": ("text", "What was reviewed: `method`, `text`, or `pipeline` for a whole dependency; `definition` or `value` of a review from before 0.9.2"),
    "scores": ("any", "A model's scores when it was reviewed, by name; null where the review does not list them"),
    "scores_hash": ("text", "The hash of a model's scores when it was reviewed; null for a review that has no record of them"),
    "script": ("text", "The name of the script, as `build`"),
    "se": ("any", "The standard error"),
    "section": ("text", "The table in the manifest, as `dataframes.returns`; `tex` for a LaTeX file"),
    "seen": ("flag", "Whether it stands elsewhere in the lineage with its children"),
    "set_by": ("text", "What names the store: `environment`, `user`, `system`, `default` or `catalog`"),
    "severity": ("text", "How serious it is: `error` or `warning`"),
    "shared_by": ("ids", "Which of them are made from it; of a pipeline read at two versions, which are made from both"),
    "shared_sources": ("list", "Sources that more than one of the things it is made from share"),
    "since": ("time", "When it was trusted"),
    "site": ("path", "The site's folder"),
    "size_bytes": ("bytes", "The size"),
    "skill": ("object", "The skill for Claude Code"),
    "skipped": ("list", "Pipelines whose script did not run, and why"),
    "skipped_sources": ("texts", "What was not checked, as its data is in a source and not in a file"),
    "snapshot": ("object", "The snapshot that is read, or that it is known from; null where the working folder is, or there is none"),
    "snapshot_count": ("count", "How many snapshots there are"),
    "snapshots": ("list", "The snapshots"),
    "snippet": ("text", "The words around the match; or `column NAME`, `value KEY`, where it is the name of a dataset's column or the key of a claim's value"),
    "source": ("text", "The file the review is written in"),
    "source_unit": ("text", "The unit in the file with the values"),
    "source_value": ("any", "The value in the file with the values, in `source_unit`"),
    "spec_hash": ("text", "The hash of the asset's definition"),
    "stale_method": ("list", "Reviews of a method that has changed since"),
    "stale_numbers": ("list", "Reviews of data, from before 0.9.2, that has changed since"),
    "stale_pipeline": ("list", "Reviews of the pipeline at a commit that is no longer the one that is read"),
    "stale_text": ("list", "Reviews of a text that has changed since"),
    "stands_in": ("flag", "Whether it stands for a snapshot that is not in a store"),
    "state": ("text", "How the review that is asked for stands: `none`, `out of date`, or `not approved`"),
    "status": ("text", "How it stands, in one word"),
    "stderr": ("text", "What a verifier printed on standard error"),
    "stdout": ("text", "What a verifier printed on standard output"),
    "store": ("text", "The store's name in the catalog; `default` where there is no catalog"),
    "store_names": ("texts", "The stores, by their names in the catalog"),
    "stored_unit": ("text", "The unit of the stored value"),
    "stored_value": ("any", "The value that is stored"),
    "stores": ("list", "The stores"),
    "summary": ("text", "The auditor's summary"),
    "table": ("any", "The table's rows"),
    "tables": ("list", "The tables"),
    "tags": ("texts", "The tags"),
    "taken_back_by": ("text", "The words of the verdict that take its approval back; `?` for a question mark"),
    "takes_new_snapshots": ("flag", "Whether the snapshot of a project that no store names under `routed` may go into it. Where it is true of several stores, `chartbook snapshot` asks at a terminal which one, and elsewhere takes the first of them. False of a store that is read-only, that is away, or that you cannot write to; and of every store where the first that is not read-only is such a one, since nothing goes to another by itself"),
    "target": ("text", "What it points at"),
    "target_hash": ("text", "The hash of what was reviewed, as the review's file has it"),
    "template_commit": ("text", "The commit of the project template; null where it is not known"),
    "tex_check_count": ("count", "How many times LaTeX files cite it"),
    "tex_errors": ("texts", "The citations that are wrong"),
    "tex_files": ("paths", "The LaTeX files that were read, those the paper reads in among them"),
    "text": ("text", "The documentation, in Markdown"),
    "text_review": ("text", "How the reviews of its text stand: `current`, `out of date` or `none`; null where it takes none"),
    "tier": ("any", "What the table is made of: 1 for a file to show, 2 for values, 3 for both"),
    "to_build": ("list", "Pipelines that have to be built and snapshotted before they can be pinned"),
    "to_snapshot": ("flag", "Whether it was built and has no snapshot of it yet: `chartbook snapshot` in its folder makes one"),
    "to_type": ("text", "The command that records the review, with a place for the reviewer's name; null where a reviewer did not approve it, which is changed first, and where a rule asks for a person, which `why` then says"),
    "todo": ("list", "The reviews left to give, in the order to give them"),
    "tool": ("text", "The verifier's name"),
    "trash": ("object", "What `chartbook store gc` moved, and can put back"),
    "trusted": ("flag", "Whether the new folder is trusted to run"),
    "typed": ("text", "The number as the text has it, character for character, with its sign and unit: `95.2 basis points`"),
    "unbuilt": ("list", "Reviews of something that is not built now, or of a dependency that `chartbook.lock` does not pin yet"),
    "unchecked": ("flag", "Whether there is no stored value to compare with"),
    "undecided_notebooks": ("list", "Notebooks of which a person has to say whether they are shown"),
    "unit": ("text", "The unit of the value"),
    "unlinked": ("list", "Each number that is typed and is in no link, in the order of the files"),
    "unlocked": ("list", "Outputs that are not in the lockfile"),
    "unprovenanced": ("flag", "Whether nothing says what it was made from"),
    "unprovenanced_ids": ("ids", "What it is made from, and nothing says from what that was made"),
    "unreadable_count": ("count", "How many records cannot be read"),
    "unresolved": ("texts", "What it is made from, and could not be found"),
    "up_to_date": ("flag", "Whether it is as it should be; null where it cannot be told"),
    "url": ("url", "The address: a `file://` URL of a site, and a store's as the catalog writes it, which is a path where the store is a folder"),
    "used_by": ("list", "Other people's projects that read the pipeline from where it was"),
    "value": ("any", "The value, in `unit`"),
    "value_count": ("count", "How many values the file has"),
    "values": ("any", "The values, by their keys"),
    "verdict": ("text", "A review's verdict, as its reviewer wrote it"),
    "verdicts_not_counted": ("list", "Verdicts of current reviews that begin with a word of approval and are not counted as one, each once"),
    "verified_by": ("any", "The verifiers the manifest names"),
    "verifiers": ("list", "What each verifier said"),
    "version": ("text", "The version of ChartBook"),
    "version_before": ("text", "The version that it was of before; null where it is new, or names none"),
    "version_name": ("text", "What the new version is called, as a reference has it after `@`"),
    "versions_apart": ("list", "Each pipeline that is read at two versions or more, whose data differ. It is no gap, and fails nothing"),
    "via": ("text", "What leads to it"),
    "violations": ("list", "The rules in `[audit]` that are broken"),
    "warnings": ("texts", "What is worth a look and is not wrong"),
    "what_changed": ("texts", "For a person: how a dataframe differs from the one pinned before, its rows, its columns, a column's unit, its name where a chart prints it; and which files of a folder do"),
    "why": ("text", "Why the review is not current: what changed since, and what was what where the review or the store says"),
    "without_snapshot": ("list", "Pipelines of the old catalog with no snapshot in a store"),
    "worktrees": ("paths", "The same folder in each git worktree of its repository that is trusted because it is; after `trust --forget`, those that are no longer"),
    "written": ("flag", "Whether the file was written"),
    "yours": ("flag", "Whether the store is yours"),
}

OBJECTS = {
    "asset": "id kind pipeline? name? description?",
    "drawn_chart": "id paths changed",
    "listed_asset": "+asset commit? made_at? store? content_hash? folder?",
    "listed_dataframe": "+listed_asset row_count? columns[column]?",
    "column": "column dtype",
    "match": "+asset tags snippet? collection? lead_id? note_count?",
    "changed_field": "field before? after?",
    "index_asset": "id kind",
    "changed_asset": "+index_asset said changes[changed_field]",
    "dead_link": "page target",
    # Stores and snapshots
    "store": "store url read_only reachable",
    "catalog_store": "+store takes_new_snapshots routed",
    "listed_store": "store url reachable message?",
    "store_info": "+store message? owner? yours holds[held]? routed newest? unreadable_count? clearable{snapshots_size}? trash{trash}?",
    "held": "pipeline snapshot_count",
    "snapshots_size": "snapshot_count size_bytes",
    "trash": "run_count size_bytes",
    "snapshot": "pipeline commit made_at store?",
    "listed_snapshot": "+snapshot let_through",
    "moment": "pipeline commit made_at",
    "stored_snapshot": "+snapshot path complete made_by added_bytes elsewhere_count builds_on? missing_count",
    "unread_record": "store path message",
    "refused_snapshot": "name message",
    "verified_store": "store url passed message? object_count? problems[store_problem]",
    "store_problem": "content_hash? path message status kept_by",
    "gc_store": "store url? yours message",
    "gc_snapshot": "+snapshot size_bytes message",
    "left_alone": "store pipeline path missing missing_count",
    "left_in": "store snapshot_count",
    "left_over": "store size_bytes",
    "after_all": "+snapshot message",
    "old_note": "lockfile host? status",
    "person_project": "person project",
    "note": "store person project last_used?",
    "not_forgotten": "store project message",
    # A run, a snapshot, the lockfile
    "pins": "lockfile written requires_chartbook? dependencies[dependency] events[pin] to_build[to_build] hint?",
    "pipeline_pins": "pipeline +pins",
    "dependency": "dependency linked snapshot{snapshot}?",
    "pin": "dependency id? status old? new? detail? what_changed",
    "to_build": "pipeline commit? repository? folder?",
    "output": "id kind status detail?",
    "inputs_check": "passed dependency_count pin_count problems[lock_problem]",
    "lock_problem": "status? dependency? id? message hint?",
    "outputs_check": "passed required message? checks[output_check] orphans[output_name] unlocked[output_name] date_col_drift[date_col_drift] skipped_sources",
    "output_name": "id kind in_cone?",
    "output_check": "+output_name status detail? drift_source?",
    "date_col_drift": "+output_name lock_date_col? manifest_date_col?",
    "made_snapshot": (
        "pipeline commit made_at made store_names passed_over let_through path complete? file_count? size_bytes? added_bytes? asset_ids not_built[unbuilt_asset]"
        " new_versions[new_version] rows_not_hashed[about_asset] documents_skipped[document] index_skipped?"
        " newest_snapshot{snapshot} replaced_snapshot{snapshot}? compared_to{snapshot}? rows_changed[about_asset]"
    ),
    "unbuilt_asset": "id declared_path",
    "new_version": "id version_name",
    "about_asset": "id message",
    "document": "name message",
    "older_output": "id declared_path changed_ids resting_ids",
    "step": "pipeline path origin to_snapshot outputs_check{outputs_check}? older_outputs[older_output] reviews_out_of_date_count? review_rules_not_met_count? reviewed_and_gone_count? reviews_problem?",
    "skipped_step": "pipeline path? message",
    "manifest_problem": "file line? position? section? field? message fault? ref? cited? expected? stored_value? stored_unit?",
    "restored_asset": "id path commit made_at size_bytes message?",
    "manifest": "path changed by_hand",
    "notebook": "path name",
    # Claims, tables, an audit, a lineage
    "citation": "macro number? file line position? cited? ref? passed unchecked message? fault? expected? stored_value? stored_unit? content_hash? warnings",
    "impacted_asset": "id kind via? depth snapshot{snapshot}? other_id?",
    "impacted_citation": "file line macro cited? id",
    "unlinked_number": "file line? position? section typed beside{cited_beside}? also_beside[cited_beside]",
    "cited_beside": "ref cited file line? stored_value stored_unit? matches",
    "message": "message",
    "violation": "id? rule severity message",
    "auditor": "auditor passed summary? data? findings[finding]",
    "finding": "id? code? severity message details?",
    "audited_asset": (
        "id kind name? spec_hash? content_hash? passed inline_passed inline_errors tex_check_count tex_errors lock_errors older_ids own_reviews{reviews}?"
        " cone[upstream_asset] open_holes shared_sources[shared_source] unprovenanced_ids verifiers[verifier] licenses[license] unresolved"
    ),
    "reviews": (
        "id kind spec_hash? content_hash? current_method[review] current_text[review] current_numbers[review] stale_method[review]"
        " stale_text[review] stale_numbers[review] unbuilt[review] stale_pipeline[review] open_hole unprovenanced"
    ),
    "review": "review? id? scope? target_hash? current source? adopted why? scores_hash? scores? fields",
    "upstream_asset": "+reviews commit?",
    "review_state": "+reviews method_review? text_review? numbers_review?",
    "to_review": "id scope state why? rule? to_type?",
    "verdict_not_counted": "verdict taken_back_by review_count",
    "shared_source": "id shared_by",
    "verifier": "tool target? status message? exit_code? stdout? stderr? note?",
    "license": "id expiration? expired message",
    "lineage": "label? pipeline? commit? made_at? checked? status seen stands_in tags let_through gaps children[lineage]",
    "versions_apart": "pipeline message hint read_by[read_by]",
    "audited_apart": "+versions_apart shared_by",
    "read_by": "reader commit? made_at?",
    # This machine
    "trusted_folder": "path level id? repository? since? worktrees",
    "trusted_repository": "repository level since?",
    "unmoved": "pipeline path?",
    "installed": "path version? changed version_before?",
    "skill": "+installed paths?",
}

_VALUES = "+asset {} data_format? path? spec_hash? content_hash? depends_on tags verified_by? values? table?"
_VALUE = "id value? unit? se? ci? p_value? n? bounds? range? note? source_value? source_unit?"
_WROTE = "id path changed"
_AUDIT = (
    "pipeline passed assets[audited_asset] violations[violation] auditors[auditor] problems[message] numbers[manifest_problem] "
    "citation_count outputs_check{outputs_check}? older_outputs[older_output] reviews_out_of_date[reviews] verdicts_not_counted[verdict_not_counted] versions_apart[audited_apart]"
)
_LOCK_CHECK = "lockfile passed inputs_check{inputs_check}? outputs_check{outputs_check}?"
_LISTS = ("pipelines", "dataframes", "charts", "tables", "notebooks", "notes", "models", "files", "claims")



def _ls_of(*lists: str) -> dict:
    """`chartbook ls KIND`, the same for every kind: the catalog's, and the project's own with their ``folder``."""
    return {f"ls {one}": f"catalog? pipeline? {one}[{'listed_dataframe' if one == 'dataframes' else 'listed_asset'}]" for one in lists}


RESULTS = {
    "add": "pipeline dependency path pins{pins}",
    "audit": _AUDIT,
    "audit --impact": "id assets[impacted_asset] citations[impacted_citation] depth_capped catalog? pipeline_count pipeline?",
    "catalog build": "catalog site url gc{gc}?",
    "catalog disable": "catalog pipeline disabled changed",
    "catalog enable": "catalog pipeline disabled changed",
    "catalog init": "catalog made",
    "catalog migrate": "catalog without_snapshot[unmoved]",
    "catalog open": "catalog site url opened up_to_date?",
    "charts draw": "charts[drawn_chart]",
    "charts get": _VALUE,
    "claims audit": _AUDIT,
    "claims audit --impact": "id assets[impacted_asset] citations[impacted_citation] depth_capped catalog? pipeline_count pipeline?",
    "claims check-tex": "passed citation_count citations[citation] tex_files appendices",
    "claims get": _VALUE,
    "claims show": _VALUES.format("body?"),
    "claims unlinked": "unlinked[unlinked_number] read_files cited_count",
    "claims write": _WROTE,
    "config": "catalog catalog_before?",
    "create-data-glimpses": "path changed asset_ids",
    "data get-docs": "text? path?",
    "data get-docs-path": "path",
    "data get-path": "path",
    "docs build": "site url",
    "docs open": "site url opened",
    "export tex": "path changed relative_to value_count exhibit_count",
    "get-docs": "text? path?",
    "index diff": "same index_changes[changed_field] added_assets[index_asset] removed_assets[index_asset] changed_assets[changed_asset]",
    "init": "path pipeline trusted git repository? template_commit?",
    "install agents": "skill{skill}? agents{installed}?",
    "install claude-skill": "+skill",
    "lineage": "snapshot_count rehashed_count? gap_count versions_apart[versions_apart] root{lineage}",
    "link": "pipeline path folder",
    "lock": "help",
    "lock --check": _LOCK_CHECK,
    "lock inputs": "+pins",
    "lock inputs --check": _LOCK_CHECK,
    "lock outputs": "lockfile written deleted up_to_date outputs[output] pending[output] skipped_sources requires_chartbook?",
    "lock outputs --check": _LOCK_CHECK,
    "ls": "catalog? " + " ".join(f"{one}[listed_asset]" for one in _LISTS),
    **_ls_of("charts", "claims", "dataframes", "files", "models", "notebooks", "notes"),
    "ls pipelines": "catalog? pipelines[listed_asset]",
    "ls stores": "catalog? stores[catalog_store]",
    **_ls_of("tables"),
    "ls versions": "catalog? snapshots[listed_snapshot]",
    "path": "path? paths?",
    "publish": "pipeline path file_count asset_ids not_staged reviews_not_staged dead_links[dead_link]",
    "push": None,  # it was removed, and says so: always an error
    "restore": "restored[restored_asset] not_restored[about_asset] arriving",
    "review add": "id review scope target_hash path changed requires_chartbook?",
    "review ls": "pipeline todo[to_review] assets[review_state] problems[message] verdicts_not_counted[verdict_not_counted]",
    "run": "script ran[step] skipped[skipped_step] inputs[pipeline_pins] outputs[output] snapshots[made_snapshot]",
    "run --check": "path passed problems[manifest_problem] not_built[manifest_problem]",
    "search": "query match_count results[match] by_kind by_pipeline",
    "snapshot": "+made_snapshot",
    "store add": "store url read_only catalog routed pipeline_ids in_use",
    "store export": "store pipeline path snapshots[moment] already_there[moment] refused[refused_snapshot] size_bytes",
    "store forget": "forgotten[note] not_forgotten[not_forgotten]",
    "store gc": (
        "stores[gc_store] kept[gc_snapshot] going[gc_snapshot] left_alone[left_alone] left_over[left_over] freed_bytes dry_run keep_days emptied_bytes"
        " moved moved_count moved_bytes kept_after_all[after_all]"
    ),
    "store gc --undo": "dry_run store_names ran_at? snapshot_count size_bytes earlier_count",
    "store import": "store path snapshots[moment] already_there[moment] refused[refused_snapshot] size_bytes",
    "store info": "catalog? cache set_by stores[store_info]",
    "store ls": "pipeline? stores[listed_store] snapshots[stored_snapshot] not_listed[unread_record]",
    "store migrate": "store? url? needed moved pipeline_count? snapshot_count? missing_count old_folder?",
    "store move": "pipeline store dry_run moved copied snapshot_count size_bytes rerouted used_by[person_project] left_in[left_in]",
    "store own": "store url owner? changed converted_count old_notes[old_note]",
    "store remove": "store catalog store_names",
    "store verify": "passed stores[verified_store]",
    "tables get": _VALUE,
    "tables show": _VALUES.format("tier? key_cols display_path?"),
    "tables write": _WROTE,
    "trust": "path id? repository? level worktrees",
    "trust --forget": "path repository? removed_count level? worktrees",
    "trust --list": "path everything ci_folder? folders[trusted_folder] repositories[trusted_repository]",
    "upgrade": "written diff old_catalog manifests[manifest] undecided_notebooks[notebook]",
}
OBJECTS["gc"] = RESULTS["store gc"]

#: What an error's ``code`` can be. A new kind of error may get a code of its own, and is ``failed`` until then
CODES = {
    "usage": "The line was typed wrong: an option, an argument or a command that is not there. The exit code is 2",
    "question": "The command asks something, and `hint` names the option that answers",
    "not_at_a_terminal": "The command asks a person, one answer at a time, and nobody is at a terminal. The error has `todo` too: the reviews left to give",
    "not_trusted": "The pipeline's folder is not trusted to run: `chartbook trust`",
    "not_found": "Nothing has that name: an asset, a pipeline, a version or a project",
    "store_unavailable": "A store is not there, or cannot be reached",
    "not_in_store": "What it depends on is in no store of yours. The error has `to_build` too: what to build and snapshot first, in that order. It is empty for a git dependency, which `chartbook run` builds itself",
    "script_failed": "The project's own script failed. The exit code is the script's",
    "check_failed": "The build ran, and a number in the text is not the one it made, or what it made is not as `chartbook.toml` says. The error has `problems` too, each as `chartbook run --check` gives it",
    "no_tool": "There is no ChartBook tool on this computer to run the command with",
    "interrupted": "It was stopped before it ended, as by Ctrl-C",
    "internal": "A fault in ChartBook",
    "failed": "Anything else: `message` says what",
}

#: The words of ``status`` in each object that has one. More may come
STATUSES = {
    "lineage": "working snapshot git results nothing no_snapshot missing mismatch unreadable",
    "lock_problem": "cycle differs display not_built not_in_store nothing_pinned other_side",
    "old_note": "elsewhere gone unreadable",
    "output": "locked updated unchanged removed skipped_lfs skipped_source skipped_unbuilt skipped_unreadable",
    "output_check": "exact match appended mismatch unbuilt unverifiable",
    "pin": (
        "pinned kept moved stale dropped not_built restored removed held renamed other_side both_sides redrawn unlocked stood_in differs lost unsynced display_away outside passed_over"
        " unchecked id_changed let_go relocated glob_name lfs no_snapshot store_away still_used unreachable fetched unfetched behind at_snapshot"
    ),
    "store_problem": "wrong_file no_record unreadable_record",
    "verifier": "passed failed skipped static_ok static_error",
}

#: What an error has beside its message and hint, by its code
ERRORS = {"not_in_store": "to_build[to_build]", "not_at_a_terminal": "todo[to_review]", "check_failed": "problems[manifest_problem]"}

#: The commands that can answer and still fail (``ok`` is false, with a ``result`` and no ``error``), each with the key that says what they found
FINDS = {
    "add": "events",
    "audit": "passed",
    "claims audit": "passed",
    "claims check-tex": "passed",
    "index diff": "same",
    "lock": "passed",
    "lock inputs": "events",
    "lock outputs": "passed",
    "restore": "not_restored",
    "run": "passed",
    "store export": "refused",
    "store forget": "not_forgotten",
    "store import": "refused",
    "store info": "message",
    "store ls": "message",
    "store verify": "passed",
}

#: What any command answers to these options
FOR_EVERY_COMMAND = {"--help": "help", "--version": "version"}


class Field(NamedTuple):
    key: str
    null: bool
    #: The object a list is of, or that stands under the key; None for a plain value
    of: Optional[str]


def fields(line: str) -> Iterator[Field]:
    """The fields of an object, from its line of keys."""
    for word in line.split():
        if word.startswith("+"):
            yield from fields(OBJECTS[word[1:]])
            continue
        key, of, null = re.fullmatch(r"(\w+)(?:[\[{](\w+)[\]}])?(\??)", word).groups()
        yield Field(key, bool(null), of)


def variants(command: str) -> list:
    """The answers a command can give, by what was typed: ``trust``, ``trust --forget`` and ``trust --list``."""
    return [name for name in RESULTS if name.split(" --")[0] == command and RESULTS[name] is not None]


# --- Holding a document to it ---------------------------------------------------


def _absolute(text: str) -> bool:
    return PurePosixPath(text).is_absolute() or PureWindowsPath(text).is_absolute()


def _is_time(text: str) -> bool:
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).tzinfo is not None
    except ValueError:
        return False


def _whole(value) -> bool:
    return type(value) is int


_FITS = {
    "text": lambda value: isinstance(value, str),
    "id": lambda value: isinstance(value, str) and value != "",
    "time": lambda value: isinstance(value, str) and _is_time(value),
    "day": lambda value: isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is not None,
    "path": lambda value: isinstance(value, str) and _absolute(value),
    "url": lambda value: isinstance(value, str) and value != "",
    "count": _whole,
    "bytes": lambda value: _whole(value) and value >= 0,
    "flag": lambda value: isinstance(value, bool),
    "texts": lambda value: isinstance(value, list) and all(isinstance(one, str) for one in value),
    "ids": lambda value: isinstance(value, list) and all(isinstance(one, str) and one for one in value),
    "paths": lambda value: isinstance(value, list) and all(isinstance(one, str) and _absolute(one) for one in value),
    "counts": lambda value: isinstance(value, dict) and all(_whole(one) for one in value.values()),
    "any": lambda value: True,
}


def _wrong_in(value, line: str, at: str) -> list:
    if not isinstance(value, dict):
        return [f"{at} is {value!r}, and not an object"]
    said = []
    wanted = {field.key: field for field in fields(line)}
    said += [f"{at} has no {key!r}" for key in wanted if key not in value]
    said += [f"{at} has {key!r}, which is written down nowhere" for key in value if key not in wanted]
    for key, field in wanted.items():
        if key not in value:
            continue
        found, kind, here = value[key], KEYS[key][0], f"{at}.{key}"
        if found is None:
            said += [] if field.null else [f"{here} is null"]
        elif kind == "list":
            if isinstance(found, list):
                said += [wrong for number, one in enumerate(found) for wrong in _wrong_in(one, OBJECTS[field.of], f"{here}[{number}]")]
            else:
                said.append(f"{here} is no list: {found!r}")
        elif kind == "object":
            said += _wrong_in(found, OBJECTS[field.of], here)
        elif not _FITS[kind](found):
            said.append(f"{here} is not {TYPES[kind]}: {found!r}")
        elif key == "status" and not any(line in (OBJECTS[name], RESULTS.get(name)) and found in words.split() for name, words in STATUSES.items()):
            said.append(f"{here} is {found!r}, which STATUSES does not have")
        elif kind == "text" and found in ("", "-") and key not in _MAY_BE_EMPTY:
            said.append(f"{here} is {found!r}: what is not there is null")
    return said


#: Texts that are there and empty: a page with nothing on it, a diff of nothing, and what a person typed
_MAY_BE_EMPTY = ("text", "diff", "query", "body", "cited", "stdout", "stderr")


def wrong_with(document) -> list:
    """What in a document is not as it is written down here, a line for each; empty for one that is."""
    from chartbook._answers import SCHEMA

    if not isinstance(document, dict):
        return ["the document is no object"]
    answer = "result" if "result" in document else "error"
    said = []
    if list(document) != ["schema", "command", "chartbook", "ok", answer, "warnings"]:
        return [f"the document has the keys {list(document)}"]
    if document["schema"] != SCHEMA:
        said.append(f"schema is {document['schema']!r}")
    if not isinstance(document["ok"], bool) or not isinstance(document["chartbook"], str):
        said.append("ok is true or false, and chartbook the version")
    if not _FITS["texts"](document["warnings"]):
        said.append(f"warnings is no list of texts: {document['warnings']!r}")
    command = document["command"]
    if answer == "error":
        error = document["error"]
        if document["ok"]:
            said.append("ok is true beside an error")
        if isinstance(error, dict) and error.get("code") in ERRORS:
            said += _wrong_in({key: error[key] for key in list(error)[3:]}, ERRORS[error["code"]], "error")
            error = {key: error[key] for key in list(error)[:3]}
        if not isinstance(error, dict) or list(error) != ["code", "message", "hint"] or error["code"] not in CODES or not isinstance(error["message"], str) or not error["message"].strip():
            said.append(f"error is a code, a message and a hint: {error!r}")
        elif error["hint"] is not None and (not isinstance(error["hint"], str) or not error["hint"].strip()):
            said.append(f"error.hint is a text or null: {error['hint']!r}")
        return said
    if document["result"] is not None and set(document["result"]) in ({"help"}, {"version"}) and document["ok"]:
        return said
    if not document["ok"] and command not in FINDS:
        said.append(f"ok is false without an error, and FINDS does not say what {command!r} finds")
    tried = [_wrong_in(document["result"], RESULTS[name], "result") for name in variants(command or "")]
    if not tried:
        return [*said, f"{command!r} has no line in RESULTS"]
    return said + min(tried, key=len)


# --- The reference page ---------------------------------------------------------

BEGIN, END = "<!-- Made by `python -m chartbook._answer_shapes`: do not edit this part -->", "<!-- The end of what is made -->"


def _said(line: str) -> str:
    """The fields of an object, as the reference page lists them."""
    said = []
    for key, null, of in fields(line):
        kind = KEYS[key][0]
        said.append(f"`{key}`" + ("?" if null else "") + (f" [{of}]" if kind == "list" else f" {{{of}}}" if kind == "object" else ""))
    return ", ".join(said)


def as_page() -> str:
    """The part of ``docs_src/reference/json.md`` that is made from what is written down here."""
    reached: dict = {}

    def reach(line: str) -> None:
        for field in fields(line):
            if field.of and field.of not in reached:
                reached[field.of] = None
                reach(OBJECTS[field.of])

    lines = [BEGIN, "", "(json-error-codes)=", "", "### The code of an error", "", "| `code` | What stopped the command |", "|---|---|"]
    lines += [f"| `{code}` | {words} |" for code, words in CODES.items()]
    lines += ["", "### The result of each command", "", "| Command | Keys of `result` |", "|---|---|"]
    for name, shape in RESULTS.items():
        lines.append(f"| `chartbook {name}` | {'always an `error`' if shape is None else _said(shape)} |")
        reach(shape or "")
    lines += ["", "### The objects in them", "", "| Object | Keys |", "|---|---|"]
    lines += [f"| {name} | {_said(OBJECTS[name])} |" for name in sorted(reached)]
    lines += ["", "### The words of `status`", "", "`detail` or `message` beside it says the rest. More words may come.", "", "| Object | `status` |", "|---|---|"]
    lines += [f"| {name} | {', '.join(f'`{word}`' for word in words.split())} |" for name, words in STATUSES.items()]
    lines += ["", "### Every key", "", "| Key | Type | What it says |", "|---|---|---|"]
    lines += [f"| `{key}` | {TYPES[kind]} | {words} |" for key, (kind, words) in KEYS.items()]
    return "\n".join([*lines, "", END])


if __name__ == "__main__":
    from pathlib import Path

    page = Path(__file__).resolve().parents[2] / "docs_src" / "reference" / "json.md"
    before, _, rest = page.read_text(encoding="utf-8").partition(BEGIN)
    page.write_text(before + as_page() + rest.partition(END)[2], encoding="utf-8", newline="\n")
