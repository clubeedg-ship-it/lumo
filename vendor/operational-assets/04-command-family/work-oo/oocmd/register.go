package oocmd

import (
	"path/filepath"

	"oo/core"
)

// Commands is every `oo` command.
func Commands() []*core.Cmd {
	var all []*core.Cmd
	all = append(all, nowCmd(), statusCmd(), peekCmd(), pickCmd(), waitCmd(), histCmd(), shotCmd())
	all = append(all, pyCmds()...)
	all = append(all, checkCmd())
	all = append(all, svcCmds()...)
	all = append(all, hostCmds()...)
	all = append(all, repoCmds()...)
	all = append(all, hermesCmds()...)
	all = append(all, publishCmds()...)
	all = append(all, mailCmds()...)
	all = append(all, snapCmds()...)
	all = append(all, planCmds()...)
	all = append(all, logCmd(), auditCmd())
	return all
}

// NewRegistry builds the oo registry including the shared introspection commands.
func NewRegistry() *core.Registry {
	r := &core.Registry{Bin: "oo"}
	r.Add(Commands()...)
	r.Add(core.IntroCmds()...)
	return r
}

var _ = filepath.Join
