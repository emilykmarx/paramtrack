Your task is to answer the two questions below about a given Go module, concerning the relationship between "keys" containing its configuration parameters, and messages it sends. At a high level, these questions answer which keys influence which message sends.

To do so, you will use the module's code, plus two lists: the module's keys, and the labels of the messages it sent during a run of a testbed.

# Inputs

## Keys
{keys_file} lists the module's configuration keys, one per line.
- Each **key** identifies a configuration parameter, and can take many values.
- Read the "Full key" header in [TERMINOLOGY.md](/home/emily/projects/config_tracing/paramtrack/stats/TERMINOLOGY.md) for how keys are named (e.g. how list entries and map values appear in a key).{keys_note}

## Message labels
{labels_file} lists the labels of the messages the module sent during a run of a testbed, one per line: first the requests it sent, then the responses it sent.
- A **message label** names a message by its method, its path or route pattern (the path for a request the module sent, the route pattern for a request it served), and, for a response, its status code, e.g. `GET /api/v1/pods` or `POST /api/v1/query 200`.
- Labels are normalized: parts that differ between runs of the same testbed and config (e.g. IDs, ports, timestamps) are replaced by placeholders.
- Each message is sent by some goroutine. Its **ancestry** is that goroutine's stack at the time of the send (which takes place in the http standard library), followed by where that goroutine was created, and its ancestors' stacks when they created their children (as `runtime.Stack()` prints it with `GODEBUG=tracebackancestors`). You are not given the ancestries: work them out from the code as needed.

## Module source code
The module is {module}, whose code is in this checkout: {checkout} (at commit {commit}, the version the run used; read-only: don't modify it)
You may only read go files (and go.mod files), not any markdown or other file types: those in the checkout, and those of the module's dependencies, at the versions the module uses (in the Go module cache, /home/emily/go/pkg/mod, or where the go.mod's `replace` directives point).

You may read the module's tests, but not run them.

## Other inputs
Do not use any inputs besides the two lists and the module source code.

This means you cannot use the module's documentation (including non-go files, or documentation website code, in the checkout), or the web. Don't read anything under /home/emily/projects/config_tracing/paramtrack/results/ except your own output directory (other analyses of this module are there), nor any other file in paramtrack besides the TERMINOLOGY.md section above.

Also do not use any prior knowledge you have about the module.

# Task
You will answer two questions, using the inputs above.

## Q1: Accessibility
**Question: Which keys are *accessible* in each message's ancestries?**

Specifically:
- The method Receiver in the ancestry contains the key or a copy, i.e. some expression starting with `receiver_name` leads to the key's value or a copy of it.
- Access to keys by other means (e.g. via non-Receiver arguments/globals/channels, or outside the ancestry) is out of scope - don't look for it.
- This includes a copy held in a process-wide shared object that the Receiver merely points to, such as a global metrics registry that every component registers with (e.g. a metric label copied from a key). It does not count as access, even though an expression starting at the Receiver reaches it.
- A cache or list the Receiver looks its own entry up in (e.g. a cache of every datasource, where each message uses one) is access, to every entry it holds. Entries a message doesn't use are a question for Q2 (no influence).

Your answer should apply for any possible value of the key.

## Q2: Influence
**Question: For each *accessible* key from Q1, does it *influence* the ancestries' messages?**

Specifically:
- The message's ancestries copy the key's data (or part of it) into the sent message, or use it to decide a value in the message, or whether to send it.
- You may apply a weight to the influence, indicating how likely or how direct it is.
- Examples:
  - A Receiver may have access to keys related to database access as well as to alerting, but the alerting-related keys only influence alerting-related messages.
