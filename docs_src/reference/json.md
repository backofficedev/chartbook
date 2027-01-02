# Machine-readable output

Every command prints for a person, and answers in JSON with `--json`. The flag goes after the command, and is the same for all of them:

```console
$ chartbook ls dataframes --json
{
  "schema": "chartbook/cli/v1",
  "command": "ls dataframes",
  "chartbook": "0.9.0",
  "ok": true,
  "result": {
    "catalog": "/home/ana/.chartbook/catalog.toml",
    "pipeline": null,
    "dataframes": [
      {
        "id": "acme/rates:dataframe/returns",
        "kind": "dataframe",
        "pipeline": "acme/rates",
        "name": "Returns",
        "description": "Daily returns",
        "commit": "0000000000000000000000000000000000000005",
        "made_at": "2026-01-05T12:00:00Z",
        "store": "default",
        "content_hash": "sha256:5555555555555555555555555555555555555555555555555555555555555555",
        "folder": null,
        "row_count": 2500,
        "columns": [
          {
            "column": "day",
            "dtype": "date"
          },
          {
            "column": "ret",
            "dtype": "float64"
          }
        ]
      }
    ]
  },
  "warnings": []
}
```

Use it from a script, from an agent, or from a language that has no ChartBook package.

## What you can count on

- **Standard output is one JSON document and nothing else**, on success and on failure. What a command, a build script or a library prints goes to standard error.
- **`warnings` has the warnings and notes** that a person is told, one text for each.
- **`ok` is true exactly where the exit code is 0.** The exit code is the same with and without `--json`.
- **`result` is always an object**, and has every key listed below, with null for what is not there. A key means the same in every command.
- Paths are absolute. Times are ISO 8601 with their zone, as `2026-12-24T04:32:49Z`. Sizes are in bytes. The document is UTF-8. A number that is not finite (`NaN`, infinity) is null.
- **Nothing is asked**, by the build script either: at a terminal it reads an empty input. Where a command would ask, the error names the option that answers, as `--yes` does for `chartbook store gc`.
- `--watch` builds until you stop it, so it does not go with `--json`.

A command that could not do what you asked has an `error`, and no `result`. (A later version may add a `result` with the part that was done, so look at `ok` or `error`, and not at whether there is a `result`.)

For example:

```console
$ chartbook store gc --json
{
  "schema": "chartbook/cli/v1",
  "command": "store gc",
  "chartbook": "0.9.0",
  "ok": false,
  "error": {
    "code": "question",
    "message": "The command asks a question here, and with --json nothing is asked.",
    "hint": "--yes answers it. The question: Move these 4 snapshots to the trash for 30 days?"
  },
  "warnings": []
}
```

`code` is one word for a program: {ref}`the list <json-error-codes>`. `message` is what is wrong, for a person, and its words may change. `hint` is what to do about it, or null.

A command that was killed, or whose reader or disk could not take the answer, leaves none or a part of one: look at the exit code before you read it.

A check that finds something wrong did what you asked: `ok` is false, and there is a `result`, which says what it found. Most have `passed`:

```bash
chartbook audit --json | jq '.result | {passed, violations}'
```

A new version may add a key, a `code` or a word of `status`: take one you do not know as you would take `failed`. `schema` changes where one goes, or means something else.

## Read it

An `id` from `chartbook ls` is what `chartbook path` takes, in any folder: it answers with the file in the newest snapshot, or in the one that the project you are in pins.

::::{tab-set}

:::{tab-item} Shell
```bash
chartbook ls dataframes --json | jq -r '.result.dataframes[].id'
```

Stop where the command failed, and say why:

```bash
if ! answer=$(chartbook path dataframe/returns --json 2>/dev/null); then
  jq -r '.error.message' <<< "$answer" >&2
  exit 1
fi
jq -r '.result.path' <<< "$answer"
```
:::

:::{tab-item} Python
```python
import json, subprocess

done = subprocess.run(["chartbook", "ls", "dataframes", "--json"], stdout=subprocess.PIPE)
answer = json.loads(done.stdout)
if "error" in answer:
    raise SystemExit(answer["error"]["message"])
for one in answer["result"]["dataframes"]:
    print(one["id"], one["name"])
```

To read data in Python, use {doc}`chartbook.data <api>`.
:::

:::{tab-item} R
```r
library(jsonlite)

chartbook <- function(...) {
  lines <- suppressWarnings(system2("chartbook", shQuote(c(..., "--json")), stdout = TRUE))
  answer <- fromJSON(paste(lines, collapse = "\n"))
  if (!is.null(answer$error)) stop(answer$error$message)
  answer$result
}

dataframes <- chartbook("ls", "dataframes")$dataframes
file <- chartbook("path", dataframes$id[1])$path
returns <- arrow::read_parquet(file)
```
:::

:::{tab-item} Julia
```julia
using JSON

command = ignorestatus(`chartbook path dataframe/returns --json`)
answer = JSON.parse(read(command, String))
haskey(answer, "error") && error(answer["error"]["message"])
answer["result"]["path"]
```
:::

::::

## What each command answers

- `path`? may be null. The others never are.
- `snapshots` [stored_snapshot] is a list of objects, and `trash` {trash} is one object. The second table has the keys of each.
- The third table says what every key means.

`--help` answers with `help`, the text a person reads, and `--version` with `version`.

<!-- Made by `python -m chartbook._answer_shapes`: do not edit this part -->

(json-error-codes)=

### The code of an error

| `code` | What stopped the command |
|---|---|
| `usage` | The line was typed wrong: an option, an argument or a command that is not there. The exit code is 2 |
| `question` | The command asks something, and `hint` names the option that answers |
| `not_at_a_terminal` | The command asks a person, one answer at a time, and nobody is at a terminal. The error has `todo` too: the reviews left to give |
| `not_trusted` | The pipeline's folder is not trusted to run: `chartbook trust` |
| `not_found` | Nothing has that name: an asset, a pipeline, a version or a project |
| `store_unavailable` | A store is not there, or cannot be reached |
| `not_in_store` | What it depends on is in no store of yours. The error has `to_build` too: what to build and snapshot first, in that order. It is empty for a git dependency, which `chartbook run` builds itself |
| `script_failed` | The project's own script failed. The exit code is the script's |
| `check_failed` | The build ran, and a number in the text is not the one it made, or what it made is not as `chartbook.toml` says. The error has `problems` too, each as `chartbook run --check` gives it |
| `no_tool` | There is no ChartBook tool on this computer to run the command with |
| `interrupted` | It was stopped before it ended, as by Ctrl-C |
| `internal` | A fault in ChartBook |
| `failed` | Anything else: `message` says what |

### The result of each command

