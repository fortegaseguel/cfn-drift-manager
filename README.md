# CFN Drift Manager

Personal, provider-native CLI for auditing CloudFormation drift, investigating SQS queue deletions, and selectively repairing missing dead-letter queues without redeploying the stack.

**Status:** see `version` in `pyproject.toml`. Audit supports all resource types exposed by CloudFormation. Two separate features can write to AWS:

- **`repair`** (CLI and **Keep template** in the UI): limited to SQS DLQ recreation and tag-only discrepancies. It never updates a stack.
- **Deploy** (local web interface only): creates and, after you type `DEPLOY`, executes CloudFormation change sets. These can modify or **replace any resource** in the approved stacks.

Not a general-purpose auto-repair engine.

## Install

Requirements: Python 3.10+, AWS CLI v2 on PATH, configured AWS credentials and PyYAML. No credentials are stored by this application. Use a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install .
cfn-drift --help
```

## Examples

```bash
cfn-drift audit --profile my-profile --region us-east-1 --stack my-stack
cfn-drift audit --profile my-profile --region us-east-1 --stack all
cfn-drift verify --profile my-profile --region us-east-1 --stack my-stack --resource MyDLQ
cfn-drift investigate --profile my-profile --region us-east-1 --stack my-stack --resource MyDLQ
cfn-drift investigate --profile my-profile --region us-east-1 --stack my-stack --resource MyDLQ --log-group my-cloudtrail-logs --since 2026-01-01
cfn-drift plan --profile my-profile --region us-east-1 --stack my-stack --resource MyDLQ
cfn-drift repair --profile my-profile --region us-east-1 --stack my-stack --resource MyDLQ
cfn-drift repair --profile my-profile --region us-east-1 --stack my-stack --resource MyDLQ --apply
```

For audit, use `--stack all` to audit all non-deleted stacks in the selected region. The original `--all` flag remains accepted as an alias. To audit a single stack literally named `all`, pass its full stack ARN. Other commands require a specific stack.

All commands require an explicit AWS region. The profile is optional; if omitted the AWS CLI credential chain applies. A repair previews the exact plan by default. The final command permits writes only after typing the account/region/queue name in an interactive terminal. The plan is recalculated immediately before applying it; any discrepancy aborts.

## Local web interface

```bash
cfn-drift ui --profile my-profile --region us-east-1
```

Open the printed localhost URL in your browser. The console has a persistent AWS context bar, collapsible side navigation, compact summary cards, and searchable, status-filtered stack inventory. Choose English or Español in the top bar. Findings have status tabs with counts, stack filtering, resource/property search and pagination. Download PDF exports the complete completed audit in the selected language, independent of filters, with no live property values. AWS identifiers, statuses and raw API evidence remain unchanged. The top bar lists profiles from
`aws configure list-profiles`; choose a profile without restarting the UI.
Changing profiles clears the current inventory and pending plans, keeps previously
saved reports on disk, and retains the selected region. The initial profile is
optional. Stale tabs cannot execute actions after a profile switch.
Click **Cancel audit** to stop a running audit locally. In-flight AWS CLI
subprocesses are terminated; CloudFormation drift detections already accepted by
AWS may continue. No partial audit report is saved. The last completed inventory
is preserved until a new audit or profile switch. Profile changes are blocked
until cancellation completes. Repairs are deliberately not interrupted mid-write.

The UI binds only to 127.0.0.1
on a randomly selected port; run locally, do not expose or proxy it. The audit
selector reads the current profile's stack list when opened or refreshed;
drift detection and repairs require explicit actions. Ctrl+C stops the local server.

- **Audit:** search and select an existing stack from the current AWS profile
  and region, or choose **All stacks**. The list refreshes on profile changes.
  Deleted stacks are excluded. Manual stack name/ARN entry is available if
  listing is unavailable. See live progress and save a timestamped HTML report locally.
- **Plan & Repair:** click a status count, then a resource (one matching resource
  opens directly). The live review requests fresh drift and the original deployed
  template. It shows the resolved expected value, AWS actual value and original
  template property. Raw values are displayed only in the live UI, not saved in
  the static audit. They may contain sensitive data.
- **Keep template:** previews an existing SQS repair plan. Type the displayed
  confirmation to apply; the adapter rechecks state before writing. Unsupported
  resource types or changes require manual remediation.
- **Keep AWS reality:** generates a new YAML template proposal in the report
  directory after typed confirmation. Tag lists are compared by key, not ordering. Literal tag updates and new explicit resource tags can be adopted while preserving unrelated source expressions. Inherited, ambiguous, removed, or intrinsic-backed tags remain manual. Only explicitly declared literal properties
  matching the expected value exactly are supported. Intrinsics, inherited
  properties, transforms, deleted resources, and ambiguous changes are refused.
  Review the candidate in Git and deploy through your regular workflow. It does
  not overwrite the source template or update CloudFormation automatically.
- **Manual review:** when an automatic action is blocked, inspect per-tag recommendations (including inherited stack tags and parameter references) and save a private review-only JSON bundle. It is not a deployable template and makes no AWS changes.
- **Verify:** reuse the active account and selected stacks, load/search the resource inventory, select one or many resources and run fresh drift detection. Expand results to compare AWS actual, resolved expectations, deployed template and matching local source when available.
- **Investigate:** select one or more SQS resources from the same inventory. Inspect CloudTrail deletion events as expandable rows, including timestamp, identity, IP and evidence coverage; optional historical
  Logs Insights queries require a cost acknowledgement.

`--report-dir` sets the local export directory. Alternatively, add `--serve`
to an audit with an HTML `--report` to open its results in the local UI.
Static reports have clickable counts and expandable resource details, but
cannot perform AWS calls. Repair plans expire after five minutes and are
single-use. The report is an audit snapshot; re-audit after any applied repair.

### Local source reconciliation (three-way comparison)

Link a source repository with **Local template sources** in the console.
Click **Browse…** to open the native folder selector on the host running the
console, then **Link directory** to confirm. On Linux this uses Zenity or
KDialog, with Python Tk as a fallback; macOS uses the system folder chooser
and other desktops may use Python Tk. If running over SSH or without a
graphical desktop, enter the absolute directory path manually. Or start with:

```bash
cfn-drift ui --profile Production --region us-east-1 \
  --templates-dir ~/infrastructure