- Influence through stored data: a key's data can also reach a message by a path outside the message's ancestry. One component copies it into data the module itself stores in-process (e.g. its own database, write-ahead log, queue or cache), and another component of the same process reads that data back and puts it in the message. Data that leaves the process (e.g. sent to, or stored by, another module or service) and comes back does not count. E.g. a component that copies a key into a label of every record it stores, and another that later reads the records and sends them, label included. This counts as influence (Q2), even though no Receiver in the message's ancestry has access to the key (Q1): don't add Q1 access for the reading component; record the path instead (`via_store` in "Q2 Answer").
- Influence through another module's response does not count: if a key shapes a message the module sends, and the reply it gets (from another module or service) then decides what a later message contains, or whether it is sent, the key influences only the first message. E.g. a service-discovery config's keys (both which objects to look up and the discovery client's own settings) influence the discovery requests, but not the messages later sent to the discovered targets. That chain of messages is analysed separately.
- Influence through a digest or validity check of the whole config does not count: e.g. a hash of the whole config served as a metric, or a response status that changes only if the config fails to load. Every key would influence such a message in the same way, so it says nothing about any one key.
- Settings that apply to every message the module sends or serves (e.g. its TLS, HTTP/2, connection or request-limit settings) influence a message only where they change its content (e.g. a header they set) or its status code (e.g. a request limit that can reject it with a 429). Settings that only shape the connection or transport below the HTTP message (e.g. TLS ciphers and certificates, HTTP/2 stream limits) don't count.

A key can appear in a list or map: the same key stands for all list entries or map values. It still has different values at each index in the list/map, which may influence different messages.

## Steps
1. Read the two lists.
2. Work out the ancestries of the messages, and which Receivers in them have access to which keys (Q1).
3. For the accessible keys, work out which influence which messages (Q2).

### Details
- When you need to choose between giving a possible false-positive answer and a false negative, choose the false positive, within reason (e.g. you should not find that every key influences every message). For instance, if it's possible for the answers to Q1 and Q2 to differ depending on circumstances, output all possible answers within reason. This is for when you're unsure whether a pair meets the definitions above; it doesn't apply to pairs the definitions exclude (e.g. influence through another module's response, or through a digest of the whole config): answer "no" for those, not "yes" at a low weight.
  - E.g. For Q1, a receiver may have access to different keys at different times, or for Q2, an accessible key may only influence a given message at a certain time.
- You may ask questions about the inputs, but not the module code.
- Asking questions: you run as a background agent, so you can't wait for an answer mid-turn. To ask, first write your progress log, then end your turn with a final message that starts with `QUESTION:` and lists your question(s). You will be resumed with the answers.
- Write a progress log as you go. Start each entry with the time (`date +%H:%M`) and the phase it belongs to: `inputs` (understanding the inputs), `Q1`, `Q2` or `outputs`.

## Constraint: Budget
You have a budget of about {budget}. Plan your work to finish your outputs within it: cover every key and every message label at least coarsely before refining any part. If you run out, write your outputs as they stand and say in your final message what you didn't get to.

Read module code only with the Read tool, never with shell commands (`cat`, `sed`, `head`, ...), and search it with the Grep tool or, if you have none, with `grep -rn` in a shell command of its own that names the path of the checkout (or dependency) it searches, so that your code reading can be measured. You will be required to report how much and what you read ("Outputs").



# Outputs
Write every output below, and your progress log, as files in {out} (create it). Your final message should list them, with a short summary of your results.

## Q1 Summary
A summary of your Q1 answer (keep it compact: Q2 is the main output, but Q1 is its input, so answer Q1 with the same care). A csv with one row per (receiver, group of keys) with access, with columns as follows:
  - `receiver`: A Receiver in the ancestries, e.g. `notifier.(*Manager)`.
  - `keys`: The accessible keys, separated by `;`; a key ending in `.*` stands for every key under that prefix, e.g. `alerting.alertmanagers.basic_auth.*`.
  - `message_labels`: The message labels whose ancestries contain this receiver, separated by `;`.
  - `basis`: How you determined the access: `inferred` (from a pattern, without reading the code for this case) or `code` (from reading module code).

## Q2 Answer
A csv containing all (key, message label) pairs where you answer "yes" to Q2, with columns as follows:
  - `key`: A key from {keys_file}, exactly as listed there.
  - `message_label`: A label from {labels_file}, exactly as listed there.
  - `receivers`: The receiver(s) in this row's message's ancestries that have access to the key (Q1). If there are multiple such receivers, separate them with a `;` and order them by where they appear in the ancestry. Each must have a row in the Q1 Summary that covers the key. Empty if the influence is only through stored data (`via_store`).
  - `via_store`: Empty unless the key influences the message through stored data (see Q2): then `<writer> > <stored data> > <reader>`, where `<writer>` is the component (a type or function) that writes the key's data into the store (it need not be in any message's ancestry, nor have a Q1 Summary row), `<stored data>` names what holds the key's data, and `<reader>` is the Receiver in this row's message's ancestries that reads it back. If the key also influences the message through a Receiver with access, fill in both columns.
  - `weight`: Optional weight, described above

## Module code search
- A csv listing what you searched for in the code. Columns:
  - `Symbol`: The string you searched, e.g. a type name
  - `Source`: A choice from the following list describing where the symbol came from:
    - `Key`: A key, or part of one (from {keys_file})
    - `Message label`: A label, or part of one (from {labels_file})
    - `Code`: Something you found in the code (e.g. a type or function name)
    - `Other`: Something else (specify with a short phrase)

## Module code reading
- The total lines of module code you read, across how many packages, files, and functions
- A list of module files whose code you read, each with a one-sentence description of why you read it

## Other
If you write any code that may be useful when running this task on other modules, output it.