| Command | Keys of `result` |
|---|---|
| `chartbook add` | `pipeline`, `dependency`, `path`, `pins` {pins} |
| `chartbook audit` | `pipeline`, `passed`, `assets` [audited_asset], `violations` [violation], `auditors` [auditor], `problems` [message], `numbers` [manifest_problem], `citation_count`, `outputs_check`? {outputs_check}, `older_outputs` [older_output], `reviews_out_of_date` [reviews], `verdicts_not_counted` [verdict_not_counted], `versions_apart` [audited_apart] |
| `chartbook audit --impact` | `id`, `assets` [impacted_asset], `citations` [impacted_citation], `depth_capped`, `catalog`?, `pipeline_count`, `pipeline`? |
| `chartbook catalog build` | `catalog`, `site`, `url`, `gc`? {gc} |
| `chartbook catalog disable` | `catalog`, `pipeline`, `disabled`, `changed` |
| `chartbook catalog enable` | `catalog`, `pipeline`, `disabled`, `changed` |
| `chartbook catalog init` | `catalog`, `made` |
| `chartbook catalog migrate` | `catalog`, `without_snapshot` [unmoved] |
| `chartbook catalog open` | `catalog`, `site`, `url`, `opened`, `up_to_date`? |
| `chartbook charts draw` | `charts` [drawn_chart] |
| `chartbook charts get` | `id`, `value`?, `unit`?, `se`?, `ci`?, `p_value`?, `n`?, `bounds`?, `range`?, `note`?, `source_value`?, `source_unit`? |
| `chartbook claims audit` | `pipeline`, `passed`, `assets` [audited_asset], `violations` [violation], `auditors` [auditor], `problems` [message], `numbers` [manifest_problem], `citation_count`, `outputs_check`? {outputs_check}, `older_outputs` [older_output], `reviews_out_of_date` [reviews], `verdicts_not_counted` [verdict_not_counted], `versions_apart` [audited_apart] |
| `chartbook claims audit --impact` | `id`, `assets` [impacted_asset], `citations` [impacted_citation], `depth_capped`, `catalog`?, `pipeline_count`, `pipeline`? |
| `chartbook claims check-tex` | `passed`, `citation_count`, `citations` [citation], `tex_files`, `appendices` |
| `chartbook claims get` | `id`, `value`?, `unit`?, `se`?, `ci`?, `p_value`?, `n`?, `bounds`?, `range`?, `note`?, `source_value`?, `source_unit`? |
| `chartbook claims show` | `id`, `kind`, `pipeline`?, `name`?, `description`?, `body`?, `data_format`?, `path`?, `spec_hash`?, `content_hash`?, `depends_on`, `tags`, `verified_by`?, `values`?, `table`? |
| `chartbook claims unlinked` | `unlinked` [unlinked_number], `read_files`, `cited_count` |
| `chartbook claims write` | `id`, `path`, `changed` |
| `chartbook config` | `catalog`, `catalog_before`? |
| `chartbook create-data-glimpses` | `path`, `changed`, `asset_ids` |
| `chartbook data get-docs` | `text`?, `path`? |
| `chartbook data get-docs-path` | `path` |
| `chartbook data get-path` | `path` |
| `chartbook docs build` | `site`, `url` |
| `chartbook docs open` | `site`, `url`, `opened` |
| `chartbook export tex` | `path`, `changed`, `relative_to`, `value_count`, `exhibit_count` |
| `chartbook get-docs` | `text`?, `path`? |
| `chartbook index diff` | `same`, `index_changes` [changed_field], `added_assets` [index_asset], `removed_assets` [index_asset], `changed_assets` [changed_asset] |
| `chartbook init` | `path`, `pipeline`, `trusted`, `git`, `repository`?, `template_commit`? |
| `chartbook install agents` | `skill`? {skill}, `agents`? {installed} |
| `chartbook install claude-skill` | `path`, `version`?, `changed`, `version_before`?, `paths`? |
| `chartbook lineage` | `snapshot_count`, `rehashed_count`?, `gap_count`, `versions_apart` [versions_apart], `root` {lineage} |
| `chartbook link` | `pipeline`, `path`, `folder` |
| `chartbook lock` | `help` |
| `chartbook lock --check` | `lockfile`, `passed`, `inputs_check`? {inputs_check}, `outputs_check`? {outputs_check} |
| `chartbook lock inputs` | `lockfile`, `written`, `requires_chartbook`?, `dependencies` [dependency], `events` [pin], `to_build` [to_build], `hint`? |
| `chartbook lock inputs --check` | `lockfile`, `passed`, `inputs_check`? {inputs_check}, `outputs_check`? {outputs_check} |
| `chartbook lock outputs` | `lockfile`, `written`, `deleted`, `up_to_date`, `outputs` [output], `pending` [output], `skipped_sources`, `requires_chartbook`? |
| `chartbook lock outputs --check` | `lockfile`, `passed`, `inputs_check`? {inputs_check}, `outputs_check`? {outputs_check} |
| `chartbook ls` | `catalog`?, `pipelines` [listed_asset], `dataframes` [listed_asset], `charts` [listed_asset], `tables` [listed_asset], `notebooks` [listed_asset], `notes` [listed_asset], `models` [listed_asset], `files` [listed_asset], `claims` [listed_asset] |
| `chartbook ls charts` | `catalog`?, `pipeline`?, `charts` [listed_asset] |
| `chartbook ls claims` | `catalog`?, `pipeline`?, `claims` [listed_asset] |
| `chartbook ls dataframes` | `catalog`?, `pipeline`?, `dataframes` [listed_dataframe] |
| `chartbook ls files` | `catalog`?, `pipeline`?, `files` [listed_asset] |
| `chartbook ls models` | `catalog`?, `pipeline`?, `models` [listed_asset] |
| `chartbook ls notebooks` | `catalog`?, `pipeline`?, `notebooks` [listed_asset] |
| `chartbook ls notes` | `catalog`?, `pipeline`?, `notes` [listed_asset] |
| `chartbook ls pipelines` | `catalog`?, `pipelines` [listed_asset] |
| `chartbook ls stores` | `catalog`?, `stores` [catalog_store] |
| `chartbook ls tables` | `catalog`?, `pipeline`?, `tables` [listed_asset] |
| `chartbook ls versions` | `catalog`?, `snapshots` [listed_snapshot] |
| `chartbook path` | `path`?, `paths`? |
| `chartbook publish` | `pipeline`, `path`, `file_count`, `asset_ids`, `not_staged`, `reviews_not_staged`, `dead_links` [dead_link] |
| `chartbook push` | always an `error` |
| `chartbook restore` | `restored` [restored_asset], `not_restored` [about_asset], `arriving` |
| `chartbook review add` | `id`, `review`, `scope`, `target_hash`, `path`, `changed`, `requires_chartbook`? |
| `chartbook review ls` | `pipeline`, `todo` [to_review], `assets` [review_state], `problems` [message], `verdicts_not_counted` [verdict_not_counted] |
| `chartbook run` | `script`, `ran` [step], `skipped` [skipped_step], `inputs` [pipeline_pins], `outputs` [output], `snapshots` [made_snapshot] |
| `chartbook run --check` | `path`, `passed`, `problems` [manifest_problem], `not_built` [manifest_problem] |
| `chartbook search` | `query`, `match_count`, `results` [match], `by_kind`, `by_pipeline` |
| `chartbook snapshot` | `pipeline`, `commit`, `made_at`, `made`, `store_names`, `passed_over`, `let_through`, `path`, `complete`?, `file_count`?, `size_bytes`?, `added_bytes`?, `asset_ids`, `not_built` [unbuilt_asset], `new_versions` [new_version], `rows_not_hashed` [about_asset], `documents_skipped` [document], `index_skipped`?, `newest_snapshot` {snapshot}, `replaced_snapshot`? {snapshot}, `compared_to`? {snapshot}, `rows_changed` [about_asset] |
| `chartbook store add` | `store`, `url`, `read_only`, `catalog`, `routed`, `pipeline_ids`, `in_use` |
| `chartbook store export` | `store`, `pipeline`, `path`, `snapshots` [moment], `already_there` [moment], `refused` [refused_snapshot], `size_bytes` |
| `chartbook store forget` | `forgotten` [note], `not_forgotten` [not_forgotten] |
| `chartbook store gc` | `stores` [gc_store], `kept` [gc_snapshot], `going` [gc_snapshot], `left_alone` [left_alone], `left_over` [left_over], `freed_bytes`, `dry_run`, `keep_days`, `emptied_bytes`, `moved`, `moved_count`, `moved_bytes`, `kept_after_all` [after_all] |
| `chartbook store gc --undo` | `dry_run`, `store_names`, `ran_at`?, `snapshot_count`, `size_bytes`, `earlier_count` |
| `chartbook store import` | `store`, `path`, `snapshots` [moment], `already_there` [moment], `refused` [refused_snapshot], `size_bytes` |
| `chartbook store info` | `catalog`?, `cache`, `set_by`, `stores` [store_info] |
| `chartbook store ls` | `pipeline`?, `stores` [listed_store], `snapshots` [stored_snapshot], `not_listed` [unread_record] |
| `chartbook store migrate` | `store`?, `url`?, `needed`, `moved`, `pipeline_count`?, `snapshot_count`?, `missing_count`, `old_folder`? |
| `chartbook store move` | `pipeline`, `store`, `dry_run`, `moved`, `copied`, `snapshot_count`, `size_bytes`, `rerouted`, `used_by` [person_project], `left_in` [left_in] |
| `chartbook store own` | `store`, `url`, `owner`?, `changed`, `converted_count`, `old_notes` [old_note] |
| `chartbook store remove` | `store`, `catalog`, `store_names` |
| `chartbook store verify` | `passed`, `stores` [verified_store] |
| `chartbook tables get` | `id`, `value`?, `unit`?, `se`?, `ci`?, `p_value`?, `n`?, `bounds`?, `range`?, `note`?, `source_value`?, `source_unit`? |
| `chartbook tables show` | `id`, `kind`, `pipeline`?, `name`?, `description`?, `tier`?, `key_cols`, `display_path`?, `data_format`?, `path`?, `spec_hash`?, `content_hash`?, `depends_on`, `tags`, `verified_by`?, `values`?, `table`? |
| `chartbook tables write` | `id`, `path`, `changed` |
| `chartbook trust` | `path`, `id`?, `repository`?, `level`, `worktrees` |
| `chartbook trust --forget` | `path`, `repository`?, `removed_count`, `level`?, `worktrees` |
| `chartbook trust --list` | `path`, `everything`, `ci_folder`?, `folders` [trusted_folder], `repositories` [trusted_repository] |
| `chartbook upgrade` | `written`, `diff`, `old_catalog`, `manifests` [manifest], `undecided_notebooks` [notebook] |

