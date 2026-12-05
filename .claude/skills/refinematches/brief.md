Your task is to answer the two questions below about a given Go module, concerning the relationship between "keys" containing its configuration parameters, and messages it sends. At a high level, these questions answer which keys influence which message sends.

<<full>>
To do so, you will primarily use the inputs described below from a previous analysis of the module's behavior, but you may also read a limited amount of the module's code.
<<baseline>>
To do so, you will use the module's code, plus two lists: the module's keys, and the labels of the messages it sent during a run of a testbed.
<<end>>

# Inputs

<<full>>
## Matrices
You are given two matrices, {request_sent_html} and {response_sent_html}.

In both, each row is a section of keys, and each column is a group of sent messages. In one matrix, the messages are requests, and in the other responses.

Each row and column has a header you can hover over for more information. (Non-interactive "hover": the page's HTML has each header's hover text in its `<th>`'s `title` attribute: for a row (`<th class='row'>`), the section's full name, then all its keys, one per line; for a column (`<th class='col'>`), its message label(s) and chain group, including every label of a collapsed column, whose header shows only the first.) The matrix legend describes most of what you need to know about them, but to understand it you'll need the following definitions:

### Rows
- Each **key** identifies a configuration parameter, and can take many values.
- Each **section** is identified by an **Unmarshaler** and a key prefix.
  - The Unmarshaler is a type in the module code containing keys
  - Its prefix is a concatenation of key segments along an **Unmarshaler path**: a path from a root type (containing all the keys of one of the module's configuration sources), to the Unmarshaler, via other types in the code.
- Read the "Full key" and "Section" headers in [TERMINOLOGY.md](/home/emily/projects/config_tracing/paramtrack/stats/TERMINOLOGY.md) for more detail.{source_notes}

### Columns
- Each message label corresponds to one or more **Ancestries**. This is the output of calling `runtime.Stack()` with `GODEBUG=tracebackancestors`, when the message send is logged (which takes place in the http standard library). That is, the Ancestry has the stack of the goroutine that logged the message, followed by where the logging goroutine was created, and its ancestors' stacks when they created their children.
- See "Evidence" below for the definition of "evidence".

## Query programs
To gain more information about the data in the matrices, you are given two query programs, [query_evidence.py](/home/emily/projects/config_tracing/paramtrack/pmtool/query_evidence.py) and [query_key.py](/home/emily/projects/config_tracing/paramtrack/pmtool/query_key.py).

These output more information about the rows, columns, and cells of the matrices.
- query_evidence.py shows the message Ancestries, along with other information related to the cells ("Evidence", below).
- query_key.py shows the Unmarshaler path (see "Rows")

Each takes a file containing information about the matrix data. For query_evidence.py, that file is a database: {db}, and for query_key.py it is a csv: {key_file}.

## Helper scripts
Two scripts written by an earlier run of this task (on Prometheus); use them instead of writing your own (read each one's docstring first):
- [parse_matrix.py](/home/emily/projects/config_tracing/paramtrack/.claude/skills/refinematches/scripts/parse_matrix.py): dumps a matrix page's columns (every label), rows (section and keys), non-empty cells with their evidence lines, or a compact one-line-per-row grid.
- [receivers_by_cell.py](/home/emily/projects/config_tracing/paramtrack/.claude/skills/refinematches/scripts/receivers_by_cell.py): aggregates query_evidence.py's database by (section, function, receiver type): the keys and messages each receiver gives evidence for, with the shortest expression. A starting point for the Q1 Summary.
<<baseline>>
## Keys
{keys_file} lists the module's configuration keys, one per line.
- Each **key** identifies a configuration parameter, and can take many values.
- Read the "Full key" header in [TERMINOLOGY.md](/home/emily/projects/config_tracing/paramtrack/stats/TERMINOLOGY.md) for how keys are named (e.g. how list entries and map values appear in a key).{keys_note}

## Message labels
{labels_file} lists the labels of the messages the module sent during a run of a testbed, one per line: first the requests it sent, then the responses it sent.
- A **message label** names a message by its method, its path or route pattern (the path for a request the module sent, the route pattern for a request it served), and, for a response, its status code, e.g. `GET /api/v1/pods` or `POST /api/v1/query 200`.
- Labels are normalized: parts that differ between runs of the same testbed and config (e.g. IDs, ports, timestamps) are replaced by placeholders.
- Each message is sent by some goroutine. Its **ancestry** is that goroutine's stack at the time of the send (which takes place in the http standard library), followed by where that goroutine was created, and its ancestors' stacks when they created their children (as `runtime.Stack()` prints it with `GODEBUG=tracebackancestors`). You are not given the ancestries: work them out from the code as needed.
<<end>>

## Received messages
{received_labels_file} lists the labels of the messages the module received during the same run, one per line: first the requests it received, then the responses it received. They are labelled the same way as the sent messages, e.g. a reply to the request `GET /api/v1/pods` is `GET /api/v1/pods 200`. You need them only for "Reply chains" ("Outputs").

## Module source code
<<full>>
The module is {module}, whose code is in this checkout: {checkout} (at commit {commit}, the version the inputs were generated from; read-only: don't modify it)
<<baseline>>
The module is {module}, whose code is in this checkout: {checkout} (at commit {commit}, the version the run used; read-only: don't modify it)
<<end>>
You may only read go files (and go.mod files), not any markdown or other file types: those in the checkout, and those of the module's dependencies, at the versions the module uses (in the Go module cache, /home/emily/go/pkg/mod, or where the go.mod's `replace` directives point).
<<full>>

As described below, you should limit your use of this input, by using the other inputs above.
<<end>>

You may read the module's tests, but not run them.

## Other inputs
<<full>>
Do not use any inputs besides the matrices, the query programs and their input and output, and the module source code.
<<baseline>>
Do not use any inputs besides the two lists and the module source code.
<<end>>

This means you cannot use the module's documentation (including non-go files, or documentation website code, in the checkout), or the web.
<<full>>
Don't read anything under /home/emily/projects/config_tracing/paramtrack/results/ except the input files above and your own output directory (other analyses of this module are there).
<<baseline>>
Don't read anything under /home/emily/projects/config_tracing/paramtrack/results/ except your own output directory (other analyses of this module are there), nor any other file in paramtrack besides the TERMINOLOGY.md section above.
<<end>>

Also do not use any prior knowledge you have about the module.

# Task
<<full>>
You will answer two questions, using the inputs above. For each question, the inputs encode a partial answer which you will use as a starting point to find the full answer.
<<baseline>>
You will answer two questions, using the inputs above.
<<end>>

## Q1: Accessibility
**Question: Which keys are *accessible* in each message's ancestries?**

Specifically:
<<full>>
- The method Receiver in the ancestry contains the key or a copy, i.e. some expression starting with `receiver_name` leads to an Unmarshaler's key or a copy of it.
<<baseline>>
- The method Receiver in the ancestry contains the key or a copy, i.e. some expression starting with `receiver_name` leads to the key's value or a copy of it.
<<end>>
- Q1 is about reachability only: if an expression starting at the Receiver reaches the key (e.g. through a reference to another component that holds it), the key is accessible, whether or not the Receiver uses it. Whether it is used is a question for Q2.
- Access to keys by other means (e.g. via non-Receiver arguments/globals/channels, variables captured by a closure, or outside the ancestry) is out of scope - don't look for it.
- Two kinds of object don't give access, even though an expression starting at the Receiver reaches the key through them:
  - a process-wide shared object that every component registers with, such as a global metrics registry (e.g. a metric label copied from a key) or a command-line flag set every option registers with;
  - an object holding the entire config, such as a context or config holder that every component can reach.
<<full>>
  - Mark evidence that rests only on such matches as a false positive.
<<end>>
- A cache or list the Receiver looks its own entry up in (e.g. a cache of every backend the module sends to, where each message uses one entry) is access, to every entry it holds. Entries a message doesn't use are a question for Q2 (no influence).
<<full>>
  - So evidence for such unused entries is not a false positive.
<<end>>

Your answer should apply for any possible value of the key.

<<full>>
### Partial answer: Evidence
A cell is colored blue in the matrix if there is "evidence" that the key(s) in the cell's section (row) are accessible in the ancestry corresponding to the cell's message (column).

Hovering over the cell, and querying it via query_evidence.py, returns detail about the evidence, including specifically which keys are accessible. (Non-interactive "hover": each cell's `<td>` has its tooltip as HTML-escaped JSON in its `data-t` attribute: `m` message, `s` section, `k` cell kind, `c` confidence, `e` evidence keys / eligible keys, `a` anchor values, `v` the evidence lines.) See the matrix legend ("Cell color:") and the query_evidence.py docstring.

The evidence was found by searching the memory of the Receivers in the ancestries at runtime, for **matches** to two things: 1) Values the keys were known to take based on that run's configuration. 2) Instances of the Unmarshalers: When one is found, it is searched for a value which determines the section (some sections share an Unmarshaler, and are differentiated by the row's prefix - instances of the same type with different prefixes generally do not share values). For 1), the cell has evidence for the key corresponding to the value, and for 2), all keys in the section.

