# Flags as a config source

The shared code for a config source that is a module's command-line flags (module.py's `"flags": True`; the modules
README, "Flags"), for modules that register their flags with [pflag](https://github.com/spf13/pflag).

The flags are found at run time, from the module's real flag sets, not from the AST. Switching to the AST doesn't make
sense: (1) it doesn't reduce module-specific code, and (2) the way the module names its flags makes it hard to
identify them statically. The justification, for kube-apiserver, is in
[modules/kube-apiserver/flags/README.md](../modules/kube-apiserver/flags/README.md), "Why at run time, not from the
AST".

- [flagkeys.py](flagkeys.py): steps 2 and 4's outputs from the flag table (its docstring has the table's and the
  concrete config's formats, and the sections), and `go`, which runs the flag programs below.
- **The flag programs** (Go, `package main`, each run as one program with the module's files):
  - the flag table: [flagsets.go](flagsets.go) and [table.go](table.go), plus the module's `newOptions` and
    `table_main.go`;
  - the flag check: [flagsets.go](flagsets.go) and [check.go](check.go) (the config's command line, and parsing it),
    plus the module's `newOptions` and `check_main.go` (its own checks, e.g. kube-apiserver's `Complete` and
    `Validate`).

  Each program is compiled in the module's checkout, since the module's files import its packages: `flagkeys.go`
  copies its files into one directory and runs `go run <files>` there (`go run` needs the files in one directory,
  which may be outside the checkout).

## Adding a module
In module.py, set `FLAG_DIR` to a directory with, like [kube-apiserver's](../modules/kube-apiserver/flags/):
- `options.go`: `func newOptions() (<the options struct pointer>, []namedSet)`, building the options and registering
  the flags as the module's binary does;
- `table_main.go`: `main`, calling `writeTable(newOptions())`;
- `check_main.go` (optional): `main`, checking a config as the module does at start.

Mark each file `//go:build ignore`: they're only built through `flagkeys.go`, and the tag keeps the Go tools from
building the directory as one package (each program has its own `main`).
