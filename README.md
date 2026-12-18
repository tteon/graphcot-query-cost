# Where Does a Graph Agent Spend Its Calls?

This package provides synthetic property graphs, a Python reference implementation, Neo4j queries and aggregate analyses. Three experiments measure where computation occurs in a graph agent.

## Measurements on new synthetic graphs

The 192-graph evaluation took place on December 18, 2026. The 96 temporal graphs are the primary comparison. The other 96 name a recipient. This is a controlled workload with six ID variants per structural cell, a fixed query template per graph and three timing repeats. It does not sample a production graph distribution. The older archive and development experiment below use distinct interfaces, graphs and estimands.

| Check | Result |
|---|---|
| DB only, temporal graphs | 90/96 faster with fusion. Median of paired time savings 87.3837% over batch. Stratified 95% interval 86.4486–87.7080%. Median relative repeat range 42.6524%. |
| DB only, named graphs | 96/96 faster with fusion. Paired median saving 92.7590%. |
| Temporal exception | At 128 candidates, six ineligible payments per recipient and rank two, batch stopped after three queries. It used 1,118 logical hits against 2,983 for fusion. The pooled cell medians were 1.311 and 1.465 ms. All six reversals occurred here. |
| Model and DB, temporal graphs | 1,152 completed sessions, 48 setup requests, 2,304 measured requests. All requests reconciled to engine counts. No timeouts or transport failures. Each policy returned full evidence on 288/288 sessions and correct final answers on 180/288. |
| Choice and cost hint | A and D selected fusion on all 288 attempts each. The hint added 17,568 input tokens without reducing invocation count. |
| Final responses | All 432 errors returned absence with a null event despite a qualifying source. Identical final inputs and identical final answers across policies in each of 288 blocks. The choices across repeats are correlated. |

| Policy | DB calls | Session p50 / p95 (ms) | Input / output tokens |
|---|---:|---:|---:|
| A, free | 288 | 210.12 / 216.97 | 110,979 / 7,596 |
| B, forced batch | 3,960 | 212.80 / 234.28 | 110,979 / 7,596 |
| C, forced fusion | 288 | 210.14 / 216.98 | 110,979 / 7,596 |
| D, free with cost hint | 288 | 213.41 / 220.03 | 128,547 / 7,596 |

For DB time, take the median of three repeats for each graph and plan, then the median relative reduction across graphs. For session time, first compute the relative reduction within a paired repeat, then take the median per graph and across graphs. Positive values favor fusion. The session median reduction was 0.0366% for 180 jointly correct B/C pairs (67 graphs). As a post hoc check using all 288 completed B/C pairs (96 graphs), it was 0.0486%. Percentiles in the table pool all completions, including incorrect verdicts. Ratios of these marginal percentiles answer a different question. The independent database trial ran on an Apple M4 with 16 GiB RAM and macOS 15.7.2. The service client and embedded DB ran on the B200 host with an AMD EPYC 9365. They used separate JVMs on separate machines. The session timer includes the two HTTP calls and DB work, and excludes counter reads between sessions.

### Recompute from aggregates

Run these commands from the root after installing the client dependencies below. The first two check the frozen experiment scripts and rebuild the DB results, including the bootstrap, from one summary per synthetic graph. The report also reconciles the serving aggregates. The third draws Figure 5.

```bash
(cd experiment && shasum -a 256 -c ../receipts/experiment.sha256)
python -B experiment/report.py
python -B charts/physical.py
```

