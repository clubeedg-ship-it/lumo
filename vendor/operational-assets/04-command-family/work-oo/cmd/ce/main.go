package main

import (
	"fmt"
	"os"

	"oo/ce"
	"oo/core"
)

func main() {
	env, err := core.NewEnv("ce")
	if err != nil {
		fmt.Fprintln(os.Stderr, "ce:", err)
		os.Exit(1)
	}
	// ce never carries an approver: S/D plans made by ce are approved with `oo plan apply` by a person.
	in := core.IO{In: os.Stdin, Out: os.Stdout, Err: os.Stderr, IsTTY: core.IsCharDevice(os.Stdout), InTTY: core.IsCharDevice(os.Stdin)}
	os.Exit(core.Main(ce.NewRegistry(), env, os.Args[1:], in))
}
