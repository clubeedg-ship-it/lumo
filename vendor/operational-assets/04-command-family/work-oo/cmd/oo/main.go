package main

import (
	"fmt"
	"os"

	"oo/ce"
	"oo/core"
	"oo/oocmd"
)

func main() {
	core.Registries["oo"] = oocmd.NewRegistry
	core.Registries["ce"] = ce.NewRegistry
	env, err := core.NewEnv("oo")
	if err != nil {
		fmt.Fprintln(os.Stderr, "oo:", err)
		os.Exit(1)
	}
	env.Approver = core.NewApprover()
	in := core.IO{In: os.Stdin, Out: os.Stdout, Err: os.Stderr, IsTTY: core.IsCharDevice(os.Stdout), InTTY: core.IsCharDevice(os.Stdin)}
	os.Exit(core.Main(oocmd.NewRegistry(), env, os.Args[1:], in))
}