```

The top-bar AWS profile is the only account selector. The console verifies the
account with STS before enabling audit actions, and displays the inferred
environment. Linking a directory requires a connected profile; selecting stacks determines
which templates are displayed. For accounts whose profile names are not environment names, configure
the actual STS account IDs at startup (example IDs):

```bash
cfn-drift ui --profile work --region us-east-1 \
  --templates-dir ~/infrastructure \
  --template-account 111111111111=development \
  --template-account 222222222222=production
```

The environment is identified by STS account mapping first, then by the initial
profile's optional `--template-env` setting, then by recognizable profile names.
Production matches `prod` / `production`; development and staging can match
`dev` / `development` and `stg` / `stage` / `staging`, preferring the exact
environment. Exact environment directories take precedence over environment
words in project or file names (for example, a file named `worker-prod.yml`
under `staging/` is still a staging template). Untagged paths are fallback candidates. An unknown environment
requires an explicit startup account mapping (or initial `--template-env`).
The **shared** environment searches only untagged paths.
For example, a stack named `message-bus` can match
`project/message-bus/production.yaml`, `production/message-bus.yml` or
`message-bus-prod.json`. The resolver reads YAML/JSON only and validates
that files have a CloudFormation Resources mapping; it skips symlinks,
hidden folders and common dependency/output folders. Ambiguous or unmatched
paths can be bound manually, relative to the linked directory. No account
is inferred from arbitrary file contents. Configure an explicit account mapping
if profile names are misleading. The global directory is saved in local application settings; ambiguous stack-to-file bindings are session-local;
pass startup flags for repeatable configuration.

### Interactive reconciliation

The **Home** page shows account stack and local template counts, stack tags on
expansion, and the latest audit KPIs. In **Audit**, search the account's stack
list by keyword (case, hyphens and underscores are ignored), then check one or
more stacks, or **All stacks**. Selections survive folder linking, language
changes and audit completion in the same browser tab. The scope also drives
automatic local template matching; no second stack selector is needed.

If a template is missing, choose a relative YAML (.yaml or .yml) path inside the linked
root and create it from CloudFormation's original deployed template. Existing
files are not overwritten. Ambiguous matches require explicit selection.
For all stacks, unmatched local templates are also listed.

Run the audit and expand a resource to review each changed property in three
columns: local template, original deployed template and AWS-reported actual
value, with resolved stack expectations where applicable. The review uses
the captured audit data rather than starting another drift detection.
Choose and approve a source value, or edit the final value as JSON and approve it directly in the property review.
For inherited tags or intrinsic values, use the manual editor rather than
flattening expressions without review. Actual values are only those
CloudFormation reports. Raw values remain in session memory, not audit reports.

At the bottom, approve individual pending properties or select the checkbox for an entire stack. You can revoke individual approvals before saving or deployment. Unapproved stacks remain in the audit and are not included in save or deployment.

**Save template** writes only the approved candidate locally without
deploying. Choose a destination folder (including outside the linked directory) and a YAML filename for each approved stack. Use the native folder picker or type the path. By default it creates a new file; explicitly opting to replace the
audited local file creates a backup and rejects changed source files.
The candidate starts from the original deployed template and applies only
approved property decisions; unselected local edits are not included.
New and updated templates are always saved as YAML. Existing JSON templates can be read and compared, but must be saved as new YAML files rather than overwritten. YAML comments and formatting are not preserved.

**Deploy** prepares drift-aware CloudFormation UPDATE change sets using
`--deployment-mode REVERT_DRIFT` and previous parameter values. A current AWS
CLI supporting this mode is required; there is no silent fallback to a regular
change set. The active AWS profile and region are used explicitly, and STS verifies the account and target stack identity before preparation and execution. All detected drift properties in the targeted stacks must have
explicitly approved decisions; deleted resources require dedicated recovery. Nested-stack updates
and templates larger than the inline limit require the normal deployer.
Review all returned AWS changes, replacements and ignored properties before
typing `DEPLOY`. The tool requests execution, not completion; multiple stack
updates are not atomic. Change sets can contain dependent changes beyond the
selected properties. Use an appropriately scoped deployment role.

The CLI repair and investigation commands remain available. New audits,
profile switches and source changes invalidate staged reconciliation; review
again before applying changes.

## Terminal views

The audit command automatically renders a color-coded table when stdout is a terminal.
Piped or redirected output stays JSON for compatibility. All terminal views operate on
the same read-only audit report; they do not execute repairs.

```bash
cfn-drift audit --profile my-profile --region us-east-1 --stack my-stack
cfn-drift audit --profile my-profile --region us-east-1 --stack all --drift-only
cfn-drift audit --profile my-profile --region us-east-1 --stack all --pager
cfn-drift audit --profile my-profile --region us-east-1 --stack all --interactive
cfn-drift audit --profile my-profile --region us-east-1 --stack all --format json
```

In the full-screen explorer: arrow keys or j/k move through resources; Page Up/Down
scroll; Enter opens full details; Escape/Enter returns to the list; D toggles
drift-only (includes unchecked/error states); S cycles stacks; / searches stack,
logical ID, type, status or difference path; C clears search; Q exits.
The explorer requires a compatible interactive terminal (Python curses).
The pager uses less when it is available, otherwise the report prints normally.
Set NO_COLOR to disable ANSI colors in the table. Audit exit codes remain unchanged.

## Live audit progress

A progress bar on stderr shows processed stacks, percentage of discovered stacks,
total elapsed time, current phase, phase elapsed time and current stack. It updates
even when waiting on CloudFormation, including with `--report-only`. Nested stacks
discovered during scanning can increase the denominator; a processed stack can
contain errors or drift, so 100% is not a compliance result. The final summary shows
the number of stack errors. Use `--no-progress` to disable it, or `--progress` to
force periodic plain-text progress logs even when stderr is redirected.
JSON on stdout remains unchanged. Auditing is sequential; there are no extra AWS
API calls for progress. Ctrl+C cancels the local audit (exit 130); detection already
started in AWS may continue, and a report is not saved until the audit completes.

## Audit reports

Generate a standalone, human-readable HTML document with no external dependencies,
or a Markdown document suitable for internal documentation:

```bash
# One stack, with a named output file
cfn-drift audit --profile my-profile --region us-east-1 --stack my-stack --report reports/my-stack.html --report-only
# All non-deleted stacks in this profile and region
cfn-drift audit --profile my-profile --region us-east-1 --stack all --report reports/account-audit.html --report-only
# Automatic timestamped HTML filename, plus the terminal view
cfn-drift audit --profile my-profile --region us-east-1 --stack all --report
# Markdown export
cfn-drift audit --profile my-profile --region us-east-1 --stack all --report reports/audit.md --report-only
```

HTML reports open in any browser and include a print stylesheet (Print / Save as PDF).
Each document has an executive summary, stack-by-stack status and counts, full logical and physical
resource inventory (physical IDs when available), reported property paths and difference kinds, and audit errors.
Even when the terminal view is filtered, the saved report is complete. Resources
omitted from drift detection are shown as NOT_CHECKED, not IN_SYNC. Stack errors are
reported alongside partial inventory when available. All non-deleted stacks are
attempted, including nested stacks; unstable or inaccessible stacks may report errors.

Reports are generated locally, use owner-only file permissions on Unix, and never
overwrite an existing file. The destination is printed to stderr, so explicit JSON
and pipelines remain compatible. Add `--report-only` to skip the terminal/JSON view.
Reports can contain internal identifiers and error messages; keep them private.
The default reports/ directory is ignored by Git. No actual/expected property values
are exported. PDF is available through browser printing, not direct CLI export.

## Audit

- Fresh stack drift detection with bounded polling and recursive audit of nested stacks.
- Inventory from list-stack-resources plus fresh drift results; missing results are NOT_CHECKED.
- Terminal views, JSON output for scripting, and local HTML/Markdown reports.
- Audit reports omit actual/expected property values by default to avoid exposing secrets.
- Exit status: 0 for synchronized audit/verification or successful preview; 2 for incomplete/non-synchronized audit or verification; 1 for a command failure.

CloudFormation checks explicitly declared properties only. An IN_SYNC status does not prove that every default, policy, or runtime behavior is correct.

## Investigation

CloudTrail Event History covers the last 90 days. An explicit CloudTrail CloudWatch log group plus UTC start date enables historical Logs Insights queries, subject to retention and delivery. **These queries incur scan charges.** No historical S3 scan yet. A recorded IAM principal identifies credentials, not necessarily a physical person. Logs may contain sensitive identity and network metadata; do not commit outputs.

## Repair safety model

This section covers the `repair` command only. **Deploy** in the web interface does update stacks; see [Interactive reconciliation](#interactive-reconciliation).

- Only SQS resources are writable through `repair`.
- Recreates a deleted DLQ only if an existing same-stack source queue references its original ARN. No source queue, SNS subscription, or ECS service is modified.
- Retrieves the deployed template and stack parameters/tags. Supported template intrinsics: Ref to known values, Fn::Sub. Unresolved or unsupported expressions fail closed.
- Uses original queue name, declared attributes and tags. Rechecks queue existence, current account, stable stack state, and resource drift before creation.
- Tag-only reconciliation adds or restores declared tags; it refuses to remove external tags or reconcile other property changes.
- Checks source/DLQ association and reruns resource drift detection; no automatic rollback or deletion is attempted if verification fails.
- Non-interactive execution cannot apply a repair. There is **no force override** and no automatic deletion, replacement, stack update, or message purge.
- Recreating a queue never restores previously deleted messages. Separate queue policies, permissions, monitoring, service integrations, and actual message handling still need independent verification. A manually recreated resource may lack AWS-managed tags, even if drift is IN_SYNC.

## Permissions

Use a read-only audit role for listing/describing stacks/resources, retrieving templates, drift detection, SQS read APIs, STS identity and CloudTrail lookup. Historical investigation additionally needs Logs Insights start/get query permissions. For repair, assume a separately scoped role with sqs:CreateQueue and sqs:TagQueue restricted to intended queues; never grant broad delete or purge permissions just to use this tool. **Deploy** additionally needs permission to create, describe and execute change sets on the target stacks, plus whatever the stack's own resources require; keep it in a separate role and omit it if you only audit. AWS service-side calls during drift detection may require additional read permissions for each resource type.

## Development

```bash
python -m unittest discover -s tests -v
```

Mocked tests exercise plan-only behavior, safe DLQ selection, state changes, access errors, and post-repair verification. No AWS credentials are needed. Test the first live repair in a disposable non-production stack before relying on it in production.

## Roadmap

- Policy/attribute repairs via dedicated allowlisted adapters, SNS and CloudWatch next.
- S3 historical CloudTrail investigations with bounded date ranges.
- Multi-profile/region inventory, scheduled read-only audits.
- Reusable integration interface for deployment systems.

References:
- [CloudFormation drift detection](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-cfn-stack-drift.html)
- [Drift-aware change sets](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/drift-aware-change-sets.html)
- [SQS CloudTrail logging](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/logging-using-cloudtrail.html)

Verification and investigation jobs run sequentially with progress and local cancellation. Completed diagnostic results remain available after cancellation; in-flight AWS work or historical queries may continue on AWS. Diagnostic jobs are read-only and do not overwrite the audit report.

### Global settings and help

Open **Settings** to link the shared project directory, persisted locally in `$XDG_CONFIG_HOME/cfn-drift-manager/settings.yaml` (default `~/.config`). An explicit `--templates-dir` overrides the saved directory at startup. Auditing, reconciliation, verification and investigation use the same source. Linking or unlinking no longer reloads the browser or clears selected resources or AWS audit evidence. Changing the source preserves staged property values but revokes approvals and invalidates prepared change sets. The already exported report remains the original snapshot; run another audit to export updated local comparisons. Directory changes are disabled while a job runs. Each tool has an expandable bilingual usage guide.