* `results/db-graphs.json` contains three-run medians, relative ranges and plan counters for each synthetic base. `results/db-summary.json` contains the full grouping. Each DB plan was checked 192 times during warmup, 576 times during timing and 192 times during profiling.
* `results/serving.json` contains planned and attempted counts, arm and repeat results and paired comparisons. Cache use is measured in reported cached prompt tokens. The fresh per-session salt and distinct prompts gave zero reported cached tokens in all 2,304 measured requests. The deployment was serial and used a single boot. GPU-seconds describe reserved wall time times three during measurement, not kernel time.
* `results/strata.json` contains deidentified cell counts, per-cell mean HTTP durations, and sorted per-graph savings. `results/verdicts.json` reports a post hoc diagnostic. It compares response hashes on the original host with a finite set of encodings for the allowed response fields. Unrecognized errors stay unclassified. The additional session interval uses within-cell graph resampling with replacement, 10,000 draws and seed 8102. It is exploratory.
* To derive these files from a fresh complete live run, use `python -B experiment/score_agent.py ../agent-eval`, `python -B experiment/strata.py ../agent-eval` and `python -B experiment/verdicts.py ../agent-eval` on the execution host. The latter two are post hoc analyses. Run `python -B experiment/score_db.py ../db-eval` for a new timed DB trial. In the experiment directory, the function `score_db.blocks(Path("../../db-eval"))` returns the median-per-graph records if the output folder is one level above the repository root.

## Evidence map

| Paper component | Inputs | Derivation and interpretation |
|---|---|---|
| Section 3, Figures 1–3 | `archive/plan.json`, `archive/measured.json` | The December 17 synthetic graph experiment had 10 launches. Keep only N1, A1, A2, N2 and the agent path. Six graphs × three timestamp placements × three repetitions × four launches give 216 sessions. `archive/recount.py` computes per-launch medians and early-minus-late changes. |
| Table 1 | `archive/phases.json` | `archive/components.py` checks pooled means against the two per-launch means. A database interval includes page reads plus the joint span of the two parallel tool reads. Timings of different layers can overlap. |
| Section 4, Figure 4 | `study/fixtures.py`, `study/qualify.py`, `study/paths.py` | Embedded Neo4j, enumerated witnesses, missing evidence, limits and ties. The extra wide fixture uses a page size of 128. Figure 4 counts candidate records after removing lookahead. |
| Section 5, Table 2 | `study/decision.py`, `receipts/development.json` | December 18 paired development test, 24 different bases, 72 states, 216 joint draws, 864 correlated path scores. One deployment. All 926 measured completions reconciled. Input and output token totals in the JSON include the 16 setup calls. |
| Section 5.3 | `receipts/plan-histogram.json`, `study/account.py` | Post hoc query accounting. The histogram groups by predicate, number of candidates until the first witness or end, presence and initial strategy. A fused query can visit many rows internally. Subsequent revisions, sampling, GPU time and database time are separate quantities. |
| Section 6, Figure 5 and Table 3 | `experiment/`, `results/` | The physical plan evaluation above. Sections 5 and 6 use separate policy definitions. |

Generator seeds and evidence checks are included. All records are synthetic. There is no external financial dataset, SF10 import, private database dump, raw model output, user service switcher or checkpoint in this distribution. The archive preserves aggregate statistics. Per-session traces stay on the original host. The live development aggregate was cross-checked against every on-host draw before export. A reader can reconstruct the reported counts from the aggregates and regenerate data from code. Independent reconstruction of the on-host totals requires a new run in a separately provisioned setting. No private event-level records are included.

## Offline reproduction