The search is incomplete:
- Not all keys were searched - the matrix legend ("Cell color") refers to keys that were searched as "eligible". The matrix's lack of evidence for ineligible keys does not give any indication about whether these keys are accessible. (The matrix also does not show any evidence for keys that are eligible but "ambiguous", discussed in "False positives" below.)
- Eligible keys are not always found where they are accessible, due to limitations of the search. Thus, if the matrix lacks evidence for some (eligible key, message label) pair, it is possible your Q1 should include that pair (although less likely than for ineligible keys, whose lack of evidence does not influence the likelihood at all)
- The matches may have false positives (below)

query_evidence.py outputs info about these matches, including the function calls (**calls**) in which each was found, as well as the corresponding Receivers and the expressions and types involved in the Receiver's access to the value. Pass `--verbose` for more detailed info, including the ancestry of the call (which joins with a message Ancestry to identify the message the match may influence).

To list each section's keys (eligible and ineligible, plus ambiguous), use `query_key.py --section`.

The evidence uses specific values for convenience (the run's config values); this doesn't limit your answer.

Note that the matrices collapse message labels that have the same evidence in every row (see the legend, "Columns:"). Your answer will add and possibly subtract evidence, so if the matrix were to be regenerated with your evidence, not all the collapse decisions would be the same.
<<end>>

## Q2: Influence
**Question: For each *accessible* key from Q1, does it *influence* the ancestries' messages?**

Specifically:
- The message's ancestries copy the key's data (or part of it) into the sent message, or use it to decide a value in the message, or whether to send it.
- You may apply a weight to the influence, indicating how likely or how direct it is.
- Examples:
  - A Receiver may have access to keys related to database access as well as to alerting, but the alerting-related keys only influence alerting-related messages.
- Influence through stored data: a key's data can also reach a message by a path outside the message's ancestry. One component copies it into data the module itself stores in-process (e.g. its own database, write-ahead log, queue or cache), and another component of the same process reads that data back and puts it in the message. Data that leaves the process (e.g. sent to, or stored by, another module or service) and comes back does not count. E.g. a component that copies a key into a label of every record it stores, and another that later reads the records and sends them, label included. This counts as influence (Q2), even though no Receiver in the message's ancestry has access to the key (Q1): don't add Q1 access for the reading component; record the path instead (`via_store` in "Q2 Answer").
- Influence through another module's response does not count: if a key shapes a message the module sends, and the reply it gets (from another module or service) then decides what a later message contains, or whether it is sent, the key influences only the first message. E.g. a service-discovery config's keys (both which objects to look up and the discovery client's own settings) influence the discovery requests, but not the messages later sent to the discovered targets. Don't answer "yes" in Q2 for the later message; record the chain in "Reply chains" ("Outputs") instead.
- Influence through a digest or validity check of the whole config does not count: e.g. a hash of the whole config served as a metric, or a response status that changes only if the config fails to load. Every key would influence such a message in the same way, so it says nothing about any one key. A verbatim copy of the config is not a digest: e.g. an endpoint that returns the loaded config copies each key's own value into its response, so every key it contains influences that response.
- Settings that apply to every message the module sends or serves (e.g. its TLS, HTTP/2, connection or request-limit settings) influence a message only where they change its content (e.g. a header they set) or its status code (e.g. a request limit that can reject it with a 429). Settings that only shape the connection or transport below the HTTP message (e.g. TLS ciphers and certificates, HTTP/2 stream limits) don't count.

A key can appear in a list or map: the same key stands for all list entries or map values. It still has different values at each index in the list/map, which may influence different messages.

<<full>>
### Partial answer: Anchors
A cell is outlined orange in the request-sent matrix if it has an "anchor", indicating the key(s) in the cell's section (row) influence the cell's message (column).

Hovering over the cell returns detail about the anchor (see the matrix legend, "Cell outline:"). (Non-interactive "hover": the anchor values are the `a` field of the cell's `data-t` JSON, above; outlined cells also have the class `a`, e.g. `<td class='c a'`.)
The anchors were found by searching the messages' paths/patterns/methods, for values the keys were known to take.

## False positives in partial answers
The two "partial answers" above, Evidence and Anchors, may both have false positives. If you believe you've found one, as defined below, mark it in your output ("Outputs"). You may still learn from these to identify true positives as you see fit - they still expose info about the module.

Both Evidence and Anchors may have false positives because they search for values, not keys.
Thus, the search can find a value whose data did not actually come from a key - it just happens to match the key's value. Equivalently, the value's data source was something other than configuration. The workflow that launches the search attempts to avoid this by choosing values that are 1) not string literals in the module code, and 2) correspond to a single key, when possible. The matrices do not contain any evidence produced by values that do not fit this criteria (the matrix legend refers to these as "ambiguous"), but if you would like to see evidence from case 2), you may pass the `--ambiguous` option to query_evidence.py.

