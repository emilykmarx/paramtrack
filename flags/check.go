//go:build ignore

// The shared part of a module's flag check program (README.md here): the command line a flags config makes (as the
// testbed passes it), and parsing it with the module's flag sets. The module's own files register the flags and do
// the module's own checks (e.g. ../modules/kube-apiserver/flags/check_main.go).
package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"sort"
	"strings"

	"github.com/spf13/pflag"
)

// configArgs is a flags config (flagkeys.py: a JSON object, flag name => value or list) as command-line arguments
func configArgs(config string) []string {
	var c map[string]any
	b, err := os.ReadFile(config)
	if err == nil {
		err = json.Unmarshal(b, &c)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(2)
	}
	names := make([]string, 0, len(c))
	for n := range c {
		names = append(names, n)
	}
	sort.Strings(names)
	var out []string
	for _, n := range names {
		vs, ok := c[n].([]any)
		if !ok {
			vs = []any{c[n]}
		}
		for _, v := range vs {
			out = append(out, fmt.Sprintf("--%s=%v", n, v))
		}
	}
	return out
}

// commandLine is the config's arguments after those of base (a file of arguments, one per line; "" for none) whose
// flags the config doesn't set
func commandLine(config, base string) []string {
	args := configArgs(config)
	if base == "" {
		return args
	}
	f, err := os.Open(base)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(2)
	}
	defer f.Close()
	set := map[string]bool{}
	for _, a := range args {
		set[strings.SplitN(a, "=", 2)[0]] = true
	}
	var out []string
	s := bufio.NewScanner(f)
	for s.Scan() {
		if a := strings.TrimSpace(s.Text()); a != "" && !set[strings.SplitN(a, "=", 2)[0]] {
			out = append(out, a)
		}
	}
	return append(out, args...)
}

// parse parses args with the flags of sets, as one flag set
func parse(sets []namedSet, args []string) error {
	fs := pflag.NewFlagSet("check", pflag.ContinueOnError)
	for _, set := range sets {
		fs.AddFlagSet(set.fs)
	}
	return fs.Parse(args)
}
