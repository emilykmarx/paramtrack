//go:build ignore

// kube-apiserver's part of the flag table and flag check programs (paramtrack's flags/README.md): the options and
// flag sets, built and registered as cmd/kube-apiserver's NewAPIServerCommand does.
package main

import (
	"k8s.io/component-base/cli/globalflag"
	"k8s.io/component-base/logs"
	"k8s.io/component-base/version/verflag"
	"k8s.io/kubernetes/cmd/kube-apiserver/app/options"
)

func newOptions() (*options.ServerRunOptions, []namedSet) {
	s := options.NewServerRunOptions()
	fss := s.Flags()
	verflag.AddFlags(fss.FlagSet("global"))
	globalflag.AddGlobalFlags(fss.FlagSet("global"), "kube-apiserver", logs.SkipLoggingConfigurationFlags())
	options.AddCustomGlobalFlags(fss.FlagSet("generic"))
	var sets []namedSet
	for _, name := range fss.Order {
		sets = append(sets, namedSet{name, fss.FlagSets[name]})
	}
	return s, sets
}