### The objects in them

| Object | Keys |
|---|---|
| about_asset | `id`, `message` |
| after_all | `pipeline`, `commit`, `made_at`, `store`?, `message` |
| audited_apart | `pipeline`, `message`, `hint`, `read_by` [read_by], `shared_by` |
| audited_asset | `id`, `kind`, `name`?, `spec_hash`?, `content_hash`?, `passed`, `inline_passed`, `inline_errors`, `tex_check_count`, `tex_errors`, `lock_errors`, `older_ids`, `own_reviews`? {reviews}, `cone` [upstream_asset], `open_holes`, `shared_sources` [shared_source], `unprovenanced_ids`, `verifiers` [verifier], `licenses` [license], `unresolved` |
| auditor | `auditor`, `passed`, `summary`?, `data`?, `findings` [finding] |
| catalog_store | `store`, `url`, `read_only`, `reachable`, `takes_new_snapshots`, `routed` |
| changed_asset | `id`, `kind`, `said`, `changes` [changed_field] |
| changed_field | `field`, `before`?, `after`? |
| citation | `macro`, `number`?, `file`, `line`, `position`?, `cited`?, `ref`?, `passed`, `unchecked`, `message`?, `fault`?, `expected`?, `stored_value`?, `stored_unit`?, `content_hash`?, `warnings` |
| cited_beside | `ref`, `cited`, `file`, `line`?, `stored_value`, `stored_unit`?, `matches` |
| column | `column`, `dtype` |
| date_col_drift | `id`, `kind`, `in_cone`?, `lock_date_col`?, `manifest_date_col`? |
| dead_link | `page`, `target` |
| dependency | `dependency`, `linked`, `snapshot`? {snapshot} |
| document | `name`, `message` |
| drawn_chart | `id`, `paths`, `changed` |
| finding | `id`?, `code`?, `severity`, `message`, `details`? |
| gc | `stores` [gc_store], `kept` [gc_snapshot], `going` [gc_snapshot], `left_alone` [left_alone], `left_over` [left_over], `freed_bytes`, `dry_run`, `keep_days`, `emptied_bytes`, `moved`, `moved_count`, `moved_bytes`, `kept_after_all` [after_all] |
| gc_snapshot | `pipeline`, `commit`, `made_at`, `store`?, `size_bytes`, `message` |
| gc_store | `store`, `url`?, `yours`, `message` |
| held | `pipeline`, `snapshot_count` |
| impacted_asset | `id`, `kind`, `via`?, `depth`, `snapshot`? {snapshot}, `other_id`? |
| impacted_citation | `file`, `line`, `macro`, `cited`?, `id` |
| index_asset | `id`, `kind` |
| inputs_check | `passed`, `dependency_count`, `pin_count`, `problems` [lock_problem] |
| installed | `path`, `version`?, `changed`, `version_before`? |
| left_alone | `store`, `pipeline`, `path`, `missing`, `missing_count` |
| left_in | `store`, `snapshot_count` |
| left_over | `store`, `size_bytes` |
| license | `id`, `expiration`?, `expired`, `message` |
| lineage | `label`?, `pipeline`?, `commit`?, `made_at`?, `checked`?, `status`, `seen`, `stands_in`, `tags`, `let_through`, `gaps`, `children` [lineage] |
| listed_asset | `id`, `kind`, `pipeline`?, `name`?, `description`?, `commit`?, `made_at`?, `store`?, `content_hash`?, `folder`? |
| listed_dataframe | `id`, `kind`, `pipeline`?, `name`?, `description`?, `commit`?, `made_at`?, `store`?, `content_hash`?, `folder`?, `row_count`?, `columns`? [column] |
| listed_snapshot | `pipeline`, `commit`, `made_at`, `store`?, `let_through` |
| listed_store | `store`, `url`, `reachable`, `message`? |
| lock_problem | `status`?, `dependency`?, `id`?, `message`, `hint`? |
| made_snapshot | `pipeline`, `commit`, `made_at`, `made`, `store_names`, `passed_over`, `let_through`, `path`, `complete`?, `file_count`?, `size_bytes`?, `added_bytes`?, `asset_ids`, `not_built` [unbuilt_asset], `new_versions` [new_version], `rows_not_hashed` [about_asset], `documents_skipped` [document], `index_skipped`?, `newest_snapshot` {snapshot}, `replaced_snapshot`? {snapshot}, `compared_to`? {snapshot}, `rows_changed` [about_asset] |
| manifest | `path`, `changed`, `by_hand` |
| manifest_problem | `file`, `line`?, `position`?, `section`?, `field`?, `message`, `fault`?, `ref`?, `cited`?, `expected`?, `stored_value`?, `stored_unit`? |
| match | `id`, `kind`, `pipeline`?, `name`?, `description`?, `tags`, `snippet`?, `collection`?, `lead_id`?, `note_count`? |
| message | `message` |
| moment | `pipeline`, `commit`, `made_at` |
| new_version | `id`, `version_name` |
| not_forgotten | `store`, `project`, `message` |
| note | `store`, `person`, `project`, `last_used`? |
| notebook | `path`, `name` |
| old_note | `lockfile`, `host`?, `status` |
| older_output | `id`, `declared_path`, `changed_ids`, `resting_ids` |
| output | `id`, `kind`, `status`, `detail`? |
| output_check | `id`, `kind`, `in_cone`?, `status`, `detail`?, `drift_source`? |
| output_name | `id`, `kind`, `in_cone`? |
| outputs_check | `passed`, `required`, `message`?, `checks` [output_check], `orphans` [output_name], `unlocked` [output_name], `date_col_drift` [date_col_drift], `skipped_sources` |
| person_project | `person`, `project` |
| pin | `dependency`, `id`?, `status`, `old`?, `new`?, `detail`?, `what_changed` |
| pins | `lockfile`, `written`, `requires_chartbook`?, `dependencies` [dependency], `events` [pin], `to_build` [to_build], `hint`? |
| pipeline_pins | `pipeline`, `lockfile`, `written`, `requires_chartbook`?, `dependencies` [dependency], `events` [pin], `to_build` [to_build], `hint`? |
| read_by | `reader`, `commit`?, `made_at`? |
| refused_snapshot | `name`, `message` |
| restored_asset | `id`, `path`, `commit`, `made_at`, `size_bytes`, `message`? |
| review | `review`?, `id`?, `scope`?, `target_hash`?, `current`, `source`?, `adopted`, `why`?, `scores_hash`?, `scores`?, `fields` |
| review_state | `id`, `kind`, `spec_hash`?, `content_hash`?, `current_method` [review], `current_text` [review], `current_numbers` [review], `stale_method` [review], `stale_text` [review], `stale_numbers` [review], `unbuilt` [review], `stale_pipeline` [review], `open_hole`, `unprovenanced`, `method_review`?, `text_review`?, `numbers_review`? |
| reviews | `id`, `kind`, `spec_hash`?, `content_hash`?, `current_method` [review], `current_text` [review], `current_numbers` [review], `stale_method` [review], `stale_text` [review], `stale_numbers` [review], `unbuilt` [review], `stale_pipeline` [review], `open_hole`, `unprovenanced` |
| shared_source | `id`, `shared_by` |
| skill | `path`, `version`?, `changed`, `version_before`?, `paths`? |
| skipped_step | `pipeline`, `path`?, `message` |
| snapshot | `pipeline`, `commit`, `made_at`, `store`? |
| snapshots_size | `snapshot_count`, `size_bytes` |
| step | `pipeline`, `path`, `origin`, `to_snapshot`, `outputs_check`? {outputs_check}, `older_outputs` [older_output], `reviews_out_of_date_count`?, `review_rules_not_met_count`?, `reviewed_and_gone_count`?, `reviews_problem`? |
| store_info | `store`, `url`, `read_only`, `reachable`, `message`?, `owner`?, `yours`, `holds`? [held], `routed`, `newest`?, `unreadable_count`?, `clearable`? {snapshots_size}, `trash`? {trash} |
| store_problem | `content_hash`?, `path`, `message`, `status`, `kept_by` |
| stored_snapshot | `pipeline`, `commit`, `made_at`, `store`?, `path`, `complete`, `made_by`, `added_bytes`, `elsewhere_count`, `builds_on`?, `missing_count` |
| to_build | `pipeline`, `commit`?, `repository`?, `folder`? |
| to_review | `id`, `scope`, `state`, `why`?, `rule`?, `to_type`? |
| trash | `run_count`, `size_bytes` |
| trusted_folder | `path`, `level`, `id`?, `repository`?, `since`?, `worktrees` |
| trusted_repository | `repository`, `level`, `since`? |
| unbuilt_asset | `id`, `declared_path` |
| unlinked_number | `file`, `line`?, `position`?, `section`, `typed`, `beside`? {cited_beside}, `also_beside` [cited_beside] |
| unmoved | `pipeline`, `path`? |
| unread_record | `store`, `path`, `message` |
| upstream_asset | `id`, `kind`, `spec_hash`?, `content_hash`?, `current_method` [review], `current_text` [review], `current_numbers` [review], `stale_method` [review], `stale_text` [review], `stale_numbers` [review], `unbuilt` [review], `stale_pipeline` [review], `open_hole`, `unprovenanced`, `commit`? |
| verdict_not_counted | `verdict`, `taken_back_by`, `review_count` |
| verified_store | `store`, `url`, `passed`, `message`?, `object_count`?, `problems` [store_problem] |
| verifier | `tool`, `target`?, `status`, `message`?, `exit_code`?, `stdout`?, `stderr`?, `note`? |
| versions_apart | `pipeline`, `message`, `hint`, `read_by` [read_by] |
| violation | `id`?, `rule`, `severity`, `message` |