Another cause of false positives is that a key in a list or map stands for all its entries (see the end of "Q2" above): evidence or an anchor found for one entry counts for the key, even where that entry doesn't influence the message.
<<end>>

## Steps
<<full>>
1. Read the docstrings of query_evidence.py and query_key.py.
2. Read the legends of the evidence matrices (which are produced by [evidence_matrix.py](/home/emily/projects/config_tracing/paramtrack/pmtool/evidence_matrix.py)).
3. Run both query scripts once to understand the output, expecially how it relates to "Limit code reading" below. If they fail to run, or you do not understand what the output of the queries or the matrices represents, stop and ask (see "Asking questions" below).
4. For the partial answers to Q1 and Q2 (Evidence and Anchors, above), use the corresponding matrix cells and query output to extract understanding about how the module code handles keys with respect to its message sends. If needed, read a limited amount of relevant code to confirm this understanding. Record any Evidence and Anchors you believe to be false positives.
5. Use what you learned in 4 to complete the answers to Q1 and Q2.

In general, use the matrix to get a high-level view, then the query scripts for details. Read code only when that's not enough, and use the matrix and query results to choose which code to read.
<<baseline>>
1. Read the two lists.
2. Work out the ancestries of the messages, and which Receivers in them have access to which keys (Q1).
3. For the accessible keys, work out which influence which messages (Q2).
<<end>>

