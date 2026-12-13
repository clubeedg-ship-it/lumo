// Package ce declares the Cutting Edge command set.
package ce

import "oo/core"

// Commands is every `ce` command.
func Commands() []*core.Cmd {
	var all []*core.Cmd
	all = append(all, projectCmds()...)
	all = append(all, modelCmds()...)
	all = append(all, viewCmds()...)
	all = append(all, pageCmds()...)
	all = append(all, drawingCmds()...)
	all = append(all, costCmds()...)
	all = append(all, offerCmds()...)
	all = append(all, sourceCmds()...)
	all = append(all, quoteCmds()...)
	all = append(all, rfqCmds()...)
	all = append(all, mailCmds()...)
	return all
}

// NewRegistry builds the ce registry including the shared introspection commands.
func NewRegistry() *core.Registry {
	r := &core.Registry{Bin: "ce"}
	r.Add(Commands()...)
	r.Add(core.IntroCmds()...)
	return r
}
