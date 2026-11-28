// flag_table writes kube-apiserver's command-line flags as JSON, each with the field of the options struct it's bound
// to (README.md here, "How flag_table.go maps flags to fields", with an example entry). Run from the kubernetes
// checkout (it imports k8s.io/kubernetes):
//
//	go run <this file> > flags.json
//
// Output: a JSON list, one object per flag. kind is the field's Go kind ("[]" before a slice's element kind). field, go_type and holder are empty for a flag
// bound to a package variable rather than to the options struct (e.g. the global flags: logging, version, help);
// its kind is then its pflag value's. holder is the struct type whose field the flag sets.
package main

import (
	"encoding/json"
	"os"
	"reflect"
	"sort"

	"github.com/spf13/pflag"
	"k8s.io/component-base/cli/globalflag"
	"k8s.io/component-base/logs"
	"k8s.io/component-base/version/verflag"
	"k8s.io/kubernetes/cmd/kube-apiserver/app/options"
)

type field struct {
	path, goType, holder string
	typ                  reflect.Type
}

type flag struct {
	Name       string `json:"name"`
	FlagSet    string `json:"flag_set"`
	Type       string `json:"type"`
	Default    string `json:"default"`
	Field      string `json:"field"`
	GoType     string `json:"go_type"`
	Kind       string `json:"kind"`
	Holder     string `json:"holder"`
	Deprecated bool   `json:"deprecated,omitempty"`
	Hidden     bool   `json:"hidden,omitempty"`
}

// kindName is t's kind, with "[]" before a slice's or array's element kind, e.g. "[]string"
func kindName(t reflect.Type) string {
	if t.Kind() == reflect.Slice || t.Kind() == reflect.Array {
		return "[]" + t.Elem().Kind().String()
	}
	return t.Kind().String()
}

func typeName(t reflect.Type) string {
	if t.Name() != "" && t.PkgPath() != "" {
		return t.PkgPath() + "." + t.Name()
	}
	return t.String()
}

// fields records the address of every field reachable from root (a pointer to a struct), through pointers, with its
// path from the root (the first path to reach a pointer: the walk is breadth-first). Several fields share an address
// when a struct's first field is itself a struct (outermost first).
func fields(root reflect.Value) map[uintptr][]field {
	out := map[uintptr][]field{}
	type item struct {
		v    reflect.Value
		path string
	}
	seen := map[uintptr]bool{}
	queue := []item{{root, ""}}
	for len(queue) > 0 {
		it := queue[0]
		queue = queue[1:]
		v := it.v
		for v.Kind() == reflect.Pointer {
			if v.IsNil() || seen[v.Pointer()] {
				v = reflect.Value{}
				break
			}
			seen[v.Pointer()] = true
			v = v.Elem()
		}
		if !v.IsValid() || v.Kind() != reflect.Struct {
			continue
		}
		t := v.Type()
		for i := range t.NumField() {
			f := v.Field(i)
			path := t.Field(i).Name
			if it.path != "" {
				path = it.path + "." + path
			}
			if f.CanAddr() {
				addr := f.Addr().Pointer()
				out[addr] = append(out[addr], field{path, typeName(f.Type()), typeName(t), f.Type()})
			}
			queue = append(queue, item{f, path})
		}
	}
	return out
}

// pick chooses among the fields at a pointer's address: the one of the pointer's element type (a field whose type is
// itself the flag value, e.g. utilnet.PortRange), else of its kind (pflag's int64Value for an int64 field), else
// the innermost
func pick(fs []field, elem reflect.Type) field {
	for _, f := range fs {
		if f.typ == elem {
			return f
		}
	}
	for i := len(fs) - 1; i >= 0; i-- {
		if fs[i].typ.Kind() == elem.Kind() {
			return fs[i]
		}
	}
	return fs[len(fs)-1]
}

// target finds the field a flag value sets: at the value's own address, or at that of a pointer field of the value
// (a wrapper struct such as cliflag.NamedCertKeyArray or ConfigurationMap)
func target(val pflag.Value, byAddr map[uintptr][]field) (field, bool) {
	v := reflect.ValueOf(val)
	if v.Kind() != reflect.Pointer {
		return field{}, false
	}
	if fs, ok := byAddr[v.Pointer()]; ok {
		return pick(fs, v.Type().Elem()), true
	}
	e := v.Elem()
	if e.Kind() == reflect.Struct {
		for i := range e.NumField() {
			if ef := e.Field(i); ef.Kind() == reflect.Pointer && !ef.IsNil() {
				if fs, ok := byAddr[ef.Pointer()]; ok {
					return pick(fs, ef.Type().Elem()), true
				}
			}
		}
	}
	return field{}, false
}

func main() {
	s := options.NewServerRunOptions()
	// As NewAPIServerCommand registers them
	fss := s.Flags()
	verflag.AddFlags(fss.FlagSet("global"))
	globalflag.AddGlobalFlags(fss.FlagSet("global"), "kube-apiserver", logs.SkipLoggingConfigurationFlags())
	options.AddCustomGlobalFlags(fss.FlagSet("generic"))

	byAddr := fields(reflect.ValueOf(s))
	var out []flag
	for _, name := range fss.Order {
		fss.FlagSets[name].VisitAll(func(f *pflag.Flag) {
			fl := flag{Name: f.Name, FlagSet: name, Type: f.Value.Type(), Default: f.DefValue,
				Deprecated: f.Deprecated != "", Hidden: f.Hidden}
			if fd, ok := target(f.Value, byAddr); ok {
				fl.Field, fl.GoType, fl.Holder, fl.Kind = fd.path, fd.goType, fd.holder, kindName(fd.typ)
			} else if t := reflect.TypeOf(f.Value); t.Kind() == reflect.Pointer {
				fl.Kind = kindName(t.Elem()) // (bound to a package variable: the value's own type)
			}
			out = append(out, fl)
		})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	enc := json.NewEncoder(os.Stdout)
	enc.SetIndent("", "  ")
	if err := enc.Encode(out); err != nil {
		panic(err)
	}
}