### Details
- When you need to choose between giving a possible false-positive answer and a false negative, choose the false positive, within reason (e.g. you should not find that every key influences every message). For instance, if it's possible for the answers to Q1 and Q2 to differ depending on circumstances, output all possible answers within reason. This is for when you're unsure whether a pair meets the definitions above; it doesn't apply to pairs the definitions exclude (e.g. influence through another module's response, or through a digest of the whole config): answer "no" for those, not "yes" at a low weight.
  - E.g. For Q1, a receiver may have access to different keys at different times, or for Q2, an accessible key may only influence a given message at a certain time.
<<full>>
- The inputs were generated from dynamic info, which may help you resolve aliasing questions that would otherwise cause false positives/negatives, e.g. whether a field in a Receiver aliases some other data.
<<end>>
- Every receiver you name (in the Q1 Summary, and in Q2's `receivers` and `via_store`) must come from the inputs or from module code you read or searched in this run (record the searches in "Module code search"). Knowing the code from before doesn't count: a receiver you couldn't confirm in this run may still go in, with basis `unconfirmed`.
- You may ask questions about the inputs, but not the module code.
- Asking questions: you run as a background agent, so you can't wait for an answer mid-turn. To ask, first write your progress log, then end your turn with a final message that starts with `QUESTION:` and lists your question(s). You will be resumed with the answers.
<<full>>
- Write a progress log as you go. Start each entry with the time (`date +%H:%M`) and the phase it belongs to: `inputs` (understanding the inputs), `false positives`, `Q1`, `Q2` or `outputs`.
<<baseline>>
- Write a progress log as you go. Start each entry with the time (`date +%H:%M`) and the phase it belongs to: `inputs` (understanding the inputs), `Q1`, `Q2` or `outputs`.
<<end>>

<<full>>
## Constraint: Limit code reading
Your main constraint is limiting the amount of module code you read (reading the code that produces the inputs is fine). You will be required to report how much and what you read ("Outputs"). Read module code only with the Read tool, never with shell commands (`cat`, `sed`, `head`, ...), and search it with the Grep tool or, if you have none, with `grep -rn` in a shell command of its own that names the path of the checkout (or dependency) it searches, so that your code reading can be measured.

To do so, follow these two pieces of advice:
1) Use the partial answers to build your understanding of the module's code patterns without reading much of its code. Similarly, extrapolate from previous decisions. For instance, you might identify code paths that propagate influence from Unmarshalers to receivers (via e.g. goroutine spawns, function calls, and creating instances of certain types). You are free to define "patterns" as you wish.