### The words of `status`

`detail` or `message` beside it says the rest. More words may come.

| Object | `status` |
|---|---|
| lineage | `working`, `snapshot`, `git`, `results`, `nothing`, `no_snapshot`, `missing`, `mismatch`, `unreadable` |
| lock_problem | `cycle`, `differs`, `display`, `not_built`, `not_in_store`, `nothing_pinned`, `other_side` |
| old_note | `elsewhere`, `gone`, `unreadable` |
| output | `locked`, `updated`, `unchanged`, `removed`, `skipped_lfs`, `skipped_source`, `skipped_unbuilt`, `skipped_unreadable` |
| output_check | `exact`, `match`, `appended`, `mismatch`, `unbuilt`, `unverifiable` |
| pin | `pinned`, `kept`, `moved`, `stale`, `dropped`, `not_built`, `restored`, `removed`, `held`, `renamed`, `other_side`, `both_sides`, `redrawn`, `unlocked`, `stood_in`, `differs`, `lost`, `unsynced`, `display_away`, `outside`, `passed_over`, `unchecked`, `id_changed`, `let_go`, `relocated`, `glob_name`, `lfs`, `no_snapshot`, `store_away`, `still_used`, `unreachable`, `fetched`, `unfetched`, `behind`, `at_snapshot` |
| store_problem | `wrong_file`, `no_record`, `unreadable_record` |
| verifier | `passed`, `failed`, `skipped`, `static_ok`, `static_error` |

