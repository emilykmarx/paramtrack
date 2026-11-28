//go:build ignore

// kube-apiserver's flag check program, with paramtrack's flags/check.go and options.go: checks a flags config as the
// API server checks its flags at start, without serving. It parses the flags, then completes and validates the
// options (options.ServerRunOptions' Complete and Validate). Complete reads the files kind's flags name, so the
// testbed's cc_vm.py check builds this and runs it in the node; locally it catches parse errors only.
//
//	check <config.json> [<base flags file: kind's flags, one per line>]
//
// Exits 1 with the errors if the flags don't parse, complete or validate.
package main

import (
	"fmt"
	"os"

	utilfeature "k8s.io/apiserver/pkg/util/feature"
	utilversion "k8s.io/apiserver/pkg/util/version"
)

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: check <config.json> [<base flags file>]")
		os.Exit(2)
	}
	base := ""
	if len(os.Args) > 2 {
		base = os.Args[2]
	}
	args := commandLine(os.Args[1], base)
	// (as NewAPIServerCommand, before its flags)
	utilversion.DefaultComponentGlobalsRegistry.ComponentGlobalsOrRegister(
		utilversion.DefaultKubeComponent, utilversion.DefaultBuildEffectiveVersion(), utilfeature.DefaultMutableFeatureGate)
	s, sets := newOptions()
	if err := parse(sets, args); err != nil {
		fmt.Println("parse:", err)
		os.Exit(1)
	}
	if err := utilversion.DefaultComponentGlobalsRegistry.Set(); err != nil {
		fmt.Println("versions and feature gates:", err)
		os.Exit(1)
	}
	completed, err := s.Complete()
	if err != nil {
		fmt.Println("complete:", err)
		os.Exit(1)
	}
	if errs := completed.Validate(); len(errs) > 0 {
		for _, e := range errs {
			fmt.Println("validate:", e)
		}
		os.Exit(1)
	}
	fmt.Printf("ok: %d flags parse, complete and validate\n", len(args))
}