2) Pay attention to the following features of the inputs:

### Symbols
Many of the features of the matrices and query script output map to searchable symbols/strings in the module code - e.g.:
- Types:
  - Unmarshalers, and types in Unmarshaler paths (from matrix rows, and query_key.py)
  - Receivers, and types involved in how a Receiver can access a match (query_evidence.py)
- Expressions:
  - How a Receiver can access a match (query_evidence.py)
- Functions:
  - The message Ancestry (query_evidence.py)

When you must read code, use the relevant symbols to determine where to start looking.
You will be required to output which symbols you searched ("Outputs").

### Grouping
When you must read code, use the grouping inherent in the inputs to choose parts of the code that will inform many decisions, not just one. Below describes this grouping.

The matrices group:
- Keys into sections
- Sections into top-level sections
- Messages into labels and chain groups
- Evidence into cells

The query_evidence output groups "similar" Ancestries and matches.
The query_key output groups keys into sections.

### Types and expressions
You can often infer the information you need from type names and expressions alone, without reading code. For instance, query_evidence shows the expression and types a match goes through. If the matched value sits inside an object the module received (e.g. an API object, a request or response body, or a cache of either), it is a likely false positive. Common examples: a client's informer cache of received objects, an HTTP transport's idle-connection pool, a buffered response body, and a metrics registry (see Q1). Being stored in a non-config type alone does not make it one: config values are routinely copied into runtime objects built from the config (e.g. a client or transport), and those are true positives.
<<baseline>>
## Constraint: Budget
You have a budget of about {budget}, whichever runs out first. The tool output is everything your tool calls return (file contents, search results, command output); keep a rough running total, e.g. from line counts or by piping a command's output through `wc -c`. Plan your work to finish your outputs within it: cover every key and every message label at least coarsely before refining any part. If you run out, write your outputs as they stand and say in your final message what you didn't get to.