Use a clean extracted copy. The offline path never starts a model or connects to a production database. Use CPython 3.11 with the pinned client packages. The build used 3.11.15 locally and 3.11.14 on the GPU host. Use a Java 21 distribution with a working JVM shared library. Set JAVA_HOME to its root. Install the [Neo4j Community 5.26.32 Unix distribution](https://dist.neo4j.org/neo4j-community-5.26.32-unix.tar.gz) separately, verify the archive and set NEO4J_HOME to its unpacked root containing lib. The original archive SHA-256 is `d279ae6a9b38034280681a558b0cd222dce89f87cc3d9867f1f7bd28ef5ebc30`. A server process is unnecessary for the embedded tests.

```bash
shasum -a 256 -c SHA256SUMS
python3.11 -m venv ../graphcot-env
source ../graphcot-env/bin/activate
python -m pip install -r requirements.txt
python -B verify.py
python -B -m unittest discover -s study -v
python -B study/qualify.py > ../recomputed.json
diff -u receipts/cypher.json ../recomputed.json
python -B study/pilot.py ../scripted-test
python -B charts/render.py
```

Run the checksum command before regeneration. The embedded tests need a writable temporary directory and a JVM heap of 768 MiB plus page cache and native memory. Use fresh output paths. If a host sets a no-exec temporary directory, configure a private writable execution directory for the JVM and JNA.

Expected offline results are four unit tests, 332 matching proofs, six page-cap checks and one binding check. The scripted transport always emits a linked plan and KEEP. It should finish 216 groups with 880 mock requests and `scripted=true`. That number and its mock scores are **not** live results. The archived script contract adds 18 positive and 72 negative controls. To regenerate the CSV files independently, redirect the stdout of `archive/recount.py` and `archive/components.py` to new files. The archived reader also expects the original CRLF CSV convention in contrasts.csv.

## Reproducing model experiments in isolation

The commands below document the original settings for an independent lab. They are outside the offline checks. Only run them on a dedicated machine with no resident services, other requests or exposed public ports. The model uses three B200 GPUs and shared host memory for Engram. The reference stack used vLLM 0.34.0, an NVIDIA NVFP4 snapshot of `nvidia/DeepSeek-V4.1-Flash-1017-NVFP4` at `3ae9c0d3fbbea5370bd06e679d22044db15883f1`, tensor parallel degree 1, DP 3, expert parallelism, asynchronous scheduling, FP8 KV and a 32,768-token limit. Use separate client and inference environments. Set SNAPSHOT in the inference shell to a verified local directory named after the revision. Review the checkpoint implementation before enabling the recorded trust-remote-code option. The engine, GPU libraries and checkpoint need separate licenses and installation. The driver script binds to loopback only. It does not manage another service.

**Paired study.** Start a fresh dedicated server using `bash serve.sh dev`. Wait for readiness without issuing a generation. Run `python -B study/pilot.py ../dev-copy --live --budget-seconds 3600` from the client environment. It uses a private embedded graph, checks the exact number of setup calls, sends at most 1,096 generations, and writes to a new directory only. It does not shut down the server. End that dedicated process when finished. A different environment can produce different choices. Review every early stop and engine count before interpreting results. On the host, run `python -B study/account.py ../dev-copy/units.jsonl > ../bins.json` and then `python -B study/account.py ../bins.json`. The first command checks complete coverage and exact summary reconstruction. Its cost formula applies only to correct initial plans. Do not remove failed plans to make that precondition hold.

**Archive.** Use a disposable Linux copy of archive/runtime with Java 21 and the same Neo4j distribution. Set NEO4J_DIST_PARENT to the parent of neo4j-community-5.26.32. From that directory run `bash database.sh init`, wait for the new instance on loopback port 17696 and run `python -B ledger.py init`. The loader checks that the database is empty and belongs to this run. Keep the generated db.auth, database files and event-level logs private. Use a new vLLM server for each row below, started from the artifact root with `bash serve.sh CELL`. In the runtime directory create the specified empty folder then run `python -B measure.py CELL FOLDER`. End only that dedicated engine between rows. Keep the same isolated Neo4j instance throughout. Finally run `python -B summarize.py` and `python -B live_phases.py` to new JSON files and `bash database.sh stop`.

| CELL | FOLDER | APC |
|---|---|---|
| N1 | boot-00-N1 | off |
| A1 | boot-01-A1 | on |
| A2 | boot-08-A2 | on |
| N2 | boot-09-N2 | off |

Each launch warms nine requests and interleaves 54 fixed controls with 54 tool sessions. The original campaign ran six other configurations between A1 and A2. The instructions reproduce the selected arms, omitting that historical gap. A separate replica cannot recover the exact scheduling of the original co-runners. The archive code retains the original plan, measurement and analysis files, the metrics-only subset of its transport helper and a portable isolated database wrapper. It does not contain the original host orchestration or unrelated serving arms. The portable GPU deployment and Linux database wrapper have not been exercised on a second installation.


## Physical plans and the two-call workflow

This protocol compares a client checking each recipient, a client checking witnesses in batches and a single conditional database query. It evaluates an initial model decision and one final judgment after a graph read. The individual Cypher invocations in between do not each represent a model call.

**Development checks only.** In the same client environment as above, run the following from the package root. These commands use temporary embedded databases, fixed development fixtures and mock HTTP responses only. Each output directory must be fresh.

```bash
python -B experiment/precheck.py
python -B -m unittest discover -s experiment -v
python -B experiment/db_trial.py ../db-check
python -B experiment/score_db.py ../db-check > ../db-check-aggregate.json
python -B experiment/serving.py ../agent-check
python -B experiment/score_agent.py ../agent-check > ../agent-check-aggregate.json
```

The checks include 16 development graphs with ties, incomplete horizons and boundary witnesses. For each of three execution paths there is a regular check and a separate PROFILE run. Expect 48 matches of each kind. The scripted transport covers 48 sessions (4 graphs × 4 policies × 3 repeats), with 48 setup responses and 96 simulated completions. Timings of these checks have no evidentiary value.

**Independent experimental protocol.** Use a fresh directory and a dedicated host for each study. Time the database in isolation. The evaluation generator uses 192 fresh synthetic graphs with 32 or 128 ordered transfers. The first qualifying event is second, in the middle, last or absent. For each destination the comparison account makes either one or six ineligible payments, including a lower-bound decoy. For the temporal task a valid witness is exactly 24 hours later. The second task names the recipient. Each combination has six generated instances. The snapshot is complete for the whole search horizon. Answer quality is scored against independent enumeration.

Use `python -B experiment/db_trial.py ../db-eval --split test` to time these three retrieval strategies. The page size is eight. Each graph and plan is warmed once. Plan order within the graph rotates across three timed repeats, and the graphs are shuffled on each repeat. The final PROFILE pass reports logical operator accesses, independently of wall time. The timing includes client binding and result consumption in an embedded database. Use `python -B experiment/score_db.py ../db-eval` to aggregate. The primary contrast is the median paired reduction from batched to fused on the 96 temporal graphs. Interpret a positive result only if it exceeds 10%, exceeds the median relative repeat range, and the stratified graph bootstrap interval excludes zero. Additional per-call delays of 2 and 10 ms are calculated sensitivity estimates. No network latency is injected.

The model comparison uses only the temporal half. Start the dedicated service with `bash serve.sh dev` exactly as above. Use `python -B experiment/serving.py ../agent-eval --live --budget-seconds 3600` in a separate client environment. No other requests may run on the service. Maximum 48 setup requests and 2,304 measured requests. The client is serial and uses one fresh cache key per session, a fixed rank per graph and repetition, and a 20 second session deadline. Greedy decoding uses up to 96 tokens per response. End the dedicated server after the client returns.

A honors the model's strategy. B and C override only that choice, forcing batch and fused execution respectively. D adds generic cost guidance. Equal evidence produces an identical second prompt. A correct verdict also requires the correct source event identifier and complete proof with the correct scope. Report all attempted sessions, terminal counts and any premature stop. Use `python -B experiment/score_agent.py ../agent-eval` on the execution host. Only complete repeats enter paired contrasts. Report latency for completed responses separately from failures and treat p95 as conditional when timeouts occur. The primary DB experiment and the serving experiment use different machines, so their times cannot be summed. The released run used a time budget derived from the remaining deployment window. Independent reruns use the explicit one-hour budget above.

Keep any generated database password, event records or model response hashes on the execution host. The package does not include model weights or redistribute Neo4j or the inference engine. Use the software and models in accordance with their original terms.
