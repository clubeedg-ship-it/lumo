package core

import (
	"bufio"
	"fmt"
	"os"
	"strings"
)

// Registries lets `oo plan apply` find the command set of the binary that made a plan.
var Registries = map[string]func() *Registry{}

// TTYApprover asks a person on the controlling terminal. It opens /dev/tty, so a process without a
// terminal (an agent's subprocess, a pipe, cron) cannot approve anything.
type TTYApprover struct{}

func (TTYApprover) Name() string { return "tty" }

func (TTYApprover) Approve(prompt string) (bool, error) {
	tty, err := os.OpenFile("/dev/tty", os.O_RDWR, 0)
	if err != nil {
		return false, err
	}
	defer tty.Close()
	fmt.Fprint(tty, prompt+"\nType 'yes' to approve: ")
	ans, _ := bufio.NewReader(tty).ReadString('\n')
	return strings.TrimSpace(strings.ToLower(ans)) == "yes", nil
}

// NewApprover returns the approver for this process, or nil when no person can be asked.
// A Telegram approver would be returned here when config approval.telegram is set; it does not exist yet.
func NewApprover() Approver {
	if f, err := os.OpenFile("/dev/tty", os.O_RDWR, 0); err == nil {
		f.Close()
		if IsCharDevice(os.Stdin) {
			return TTYApprover{}
		}
	}
	return nil
}

// Recheck recomputes the precondition hash of the command line stored in a plan.
func Recheck(env *Env, reg *Registry, argv []string) (string, *Err) {
	_, rest, perr := splitGlobals(reg.Bin, argv)
	if perr != nil {
		return "", perr
	}
	n := 0
	for n < len(rest) && !strings.HasPrefix(rest[n], "-") {
		n++
	}
	cmd, used := reg.Find(rest[:n])
	if cmd == nil {
		return "", NotFound("plan refers to a command this binary does not have")
	}
	pre, _, _ := splitGlobals(reg.Bin, argv)
	ctx, e := ParseArgs(reg.Bin, cmd, append(append([]string{}, rest[used:]...), pre...))
	if e != nil {
		return "", e
	}
	ctx.Env, ctx.Reg = env, reg
	if cmd.Precond == nil {
		return Sha("none"), nil
	}
	p, err := cmd.Precond(ctx)
	if err != nil {
		if ee, ok := err.(*Err); ok {
			return "", ee
		}
		return "", E("FAILED", err.Error(), "")
	}
	return Sha(p), nil
}