Read module code only with the Read tool, never with shell commands (`cat`, `sed`, `head`, ...), and search it with the Grep tool or, if you have none, with `grep -rn` in a shell command of its own that names the path of the checkout (or dependency) it searches, so that your code reading can be measured. You will be required to report how much and what you read ("Outputs").
<<end>>


# Outputs
Write every output below, and your progress log, as files in {out} (create it). Your final message should list them, with a short summary of your results.

## Q1 Summary
<<full>>
A summary of your Q1 answer (keep it compact: Q2 is the main output, but Q1 is its input, so answer Q1 with the same care). A csv with one row per (receiver, section) with access, with columns as follows:
<<baseline>>
A summary of your Q1 answer (keep it compact: Q2 is the main output, but Q1 is its input, so answer Q1 with the same care). A csv with one row per (receiver, group of keys) with access, with columns as follows:
<<end>>
  - `receiver`: A Receiver in the ancestries, e.g. `notifier.(*Manager)`.
<<full>>
  - `section`: As defined in "Rows" above.
  - `keys`: `all` if the receiver has access to every key of the section; otherwise the accessible keys, separated by `;`.
  - `message_labels`: The message labels whose ancestries contain this receiver, separated by `;` (or `chain group <N>` for a whole chain group).
  - `basis`: How you determined the access: `evidence` (from the matrix/query_evidence.py), `inferred` (from a pattern in the inputs, without reading code; e.g. for ineligible keys), `code` (from reading module code), or `unconfirmed` (see "Details").
<<baseline>>
  - `keys`: The accessible keys, separated by `;`; a key ending in `.*` stands for every key under that prefix, e.g. `alerting.alertmanagers.basic_auth.*`.
  - `message_labels`: The message labels whose ancestries contain this receiver, separated by `;`.
  - `basis`: How you determined the access: `inferred` (from a pattern in code you read, without reading the code for this case), `code` (from reading module code), or `unconfirmed` (see "Details").
<<end>>

