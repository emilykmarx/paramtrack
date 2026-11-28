//go:build ignore

// Shared by the flag programs (README.md here): a module's flag sets, which its newOptions returns.
package main

import "github.com/spf13/pflag"

// namedSet is one of a module's flag sets, by the name its help groups it under (e.g. kube-apiserver's "etcd")
type namedSet struct {
	name string
	fs   *pflag.FlagSet
}