### Every key

| Key | Type | What it says |
|---|---|---|
| `added_assets` | a list of objects | What the second index has and the first has not |
| `added_bytes` | bytes | The bytes in the snapshot's own folder, which it added to the store |
| `adopted` | true or false | Whether the review is of a snapshot of another pipeline, and counts here |
| `after` | any JSON | The value in the second index |
| `agents` | an object | The ChartBook section of the project's AGENTS.md; null where there is no project |
| `already_there` | a list of objects | Snapshots that were there before, and are as they were |
| `also_beside` | a list of objects | The citations of other values that are written as the number is: of which it is a copy cannot be told. One that the number differs from comes first, in `beside` |
| `appendices` | a list of paths | The files that `\cbclaimsappendix` had written |
| `arriving` | a list of texts | Pipelines whose snapshots a sync is still bringing |
| `asset_ids` | a list of IDs | The assets |
| `assets` | a list of objects | The assets |
| `auditor` | text | The name of an auditor of your own |
| `auditors` | a list of objects | What the pipeline's own auditors found |
| `before` | any JSON | The value in the first index |
| `beside` | an object | The citation the number sits beside: one that writes the same number, or writes it with the other sign, or one whose unit it has and whose stored value it is within 5% of; null, with `--all`, for a number beside none |
| `body` | text | What the claim says, as the manifest has it |
| `bounds` | any JSON | The lowest and the highest that the value could be |
| `builds_on` | text | The complete snapshot, by its folder's name, that keeps the rest of an increment's files |
| `by_hand` | a list of texts | What is left for a person to change in the file |
| `by_kind` | an object of whole numbers | How many matches there are of each kind |
| `by_pipeline` | an object of whole numbers | How many matches there are in each pipeline |
| `cache` | a path | Where what is read from a remote store is kept |
| `catalog` | a path | The catalog's `catalog.toml`, or the `chartbook.toml` that `--catalog` named; null where no catalog was read |
| `catalog_before` | a path | The catalog that the settings named before |
| `changed` | true or false | Whether the command changed anything |
| `changed_assets` | a list of objects | What both indexes have, and is not the same in them |
| `changed_ids` | a list of IDs | The dataframes that changed, and the assets of dependencies whose pin did |
| `changes` | a list of objects | The fields that changed |
| `charts` | a list of objects | The charts |
| `checked` | text | What was found when the files were hashed again |
| `checks` | a list of objects | Each output in the lockfile, and how it compares |
| `children` | a list of objects | What it was made from |
| `ci` | any JSON | The confidence interval |
| `ci_folder` | a path | The checkout that is trusted because `CI` is set |
| `citation_count` | a whole number | How many `\cbcheck` citations were read; with none, `claims check-tex` checked nothing, and `warnings` says so |
| `citations` | a list of objects | Each citation in the LaTeX files |
| `cited` | text | The value as the text writes it, character for character: `4.26%`, `4.26\%`, `December 31, 2025` |
| `cited_count` | a whole number | How many citations that write a number the files hold |
| `claims` | a list of objects | The claims |
| `clearable` | an object | What `chartbook store gc` would move to the trash; null where there is nothing, or it cannot be told |
| `code` | text | The auditor's own code for the finding |
| `collection` | text | The collection a note is in |
| `column` | text | The name of a column, as the data has it |
| `columns` | a list of objects | The dataframe's columns, in order; null where no snapshot says them |
| `commit` | text | The git commit, in full |
| `compared_to` | an object | The snapshot before this one, which `rows_changed` is told beside; null where no dataframe changed |
| `complete` | true or false | Whether the snapshot's own folder has every file of it |
| `cone` | a list of objects | Everything the asset is made from: the commit it is pinned at, null for the pipeline's own, and its reviews |
| `content_hash` | text | The hash of the asset's data; null while it is not built |
| `converted_count` | a whole number | How many notes of an earlier version were rewritten |
| `copied` | true or false | Whether anything was copied |
| `current` | true or false | Whether the review is of what is there now |
| `current_method` | a list of objects | Reviews of how it is made that are current |
| `current_numbers` | a list of objects | Reviews of its data, from before 0.9.2, that are current |
| `current_text` | a list of objects | Reviews of its text that are current |
| `data` | any JSON | What else the auditor gave |
| `data_format` | text | The format of the file with the values |
| `dataframes` | a list of objects | The dataframes |
| `date_col_drift` | a list of objects | Dataframes whose `date_col` is not the lockfile's |
| `dead_links` | a list of objects | Links in the staged pages that lead nowhere |
| `declared_path` | text | Where the manifest says its file is |
| `deleted` | true or false | Whether the lockfile was deleted, as nothing is left to lock |
| `dependencies` | a list of objects | Each pipeline this one depends on, by its key in `[dependencies]` |
| `dependency` | text | The key in `[dependencies]` |
| `dependency_count` | a whole number | How many dependencies there are |
| `depends_on` | a list of IDs | What the manifest says it depends on, as written there |
| `depth` | a whole number | How many steps away it is |
| `depth_capped` | true or false | Whether there is more than was followed |
| `description` | text | The one-line description |
| `detail` | text | More about the status, for a person |
| `details` | any JSON | What else the auditor gave with the finding |
| `diff` | text | The changes as a unified diff; empty where there are none |
| `disabled` | true or false | Whether the catalog hides the pipeline now |
| `display_path` | a path | The file a display-only table is shown from |
| `documents_skipped` | a list of objects | Documents that are not in the snapshot |
| `drift_source` | text | What differs: the definition or the data |
| `dry_run` | true or false | Whether nothing was moved, as `--dry-run` was given |
| `dtype` | text | The type of the column, by its name in polars in lowercase, as `float64` |
| `earlier_count` | a whole number | How many earlier gcs are in the trash still |
| `elsewhere_count` | a whole number | How many of the snapshot's files are in another snapshot's folder |
| `emptied_bytes` | bytes | What was in the trash for over 30 days, and is removed for good; with `--dry-run`, would be |
| `events` | a list of objects | Each asset that is read, and what became of its pin |
| `everything` | true or false | Whether `CHARTBOOK_TRUST=all` is set, which trusts every folder |
| `exhibit_count` | a whole number | How many charts and tables the file has |
| `exit_code` | a whole number | The exit code of a verifier |
| `expected` | text | What to write in place of `cited`: the stored value in the same unit, decimals and form; null where none would be right |
| `expiration` | a day | The day the license ends |
| `expired` | true or false | Whether that day has passed |
| `fault` | text | What is wrong with a number that is cited, in a word: `value`, `date`, `sign`, `text`, `type`, `unit`, `missing_unit`, `form`, `query`, `ref`, `link`, `key`, `load`, or `unlisted` (a `.tex` file with citations that nothing checks, since it is not in `tex_files`); null for any other problem |
| `field` | text | The key in the manifest or the index |
| `fields` | any JSON | The fields the reviewer wrote |
| `file` | a path | The file it is in |
| `file_count` | a whole number | How many files there are |
| `files` | a list of objects | The files that the manifests declare |
| `findings` | a list of objects | What the auditor found |
| `folder` | a path | A project's folder; of an asset in a list, the folder whose `chartbook.toml` declares it, and null for one read from a snapshot |
| `folders` | a list of objects | The folders that are trusted, each with the folders in it |
| `forgotten` | a list of objects | The notes that are gone, or were to go |
| `freed_bytes` | bytes | What moving all of it to the trash frees |
| `gap_count` | a whole number | How many places the lineage could not be followed |
| `gaps` | a list of texts | What could not be followed from here, and why |
| `gc` | an object | The answer of `chartbook store gc`, where `--gc` ran it |
| `git` | true or false | Whether it is a git repository with one commit |
| `going` | a list of objects | The snapshots that go to the trash, or would |
| `help` | text | The help, as a person reads it |
| `hint` | text | What to do about it, a command to type on a line of its own; null where the message says it |
| `holds` | a list of objects | The pipelines with a snapshot in the store |
| `host` | text | The computer that wrote the note |
| `id` | an ID | The asset or pipeline: `PIPELINE:KIND/NAME`, or the pipeline's ID |
| `in_cone` | true or false | Whether what is audited was made from it; null where everything was audited |
| `in_use` | true or false | Whether commands here use this store: false where `CHARTBOOK_STORE` names another |
| `index_changes` | a list of objects | The fields of the index itself that changed |
| `index_skipped` | text | Why the snapshot has no index; null where it has one |
| `inline_errors` | a list of texts | The values in the text that are not the stored ones |
| `inline_passed` | true or false | Whether the values in the text are the stored ones |
| `inputs` | a list of objects | What was pinned for each project that ran |
| `inputs_check` | an object | Whether the pins are those the manifest asks for; null where only the outputs were checked |
| `keep_days` | any JSON | Every snapshot made in so many days stays |
| `kept` | a list of objects | The snapshots that stay |
| `kept_after_all` | a list of objects | Snapshots that were to go, and came into use before they were moved |
| `kept_by` | a list of texts | The snapshots, by their folders' names, whose file it is |
| `key_cols` | a list of texts | The columns that name a row |
| `kind` | text | `dataframe`, `chart`, `table`, `notebook`, `note`, `model`, `file`, `claim` or `pipeline` |
| `label` | text | What a person calls it |
| `last_used` | a day | The day the project was last run |
| `lead_id` | text | The ID of the note a match in a collection is shown under |
| `left_alone` | a list of objects | Pipelines of which nothing goes, as a file is missing, or a snapshot has no record yet |
| `left_in` | a list of objects | The stores that hold the pipeline too and were left as they are, being somebody else's or ones you only read |
| `left_over` | a list of objects | Files in a store that no snapshot names |
| `let_through` | a list of texts | Why the snapshot would have been refused, had it not been made with `--as-is`, in the words of the refusal; empty where nothing was let through, and of a snapshot made before 0.9.0, whose record does not say |
| `level` | text | `run`, `render`, or null for not trusted |
| `licenses` | a list of objects | Licenses that end soon or have ended |
| `line` | a whole number | The line it is on, counted from 1 |
| `linked` | true or false | Whether the working folder is read, by `chartbook link`, in place of a snapshot |
| `lock_date_col` | text | The `date_col` in the lockfile |
| `lock_errors` | a list of texts | What is wrong in the lockfile |
| `lockfile` | a path | The project's `chartbook.lock` |
| `macro` | text | The LaTeX command |
| `made` | true or false | Whether it is new: false where it was there already |
| `made_at` | a time | When the snapshot was made |
| `made_by` | text | `snapshot`, or `pin` for one made from a clone of the repository |
| `manifest_date_col` | text | The `date_col` in the manifest |
| `manifests` | a list of objects | The files that the upgrade is of |
| `match_count` | a whole number | How many matches there are, those not listed included |
| `matches` | true or false | Whether the number is right for the value stored now, as a link would be checked; for one written with the other sign, whether it would be with that sign |
| `message` | text | What a person is told |
| `method_review` | text | How the reviews of how it is made stand: `current`, `out of date` or `none`; null where it takes none |
| `missing` | text | The first of the files that are missing |
| `missing_count` | a whole number | How many files are missing |
| `models` | a list of objects | The models |
| `moved` | true or false | Whether anything was moved |
| `moved_bytes` | bytes | How much was moved |
| `moved_count` | a whole number | How many snapshots were moved |
| `n` | any JSON | The number of observations |
| `name` | text | The name a person gave it |
| `needed` | true or false | Whether there is something left to move |
| `new` | text | The content hash it is pinned to now |
| `new_versions` | a list of objects | New versions of assets that are kept for good (`keep = true`) |
| `newest` | a time | When the newest snapshot was made |
| `newest_snapshot` | an object | The snapshot that a pipeline which depends on this one gets by its next update |
| `not_built` | a list of objects | What is declared and has no file yet |
| `not_forgotten` | a list of objects | The notes that could not be removed |
| `not_listed` | a list of objects | Records that this version of ChartBook cannot read, and folders of snapshots with no record yet |
| `not_restored` | a list of objects | What could not be put back |
| `not_staged` | a list of IDs | What is not in the folder, as its data is in a source and not in a file |
| `note` | text | A remark on the value or the check |
| `note_count` | a whole number | How many notes of the collection match |
| `notebooks` | a list of objects | The notebooks |
| `notes` | a list of objects | The notes |
| `number` | a whole number | The number of the `\cbcheck`, counted from 1; null for another command |
| `numbers` | a list of objects | Each number cited in the pages or the paper that is not the stored one, as `chartbook run --check` gives it |
| `numbers_review` | text | How the reviews of its data, from before 0.9.2, stand: `current`, `out of date` or `none`; null where there are none |
| `object_count` | a whole number | How many objects the store holds, each a file or a folder by its hash |
| `old` | text | The content hash it was pinned to before |
| `old_catalog` | true or false | Whether it is a catalog of an earlier form, which `chartbook catalog migrate` reads |
| `old_folder` | a path | Where the folder of the earlier layout is kept |
| `old_notes` | a list of objects | Notes of an earlier version that still keep snapshots, and that only their project can rewrite |
| `older_ids` | a list of IDs | The outputs older than their data that the asset is, or rests on |
| `older_outputs` | a list of objects | The outputs that were not written since data they are made from changed in a build |
| `open_hole` | true or false | Whether nobody has reviewed it since it changed |
| `open_holes` | a list of IDs | What nobody has reviewed since it changed |
| `opened` | true or false | Whether a browser was opened at `url` |
| `origin` | text | Why the pipeline ran: `asked`, `upstream` or `git` |
| `orphans` | a list of objects | Outputs in the lockfile that the manifest no longer declares |
| `other_id` | text | The ID by which it names the pipeline asked about, where that is another than the one it has: the same repository and folder before or after a rename, or a fork of it |
| `outputs` | a list of objects | Each output, and what became of its lock |
| `outputs_check` | an object | Whether the outputs are those the lockfile has; null where they were not checked |
| `own_reviews` | an object | The reviews of the asset itself |
| `owner` | text | Whose the store is, by their email in git |
| `p_value` | any JSON | The p-value |
| `page` | text | The page the link is on |
| `passed` | true or false | Whether nothing was found wrong |
| `passed_over` | a list of texts | The read-only stores that the catalog lists before the one the snapshot is in, by their names; empty where `--store` or the catalog's `pipelines` says where it goes |
| `path` | a path | The file or the folder |
| `paths` | a list of paths | The files |
| `pending` | a list of objects | What `chartbook lock outputs` would change, where `--check` or a missing file kept it from writing |
| `person` | text | Whose the note is, by their email in git |
| `pin_count` | a whole number | How many assets are pinned |
| `pins` | an object | What was pinned, as `chartbook lock inputs` says it |
| `pipeline` | text | The pipeline's ID; in a list of one kind and of `audit --impact`, that of the project the command was typed in, and null outside one |
| `pipeline_count` | a whole number | How many pipelines there are; of `audit --impact`, how many others of the catalog were looked at |
| `pipeline_ids` | a list of texts | The pipelines with a snapshot in the store |
| `pipelines` | a list of objects | The pipelines |
| `position` | a whole number | Where on the line `cited` starts, counted from 1 in characters; null where the line does not have it as written |
| `problems` | a list of objects | What is wrong |
| `project` | text | The project, by its pipeline's ID |
| `query` | text | What was searched for |
| `ran` | a list of objects | Each pipeline whose script ran, in order |
| `ran_at` | a time | When the gc ran whose files were put back; null where there was none |
| `range` | any JSON | The range the value lies in |
| `reachable` | true or false | Whether the store can be read now |
| `read_by` | a list of objects | Who reads which version, from the earliest made to the latest |
| `read_files` | a list of paths | The files that were read, in the order their numbers are listed |
| `read_only` | true or false | Whether the catalog only reads from the store |
| `reader` | an ID | The pipeline that reads it |
| `ref` | text | What the citation names, as `PIPELINE:claim/NAME#KEY` |
| `refused` | a list of objects | Snapshots that were not copied |
| `rehashed_count` | a whole number | How many files were hashed again; null without `--check` |
| `relative_to` | a path | The folder that paths in the file are written from |
| `removed_assets` | a list of objects | What the first index has and the second has not |
| `removed_count` | a whole number | How many entries were taken out |
| `replaced_snapshot` | an object | The newest snapshot until now, where it is of a later commit, of the main branch, or of a commit that this clone does not have, and a pipeline that depends on this one no longer gets it; null where this one comes after it |
| `repositories` | a list of objects | The repositories of which every clone is trusted |
| `repository` | text | The git repository's address |
| `required` | true or false | Whether the manifest asks for the outputs to be locked |
| `requires_chartbook` | text | What `requires_chartbook` was written as or raised to; null where it is as it was |
| `rerouted` | true or false | Whether the catalog sends the pipeline's next snapshots there now, and did not before |
| `resting_ids` | a list of IDs | The other outputs that are made from it |
| `restored` | a list of objects | What was put back |
| `results` | a list of objects | The matches, the best first |
| `review` | text | The review's ID |
| `review_count` | a whole number | How many current reviews say it |
| `review_rules_not_met_count` | a whole number | How many review rules of the policy are not met, as `chartbook audit` says; null where the pipeline records no review and its policy asks for none, and where `reviews_problem` says why it is not known |
| `reviewed_and_gone_count` | a whole number | How many assets that are not there have reviews, which fails `chartbook audit`; null where the pipeline records no review and its policy asks for none, and where `reviews_problem` says why it is not known |
| `reviews_not_staged` | a list of IDs | What has reviews that are not in the folder |
| `reviews_out_of_date` | a list of objects | Assets no audited claim or table rests on that have a review out of date and none current |
| `reviews_out_of_date_count` | a whole number | How many reviews are out of date, as `chartbook audit` counts them; null where the pipeline records no review and its policy asks for none, and where `reviews_problem` says why it is not known |
| `reviews_problem` | text | Why the reviews could not be read or checked, after a build that succeeded; null where they were |
| `root` | an object | The project, at the top of the lineage |
| `routed` | a list of texts | The pipelines whose next snapshots the catalog sends to the store |
| `row_count` | a whole number | How many rows the dataframe has; null where no snapshot says it |
| `rows_changed` | a list of objects | Each dataframe whose rows are not those of the snapshot before, and how they differ |
| `rows_not_hashed` | a list of objects | Dataframes of which only the file was hashed, and why |
| `rule` | text | The rule in `[audit]` that is broken |
| `run_count` | a whole number | How many gcs are in the trash |
| `said` | a list of texts | What changed, as a person is told it |
| `same` | true or false | Whether the two are the same |
| `scope` | text | What was reviewed: `method`, `text`, or `pipeline` for a whole dependency; `definition` or `value` of a review from before 0.9.2 |
| `scores` | any JSON | A model's scores when it was reviewed, by name; null where the review does not list them |
| `scores_hash` | text | The hash of a model's scores when it was reviewed; null for a review that has no record of them |
| `script` | text | The name of the script, as `build` |
| `se` | any JSON | The standard error |
| `section` | text | The table in the manifest, as `dataframes.returns`; `tex` for a LaTeX file |
| `seen` | true or false | Whether it stands elsewhere in the lineage with its children |
| `set_by` | text | What names the store: `environment`, `user`, `system`, `default` or `catalog` |
| `severity` | text | How serious it is: `error` or `warning` |
| `shared_by` | a list of IDs | Which of them are made from it; of a pipeline read at two versions, which are made from both |
| `shared_sources` | a list of objects | Sources that more than one of the things it is made from share |
| `since` | a time | When it was trusted |
| `site` | a path | The site's folder |
| `size_bytes` | bytes | The size |
| `skill` | an object | The skill for Claude Code |
| `skipped` | a list of objects | Pipelines whose script did not run, and why |
| `skipped_sources` | a list of texts | What was not checked, as its data is in a source and not in a file |
| `snapshot` | an object | The snapshot that is read, or that it is known from; null where the working folder is, or there is none |
| `snapshot_count` | a whole number | How many snapshots there are |
| `snapshots` | a list of objects | The snapshots |
| `snippet` | text | The words around the match; or `column NAME`, `value KEY`, where it is the name of a dataset's column or the key of a claim's value |
| `source` | text | The file the review is written in |
| `source_unit` | text | The unit in the file with the values |
| `source_value` | any JSON | The value in the file with the values, in `source_unit` |
| `spec_hash` | text | The hash of the asset's definition |
| `stale_method` | a list of objects | Reviews of a method that has changed since |
| `stale_numbers` | a list of objects | Reviews of data, from before 0.9.2, that has changed since |
| `stale_pipeline` | a list of objects | Reviews of the pipeline at a commit that is no longer the one that is read |
| `stale_text` | a list of objects | Reviews of a text that has changed since |
| `stands_in` | true or false | Whether it stands for a snapshot that is not in a store |
| `state` | text | How the review that is asked for stands: `none`, `out of date`, or `not approved` |
| `status` | text | How it stands, in one word |
| `stderr` | text | What a verifier printed on standard error |
| `stdout` | text | What a verifier printed on standard output |
| `store` | text | The store's name in the catalog; `default` where there is no catalog |
| `store_names` | a list of texts | The stores, by their names in the catalog |
| `stored_unit` | text | The unit of the stored value |
| `stored_value` | any JSON | The value that is stored |
| `stores` | a list of objects | The stores |
| `summary` | text | The auditor's summary |
| `table` | any JSON | The table's rows |
| `tables` | a list of objects | The tables |
| `tags` | a list of texts | The tags |
| `taken_back_by` | text | The words of the verdict that take its approval back; `?` for a question mark |
| `takes_new_snapshots` | true or false | Whether the snapshot of a project that no store names under `routed` may go into it. Where it is true of several stores, `chartbook snapshot` asks at a terminal which one, and elsewhere takes the first of them. False of a store that is read-only, that is away, or that you cannot write to; and of every store where the first that is not read-only is such a one, since nothing goes to another by itself |
| `target` | text | What it points at |
| `target_hash` | text | The hash of what was reviewed, as the review's file has it |
| `template_commit` | text | The commit of the project template; null where it is not known |
| `tex_check_count` | a whole number | How many times LaTeX files cite it |
| `tex_errors` | a list of texts | The citations that are wrong |
| `tex_files` | a list of paths | The LaTeX files that were read, those the paper reads in among them |
| `text` | text | The documentation, in Markdown |
| `text_review` | text | How the reviews of its text stand: `current`, `out of date` or `none`; null where it takes none |
| `tier` | any JSON | What the table is made of: 1 for a file to show, 2 for values, 3 for both |
| `to_build` | a list of objects | Pipelines that have to be built and snapshotted before they can be pinned |
| `to_snapshot` | true or false | Whether it was built and has no snapshot of it yet: `chartbook snapshot` in its folder makes one |
| `to_type` | text | The command that records the review, with a place for the reviewer's name; null where a reviewer did not approve it, which is changed first, and where a rule asks for a person, which `why` then says |
| `todo` | a list of objects | The reviews left to give, in the order to give them |
| `tool` | text | The verifier's name |
| `trash` | an object | What `chartbook store gc` moved, and can put back |
| `trusted` | true or false | Whether the new folder is trusted to run |
| `typed` | text | The number as the text has it, character for character, with its sign and unit: `95.2 basis points` |
| `unbuilt` | a list of objects | Reviews of something that is not built now, or of a dependency that `chartbook.lock` does not pin yet |
| `unchecked` | true or false | Whether there is no stored value to compare with |
| `undecided_notebooks` | a list of objects | Notebooks of which a person has to say whether they are shown |
| `unit` | text | The unit of the value |
| `unlinked` | a list of objects | Each number that is typed and is in no link, in the order of the files |
| `unlocked` | a list of objects | Outputs that are not in the lockfile |
| `unprovenanced` | true or false | Whether nothing says what it was made from |
| `unprovenanced_ids` | a list of IDs | What it is made from, and nothing says from what that was made |
| `unreadable_count` | a whole number | How many records cannot be read |
| `unresolved` | a list of texts | What it is made from, and could not be found |
| `up_to_date` | true or false | Whether it is as it should be; null where it cannot be told |
| `url` | a URL | The address: a `file://` URL of a site, and a store's as the catalog writes it, which is a path where the store is a folder |
| `used_by` | a list of objects | Other people's projects that read the pipeline from where it was |
| `value` | any JSON | The value, in `unit` |
| `value_count` | a whole number | How many values the file has |
| `values` | any JSON | The values, by their keys |
| `verdict` | text | A review's verdict, as its reviewer wrote it |
| `verdicts_not_counted` | a list of objects | Verdicts of current reviews that begin with a word of approval and are not counted as one, each once |
| `verified_by` | any JSON | The verifiers the manifest names |
| `verifiers` | a list of objects | What each verifier said |
| `version` | text | The version of ChartBook |
| `version_before` | text | The version that it was of before; null where it is new, or names none |
| `version_name` | text | What the new version is called, as a reference has it after `@` |
| `versions_apart` | a list of objects | Each pipeline that is read at two versions or more, whose data differ. It is no gap, and fails nothing |
| `via` | text | What leads to it |
| `violations` | a list of objects | The rules in `[audit]` that are broken |
| `warnings` | a list of texts | What is worth a look and is not wrong |
| `what_changed` | a list of texts | For a person: how a dataframe differs from the one pinned before, its rows, its columns, a column's unit, its name where a chart prints it; and which files of a folder do |
| `why` | text | Why the review is not current: what changed since, and what was what where the review or the store says |
| `without_snapshot` | a list of objects | Pipelines of the old catalog with no snapshot in a store |
| `worktrees` | a list of paths | The same folder in each git worktree of its repository that is trusted because it is; after `trust --forget`, those that are no longer |
| `written` | true or false | Whether the file was written |
| `yours` | true or false | Whether the store is yours |

<!-- The end of what is made -->