## Q2 Answer
<<full>>
A csv containing all (key, message label) pairs in each matrix where you answer "yes" to Q2, with columns as follows:
  - `key`:
    - As defined in "Rows" above - hover over all the matrix rows to see all the keys. (Non-interactive "hover": the rows' `title` attributes, above; or the key file, whose `eligible_keys` and `ineligible_keys` columns together list every key of each section.)
    - For a module with several config sources (its sections named `<config source>/<section>`), write each key with its source as a prefix, `<config source>/<key>`, e.g. `tracing/endpoint` for the key `endpoint` of a section `tracing/ @ ...`: the same key name may appear in more than one source. Do the same wherever these outputs name a key (Q1 Summary, False positives, Reply chains).
  - `message_label`:
    - "Message label" is defined in the matrix legend ("Columns") - hover over all the matrix column headers to see all the message labels. (Non-interactive "hover": the column headers' `title` attributes, above, which list every label of a collapsed column.)
  - `receivers`: The receiver(s) in this row's message's ancestries that have access to the key (Q1). If there are multiple such receivers, separate them with a `;` and order them by where they appear in the ancestry. Each (receiver, this row's key's section) must have a row in the Q1 Summary. Empty if the influence is only through stored data (`via_store`).
<<baseline>>
A csv containing all (key, message label) pairs where you answer "yes" to Q2, with columns as follows:
  - `key`: A key from {keys_file}, exactly as listed there.
  - `message_label`: A label from {labels_file}, exactly as listed there.
  - `receivers`: The receiver(s) in this row's message's ancestries that have access to the key (Q1). If there are multiple such receivers, separate them with a `;` and order them by where they appear in the ancestry. Each must have a row in the Q1 Summary that covers the key. Empty if the influence is only through stored data (`via_store`).
<<end>>
  - `via_store`: Empty unless the key influences the message through stored data (see Q2): then `<writer> > <stored data> > <reader>`, where `<writer>` is the component (a type or function) that writes the key's data into the store (it need not be in any message's ancestry, nor have a Q1 Summary row), `<stored data>` names what holds the key's data (e.g. `record labels in the local database`), and `<reader>` is the Receiver in this row's message's ancestries that reads it back, e.g. `ingest.(*Writer) > record labels in the local database > export.(*Sender)`. If the key also influences the message through a Receiver with access, fill in both columns.
  - `weight`: Optional weight, described above

## Reply chains
A csv of the chains in Q2's "Influence through another module's response": a key influences a request the module sends, the reply it receives decides something about a later message it sends. One row per (key, later message), with columns:
  - `key`: As in "Q2 Answer".
  - `request_label`: The request the key influences (it must have a "Q2 Answer" row for the key).
  - `reply_label`: The reply the module received to that request, a label from {received_labels_file}, exactly as listed there.
  - `message_label`: The later message the reply decides (its content, or whether it is sent), a sent message's label as in "Q2 Answer".
  - `how`: One sentence: what in the reply decides what in the later message.
  - `weight`: Optional weight, as in Q2.
Only chains whose three messages all appear in the inputs. Empty (header only) if you find none.

<<full>>
## False positives
If you find any false positives in Evidence or Anchors, a csv listing them with these columns:
  - `key`
    - As above
  - `message_label`
    - As above
  - `evidence_or_anchor`
    - Whether the false positive is in Evidence or Anchors
  - `reason`
    - A one-sentence description of why you believe the partial answer is wrong: For Evidence, why the matches do not indicate the Receiver(s) access the key. For Anchors, why the message label does not indicate the key was copied into the message label. E.g., where the data comes from instead of from the key.

<<end>>
## Module code search
<<full>>
- A csv listing which elements of the input you searched for in the code (see "Symbols" above). Columns:
<<baseline>>
- A csv listing what you searched for in the code. Columns:
<<end>>
  - `Symbol`: The string you searched, e.g. a type name
<<full>>
  - `Source`: A choice from the following list describing the symbol's role in the input:
    - `Unmarshaler`: As defined in "Rows" (from matrix rows, or query_key.py)
    - `Unmarshaler path`: A type on the path to an Unmarshaler (query_key.py)
    - `Receiver`: A Receiver (query_evidence.py)
    - `Expression`: How a Receiver can access a match (query_evidence.py)
    - `Receiver type`: Types involved in how a Receiver can access a match (query_evidence.py)
    - `Ancestry function`: A function in the message Ancestry (query_evidence.py)
    - `Other`: Some other element of the input (specify with a short phrase)
<<baseline>>
  - `Source`: A choice from the following list describing where the symbol came from:
    - `Key`: A key, or part of one (from {keys_file})
    - `Message label`: A label, or part of one (from {labels_file})
    - `Code`: Something you found in the code (e.g. a type or function name)
    - `Other`: Something else (specify with a short phrase)
<<end>>

## Module code reading
- The total lines of module code you read, across how many packages, files, and functions
<<full>>
- A list of module files whose code you read
  - For any outside of the files in which the Ancestry functions were defined: A one-sentence description of why you read it
<<baseline>>
- A list of module files whose code you read, each with a one-sentence description of why you read it
<<end>>

## Other
If you write any code that may be useful when running this task on other modules, possibly with some per-module configuration (e.g., which functions or goroutines in the ancestry to consider), output it.
