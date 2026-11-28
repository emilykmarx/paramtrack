//go:build ignore

// kube-apiserver's flag table program: with paramtrack's flags/table.go and options.go (flagkeys.write_table runs them)
package main

func main() {
	s, sets := newOptions()
	writeTable(s, sets)
}
