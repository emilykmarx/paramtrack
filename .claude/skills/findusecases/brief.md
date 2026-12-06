# Input
You are given 4 files, all in {paths_dir}:
- message_paths_influence.txt
- message_paths.txt
- sample_path_lengths.md
- sample_path_ends.md

They all show paths of messages sent between six Go modules and external endpoints in an application. The modules: "kube-apiserver" is the kubernetes api server, "alertmanager" is the Prometheus alertmanager, "caddy" is the caddy ingress controller; "grafana", "etcd", and "prometheus" are self-explanatory. External endpoints are listed in "<>".

Adjacent messages in the path are generally causally related to each other, although there may be false positives.

## Sample path files
In sample_path_lengths.md and sample_path_ends.md, the format is as follows:

Each path has a node per line, possibly followed by an edge annotation on the next line. The format is:
```
<sender module> => <receiver module> req|resp <method> [<code>]: <node annotations>
[<edge annotations>]
```

Node annotations represent request paths (for the client side) or route patterns (for the server side):
```
{<sender paths/pattern>} => {<receiver paths/pattern>}
```
(Only one shown when they're the same)

Edge annotations show more details about the paths/patterns.

## Full path file
message_paths.txt is a superset of the paths in sample_path_lengths.md and sample_path_ends.md.

The format is more condensed than the sample files, but represents the same information:
One path per line, starting with the length, and edges shown as `==>` or `==[edge annotation]==>`.

## Influence file
message_paths_influence.txt shows all the paths in message_paths.txt, along with the configuration parameters that influence the messages involved. The definition of "influence" is broad: The value of the sending module's parameter impacted something about the message contents or decision to send it.

The format is similar to sample_path_lengths.md and sample_path_ends.md, but the number at the beginning of each path is the line number of the corresponding path in message_paths.txt. Each node is numbered `<message_paths line number>.<node number>`, and below the node are the parameters that influence it, listed under "direct" or "indirect". Ignore the "indirect" ones in every path except {indirect_paths}.

## Task
Your task is:
- For a sampling of the paths in message_paths_influence.txt, find examples on the web where a developer/operator/user ("querier") of an application using some subset of the modules in the path, is asking or answering a question relating to some of the messages involved in the path, and to some of the parameters listed for that path in message_paths_influence.txt (again, ignore the "indirect" ones except for the path numbers above).

The examples can be from github issues, forums, troubleshooting documentation, etc.

Each example must satisfy these criteria:
  - Involves non-obvious behavior (e.g. a subtle interaction between modules, or an unexpected impact of configuration)
  - Some of the messages on the path in message_paths_influence.txt, and some of the parameters listed for it in that file, must be discussed either in the initial question and/or in one of the plausible answers.

Other than these criteria, you can define this broadly, e.g.:
  - The querier may be observing a slight variation of the messages as listed in the files (e.g., with different response codes, or involving a different external endpoint)
  - The querier could be trying to debug a current problem, avoid a future one, or just understand something about configuration or a message

## Sampling
When choosing paths from the {n_paths} paths you're given, prefer longer ones.
Also ensure the examples you select are diverse: they should involve a variety of modules, behaviors, parameters, and applications.

To help, sample_path_lengths.md and sample_path_ends.md both sample from message_paths.txt, with two different definitions of variety.

Stop when you've found examples corresponding to at least 10 different paths, where the examples taken together cover the following:
- The parameters discussed involve the config of all 6 modules.
- The messages discussed involve all 6 modules.
- The behaviors below ("Behaviors") are involved.
- At least one (if possible, two) of the paths with non-ignored "indirect" parameters is involved (see "Ignore the "indirect"" above), and at least one of its "indirect" parameters is discussed.
- At least 3 of the paths are length > 4 (as defined in message_paths.txt), preferably more
- The parameters discussed appear near the beginning, middle, and end of the path
- The querier is asking or answering the question for the following purposes:
  - To debug a problem (e.g. they want to know what configuration change could be causing an unexpected message)
  - To prevent a problem (e.g. they're unsure of the potential impact of changing a parameter)
  - To understand an application (e.g. they're unsure why a parameter impacts a message)

(You do not need any single example to satisfy all these criteria, e.g. each example may involve only a few modules, a single parameter, etc.)

### Behaviors to cover
- viewing a grafana dashboard
- a user of a web application noticing a problem
- prometheus scraping a target
- the kubernetes api server handling requests for info about the cluster, or requests to change something about the cluster

# Output
Write everything to {out}.
- For each example:
  - The line number of the path in message_paths.txt
  - A 1-sentence summary of the example
  - The name(s) of the parameters involved, as message_paths_influence.txt lists them
  - The web link (if you find multiple discussions of a similar issue, list them all)
  - A few more sentences summarizing the question and answer (or plausible answers, if multiple), and why it was non-obvious
  - If you're not sure if it satisfies the criteria, explain why in a few sentences.

- Log enough information so if you're asked to continue this task later to find more examples, you won't repeat your work.
- Keep a progress log as you go.

# Notes
- If after you read this prompt and one of the paths files you have questions, ask (end your turn with a message starting `QUESTION:`; the answers will be sent back to you) - but while finding the examples, don't stop. If you're not sure if an example satisfies the criteria, don't ask - output it anyway, with a note about why you're not sure.
- The labels the input file uses for messages and parameters may differ slightly from the web discussion; use your judgement to determine if they likely refer to the same thing.
- You may use any knowledge you have to think of potentially interesting examples, but you should output a list of web links discussing the examples
- The paths you're given are from an application that is mostly behaving as expected, but in order to satisfy the requirements your examples will need to involve unexpected behaviors. To help with this, you can use the "slight variation" explained above as needed, but try to limit it to response codes and other small changes.
