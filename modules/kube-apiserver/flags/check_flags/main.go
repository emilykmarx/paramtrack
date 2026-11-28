// check_flags checks a flags root config (paramtrack's flagkeys.py: a JSON object, flag name => value or list) as
// kube-apiserver checks its flags at start, without serving: it parses them with the real FlagSet (as
// NewAPIServerCommand registers it), then completes and validates the options (options.ServerRunOptions' Complete
// and Validate). Run from the kubernetes checkout:
//
//	go run <this dir> <config.json> [<kind's flags, one per line>]
//
// The second file is the flags the config is added to (kind's manifest's command), so the check sees the whole
// command line. Exits 1 with the errors if the flags don't parse, complete or validate.
package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"sort"
	"strings"

	"github.com/spf13/pflag"
	"k8s.io/component-base/cli/globalflag"
	"k8s.io/component-base/logs"
	utilversion "k8s.io/apiserver/pkg/util/version"
	utilfeature "k8s.io/apiserver/pkg/util/feature"
	"k8s.io/component-base/version/verflag"
	"k8s.io/kubernetes/cmd/kube-apiserver/app/options"
)

func args(config string) []string {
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

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: check_flags <config.json> [<base flags file>]")
		os.Exit(2)
	}
	cmdline := args(os.Args[1])
	if len(os.Args) > 2 {
		f, err := os.Open(os.Args[2])
		if err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(2)
		}
		set := map[string]bool{}
		for _, a := range cmdline {
			set[strings.SplitN(a, "=", 2)[0]] = true
		}
		var base []string
		s := bufio.NewScanner(f)
		for s.Scan() {
			if a := strings.TrimSpace(s.Text()); a != "" && !set[strings.SplitN(a, "=", 2)[0]] {
				base = append(base, a)
			}
		}
		cmdline = append(base, cmdline...)
	}
	_, featureGate := utilversion.DefaultComponentGlobalsRegistry.ComponentGlobalsOrRegister(
		utilversion.DefaultKubeComponent, utilversion.DefaultBuildEffectiveVersion(), utilfeature.DefaultMutableFeatureGate)
	_ = featureGate
	s := options.NewServerRunOptions()
	fss := s.Flags()
	verflag.AddFlags(fss.FlagSet("global"))
	globalflag.AddGlobalFlags(fss.FlagSet("global"), "kube-apiserver", logs.SkipLoggingConfigurationFlags())
	options.AddCustomGlobalFlags(fss.FlagSet("generic"))
	fs := pflag.NewFlagSet("kube-apiserver", pflag.ContinueOnError)
	for _, f := range fss.FlagSets {
		fs.AddFlagSet(f)
	}
	if err := fs.Parse(cmdline); err != nil {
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
	fmt.Printf("ok: %d flags parse, complete and validate\n", len(cmdline))
}
