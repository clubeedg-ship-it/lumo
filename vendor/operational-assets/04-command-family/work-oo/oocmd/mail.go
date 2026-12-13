package oocmd

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"oo/core"
)

type MailMsg struct {
	ID      string `json:"id"` // account/folder/uid
	Account string `json:"account"`
	Folder  string `json:"folder"`
	UID     string `json:"uid"`
	Date    string `json:"date"`
	From    string `json:"from"`
	To      string `json:"to"`
	Subject string `json:"subject"`
	Seen    bool   `json:"seen"`
}

func MailAccounts(c *core.Ctx) ([]string, *core.Err) {
	mg, e := tool(c, "mailgate")
	if e != nil {
		return nil, e
	}
	r := run(c, mg, []string{"accounts"}, timeout(c, 40*time.Second))
	if r.TimedOut || r.Exit != 0 {
		return nil, failFrom("mailgate accounts", r)
	}
	var out []string
	if err := json.Unmarshal(r.Stdout, &out); err != nil {
		return nil, core.E("FAILED", "mailgate accounts: unexpected output", "run `mailgate accounts` by hand")
	}
	return out, nil
}

func parseMsgs(b []byte, account string) ([]MailMsg, *core.Err) {
	var raw []struct {
		Account, Folder, UID, Date, From, To, Subject string
		Seen                                          bool
	}
	if err := json.Unmarshal(b, &raw); err != nil {
		var errObj struct{ Error string }
		if json.Unmarshal(b, &errObj) == nil && errObj.Error != "" {
			return nil, core.E("FAILED", "mailgate: "+errObj.Error, "")
		}
		return nil, core.E("FAILED", "mailgate returned unexpected output", "")
	}
	out := []MailMsg{}
	for _, m := range raw {
		acc := firstNonEmpty(m.Account, account)
		out = append(out, MailMsg{ID: acc + "/" + m.Folder + "/" + m.UID, Account: acc, Folder: m.Folder, UID: m.UID, Date: m.Date, From: m.From, To: m.To, Subject: m.Subject, Seen: m.Seen})
	}
	return out, nil
}

func sinceArg(d time.Duration) string {
	days := int(d.Hours()/24 + 0.999)
	if days < 1 {
		days = 1
	}
	return strconv.Itoa(days)
}

// MailSearch wraps `mailgate search`. Empty account = all accounts.
func MailSearch(c *core.Ctx, account, from, text, subject string, since time.Duration, limit int) ([]MailMsg, *core.Err) {
	mg, e := tool(c, "mailgate")
	if e != nil {
		return nil, e
	}
	args := []string{"search", "--limit", strconv.Itoa(limit)}
	if account != "" && account != "all" {
		args = append(args, "--account", account)
	}
	if from != "" {
		args = append(args, "--from", from)
	}
	if text != "" {
		args = append(args, "--text", text)
	}
	if subject != "" {
		args = append(args, "--subject", subject)
	}
	if since > 0 {
		args = append(args, "--since", sinceArg(since))
	}
	r := run(c, mg, args, timeout(c, 90*time.Second))
	if r.TimedOut {
		return nil, core.E("TIMEOUT", "mailgate search timed out", "narrow the query with --account or --since")
	}
	if r.Exit != 0 {
		return nil, failFrom("mailgate search", r)
	}
	return parseMsgs(r.Stdout, account)
}

func parseMailID(id string) (acc, folder, uid string, err *core.Err) {
	p := strings.Split(id, "/")
	switch len(p) {
	case 3:
		return p[0], p[1], p[2], nil
	case 2:
		return p[0], "inbox", p[1], nil
	}
	return "", "", "", core.Usage("mail id must be account/folder/uid (as printed by oo mail search)")
}

type MailSearchOut struct {
	Query    string    `json:"query"`
	Messages []MailMsg `json:"messages"`
	Count    int       `json:"count"`
}

type InboxOut struct {
	Mail     []MailMsg `json:"mail"`
	Count    int       `json:"count"`
	Accounts []string  `json:"accounts"`
	WhatsApp WAStatus  `json:"whatsapp"`
}
type WAStatus struct {
	Available bool   `json:"available"`
	Reason    string `json:"reason,omitempty"`
	Fix       string `json:"fix,omitempty"`
}

type AttInfo struct {
	Index      int    `json:"index"`
	Name       string `json:"filename,omitempty"`
	Size       any    `json:"size,omitempty"`
	Handle     string `json:"handle,omitempty"`
	TextHandle string `json:"text_handle,omitempty"`
	Error      string `json:"error,omitempty"`
}

type MailReadOut struct {
	ID          string    `json:"id"`
	From        string    `json:"from"`
	To          string    `json:"to"`
	Subject     string    `json:"subject"`
	Date        string    `json:"date"`
	MessageID   string    `json:"message_id"`
	Body        string    `json:"body"`
	BodyHandle  string    `json:"body_handle"`
	Attachments []AttInfo `json:"attachments"`
	Thread      []MailMsg `json:"thread,omitempty"`
}

var rePrefix = regexp.MustCompile(`(?i)^\s*((re|fwd?|aw|antw)\s*:\s*)+`)

func MailRead(c *core.Ctx, id string, thread, attachments bool) (*MailReadOut, *core.Err) {
	acc, folder, uid, e := parseMailID(id)
	if e != nil {
		return nil, e
	}
	mg, e := tool(c, "mailgate")
	if e != nil {
		return nil, e
	}
	r := run(c, mg, []string{"read", "--account", acc, "--folder", folder, uid}, timeout(c, 60*time.Second))
	if r.TimedOut {
		return nil, core.E("TIMEOUT", "mailgate read timed out", "retry")
	}
	if r.Exit != 0 {
		if strings.Contains(string(r.Stdout), "not found") {
			return nil, core.NotFound("mail %s not found", id)
		}
		return nil, failFrom("mailgate read", r)
	}
	var m struct {
		From, To, Subject, Date, Body string
		MessageID                     string `json:"message_id"`
		Attachments                   []map[string]any
		Error                         string
	}
	if err := json.Unmarshal(r.Stdout, &m); err != nil {
		return nil, core.E("FAILED", "mailgate read: unexpected output", "")
	}
	if m.Error != "" {
		if strings.Contains(m.Error, "not found") {
			return nil, core.NotFound("mail %s not found", id)
		}
		return nil, core.E("FAILED", "mailgate: "+m.Error, "")
	}
	out := &MailReadOut{ID: id, From: m.From, To: m.To, Subject: m.Subject, Date: m.Date, MessageID: m.MessageID, Body: m.Body, BodyHandle: putHandle(c, []byte(m.Body)), Attachments: []AttInfo{}}
	for i, a := range m.Attachments {
		ai := AttInfo{Index: i, Name: str(a, "filename"), Size: a["size"]}
		if attachments {
			dir := filepath.Join(c.Env.StateDir, "mail-attachments", acc, uid)
			ar := run(c, mg, []string{"attachment", "--account", acc, "--folder", folder, "--out", dir, uid, strconv.Itoa(i)}, timeout(c, 90*time.Second))
			var saved struct {
				SavedTo  string `json:"saved_to"`
				TextFile string `json:"text_file"`
			}
			if ar.Exit != 0 || json.Unmarshal(ar.Stdout, &saved) != nil || saved.SavedTo == "" {
				ai.Error = "could not fetch attachment"
			} else {
				if b, err := os.ReadFile(saved.SavedTo); err == nil {
					ai.Handle = putHandle(c, b)
				}
				if saved.TextFile != "" {
					if b, err := os.ReadFile(saved.TextFile); err == nil {
						ai.TextHandle = putHandle(c, b)
					}
				}
			}
		}
		out.Attachments = append(out.Attachments, ai)
	}
	if thread {
		subj := strings.TrimSpace(rePrefix.ReplaceAllString(m.Subject, ""))
		msgs, e := MailSearch(c, acc, "", "", subj, 365*24*time.Hour, 50)
		if e == nil {
			out.Thread = msgs
		}
	}
	return out, nil
}

// ---- drafts ----

type Draft struct {
	ID        string   `json:"id"`
	Created   string   `json:"created"`
	Account   string   `json:"account"`
	To        string   `json:"to,omitempty"`
	Subject   string   `json:"subject,omitempty"`
	ReplyTo   string   `json:"reply_to,omitempty"` // account/folder/uid
	BodyFile  string   `json:"body_file"`
	BodySHA   string   `json:"body_sha"`
	Attach    []string `json:"attach"`
	AttachSHA []string `json:"attach_sha"`
	Sent      string   `json:"queued_as,omitempty"`
}

func draftDir(e *core.Env) string {
	d := filepath.Join(e.StateDir, "drafts")
	_ = os.MkdirAll(d, 0o700)
	return d
}

func SaveDraft(e *core.Env, d *Draft) error {
	b, _ := json.MarshalIndent(d, "", " ")
	return os.WriteFile(filepath.Join(draftDir(e), d.ID+".json"), b, 0o600)
}

var draftRe = regexp.MustCompile(`^draft-[0-9a-f]{6,16}$`)

func LoadDraft(e *core.Env, id string) (*Draft, *core.Err) {
	if !draftRe.MatchString(id) {
		return nil, core.Usage("draft id looks like draft-1a2b3c4d5e")
	}
	b, err := os.ReadFile(filepath.Join(draftDir(e), id+".json"))
	if err != nil {
		return nil, core.NotFound("no draft %s", id)
	}
	var d Draft
	if json.Unmarshal(b, &d) != nil {
		return nil, core.E("IO", "corrupt draft", "")
	}
	return &d, nil
}

func (d *Draft) State() string {
	h := sha256.New()
	fmt.Fprint(h, d.ID, d.To, d.Subject, d.ReplyTo, d.Account, core.FileSHA(d.BodyFile))
	for _, a := range d.Attach {
		fmt.Fprint(h, a, core.FileSHA(a))
	}
	return hex.EncodeToString(h.Sum(nil))
}

// NewDraft freezes a body into a stored draft.
func NewDraft(e *core.Env, account, to, subject, replyTo string, body []byte, attach []string) (*Draft, *core.Err) {
	d := &Draft{Created: e.Now().UTC().Format(time.RFC3339), Account: account, To: to, Subject: subject, ReplyTo: replyTo}
	sum := sha256.Sum256(body)
	d.BodySHA = hex.EncodeToString(sum[:])
	d.ID = "draft-" + d.BodySHA[:6] + fmt.Sprintf("%04x", time.Now().UnixNano()&0xffff)
	d.BodyFile = filepath.Join(draftDir(e), d.ID+".body.txt")
	if err := os.WriteFile(d.BodyFile, body, 0o600); err != nil {
		return nil, core.E("IO", err.Error(), "")
	}
	for _, a := range attach {
		ap := e.Expand(a)
		st, err := os.Stat(ap)
		if err != nil || st.IsDir() {
			return nil, core.NotFound("attachment %s not found", a)
		}
		d.Attach = append(d.Attach, ap)
		d.AttachSHA = append(d.AttachSHA, core.FileSHA(ap))
	}
	if err := SaveDraft(e, d); err != nil {
		return nil, core.E("IO", err.Error(), "")
	}
	return d, nil
}

// QueueMail hands a draft to mailgate, which queues it for Telegram approval. It never delivers by itself.
func QueueMail(c *core.Ctx, d *Draft) (string, *core.Err) {
	mg, e := tool(c, "mailgate")
	if e != nil {
		return "", e
	}
	var args []string
	if d.ReplyTo != "" {
		acc, folder, uid, e := parseMailID(d.ReplyTo)
		if e != nil {
			return "", e
		}
		args = []string{"reply", "--account", acc, "--folder", folder, uid}
		if d.To != "" {
			args = append(args, "--to", d.To)
		}
	} else {
		args = []string{"send", "--account", d.Account, "--to", d.To, "--subject", d.Subject}
	}
	args = append(args, "--body-file", d.BodyFile)
	for _, a := range d.Attach {
		args = append(args, "--attach", a)
	}
	r := run(c, mg, args, timeout(c, 90*time.Second))
	if r.TimedOut {
		return "", core.E("TIMEOUT", "mailgate send timed out; check `mailgate status` before retrying (it may have queued)", "")
	}
	if r.Exit != 0 {
		return "", failFrom("mailgate "+args[0], r)
	}
	var q struct {
		ID, Status, Error string
		QueueID           string `json:"queue_id"`
	}
	_ = json.Unmarshal(r.Stdout, &q)
	if q.Error != "" {
		return "", core.E("FAILED", "mailgate: "+q.Error, "")
	}
	id := firstNonEmpty(q.ID, q.QueueID)
	if id == "" {
		id = "(see mailgate status)"
	}
	return strings.TrimSpace(id + " " + q.Status), nil
}

type MailDraftOut struct {
	Draft   string   `json:"draft"`
	Account string   `json:"account"`
	To      string   `json:"to"`
	Subject string   `json:"subject"`
	Body    string   `json:"body_preview"`
	Attach  []string `json:"attachments"`
	Next    string   `json:"send_with"`
}

type MailSendOut struct {
	Draft  string `json:"draft"`
	Queued string `json:"queued"`
	Note   string `json:"note"`
}

type WAOut struct {
	Available bool `json:"available"`
}

func waCmd(verb, summary string, args []core.ArgSpec, flags []core.FlagSpec) *core.Cmd {
	return &core.Cmd{
		Path: []string{"wa", verb}, Tier: core.R, Summary: summary, Args: args, Flags: flags, Needs: []string{"wa"}, Out: WAOut{},
		Run: func(c *core.Ctx) (any, error) {
			// `wa` is not installed here, so its interface cannot be read with --help.
			// Wrapping it blind would mean guessing, so even when it is installed this stays unbuilt.
			return nil, core.NotImplemented("wa "+verb, "run `wa --help` on a host that has it, then wire the verified interface into oo")
		},
	}
}

func mailCmds() []*core.Cmd {
	return []*core.Cmd{
		{
			Path: []string{"inbox"}, Tier: core.R, Summary: "Mail (all accounts) and WhatsApp merged; WhatsApp reports its dependency state", Needs: []string{"mailgate"},
			Flags: []core.FlagSpec{
				{Name: "since", Type: "duration", Desc: "e.g. 1d", Default: "1d"},
				{Name: "unread", Type: "bool"},
				{Name: "account", Type: "string", Desc: "account or all", Default: "all"},
			},
			Out: InboxOut{},
			Run: func(c *core.Ctx) (any, error) {
				accs, e := MailAccounts(c)
				if e != nil {
					return nil, e
				}
				if a := c.Str("account"); a != "all" {
					accs = []string{a}
				}
				mg, _ := tool(c, "mailgate")
				out := InboxOut{Mail: []MailMsg{}, Accounts: accs}
				for _, a := range accs {
					args := []string{"inbox", "--account", a, "--limit", "50", "--since", sinceArg(c.Dur("since"))}
					if c.Bool("unread") {
						args = append(args, "--unread")
					}
					r := run(c, mg, args, timeout(c, 60*time.Second))
					if r.Exit != 0 {
						return nil, failFrom("mailgate inbox "+a, r)
					}
					ms, e := parseMsgs(r.Stdout, a)
					if e != nil {
						return nil, e
					}
					out.Mail = append(out.Mail, ms...)
				}
				out.Count = len(out.Mail)
				if _, ok := c.Env.Tool("wa"); ok {
					out.WhatsApp = WAStatus{Reason: "wa is installed but its interface is not wired into oo", Fix: "see `oo wa search`"}
				} else {
					d := core.CheckDep(c.Env, "wa")
					out.WhatsApp = WAStatus{Reason: "wa is not available on this host", Fix: d.Fix}
				}
				return out, nil
			},
		},
		{
			Path: []string{"mail", "search"}, Tier: core.R, Summary: "Search mail across accounts", Needs: []string{"mailgate"},
			Args:  []core.ArgSpec{{Name: "query", Type: "string", Required: true, Desc: "full-text query"}},
			Flags: []core.FlagSpec{{Name: "account", Type: "string"}, {Name: "from", Type: "string"}, {Name: "since", Type: "duration", Desc: "e.g. 30d"}},
			Out:   MailSearchOut{},
			Run: func(c *core.Ctx) (any, error) {
				ms, e := MailSearch(c, c.Str("account"), c.Str("from"), c.Arg(0), "", c.Dur("since"), 100)
				if e != nil {
					return nil, e
				}
				return MailSearchOut{Query: c.Arg(0), Messages: ms, Count: len(ms)}, nil
			},
			Next: func(c *core.Ctx, d any) []string {
				if o := d.(MailSearchOut); len(o.Messages) > 0 {
					return []string{"oo mail read " + o.Messages[0].ID}
				}
				return nil
			},
		},
		{
			Path: []string{"mail", "read"}, Tier: core.R, Summary: "Read one message (id as printed by search); attachments become handles", Needs: []string{"mailgate"},
			Args:  []core.ArgSpec{{Name: "id", Type: "string", Required: true, Desc: "account/folder/uid"}},
			Flags: []core.FlagSpec{{Name: "thread", Type: "bool", Desc: "also list messages with the same subject"}, {Name: "attachments", Type: "bool", Desc: "fetch attachments into handles"}},
			Out:   MailReadOut{},
			Run: func(c *core.Ctx) (any, error) {
				o, e := MailRead(c, c.Arg(0), c.Bool("thread"), c.Bool("attachments"))
				if e != nil {
					return nil, e
				}
				return o, nil
			},
		},
		{
			Path: []string{"mail", "draft"}, Tier: core.W, Summary: "Create a local draft (reply to a message or a new mail); nothing is sent", Needs: []string{"mailgate"},
			Flags: []core.FlagSpec{
				{Name: "reply", Type: "string", Desc: "message id to answer"},
				{Name: "to", Type: "string", Desc: "recipient address"},
				{Name: "account", Type: "string", Desc: "sending account (required with --to)"},
				{Name: "subject", Type: "string"},
				{Name: "body", Type: "path", Desc: "file or h: handle with the body"},
				{Name: "attach", Type: "path", Repeat: true, Desc: "file to attach (repeatable)"},
			},
			Out: MailDraftOut{},
			Preview: func(c *core.Ctx) (any, error) {
				return map[string]any{"reply": c.Str("reply"), "to": c.Str("to"), "body": c.Str("body"), "attach": c.List("attach")}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				if (c.Str("reply") == "") == (c.Str("to") == "") {
					return nil, core.Usage("give exactly one of --reply ID or --to ADDR")
				}
				if c.Str("body") == "" {
					return nil, core.Usage("--body FILE|h: is required")
				}
				body, e := c.Env.ReadArg(c.Str("body"))
				if e != nil {
					return nil, e
				}
				account := c.Str("account")
				if r := c.Str("reply"); r != "" {
					acc, _, _, e := parseMailID(r)
					if e != nil {
						return nil, e
					}
					account = acc
				} else if account == "" || c.Str("subject") == "" {
					return nil, core.Usage("a new mail needs --account and --subject")
				}
				d, e := NewDraft(c.Env, account, c.Str("to"), c.Str("subject"), c.Str("reply"), body, c.List("attach"))
				if e != nil {
					return nil, e
				}
				return MailDraftOut{Draft: d.ID, Account: d.Account, To: d.To, Subject: d.Subject, Body: truncRunes(string(body), 300), Attach: append([]string{}, d.Attach...), Next: "oo mail send " + d.ID + " --dry-run"}, nil
			},
			Next: func(c *core.Ctx, d any) []string { return []string{d.(MailDraftOut).Next} },
		},
		{
			Path: []string{"mail", "send"}, Tier: core.S, Summary: "Send a draft: needs a person's approval, then mailgate queues it for its own Telegram approval", Needs: []string{"mailgate"},
			Args: []core.ArgSpec{{Name: "draft-id", Type: "string", Required: true}}, Out: MailSendOut{},
			Precond: func(c *core.Ctx) (string, error) {
				d, e := LoadDraft(c.Env, c.Arg(0))
				if e != nil {
					return "", e
				}
				return d.State(), nil
			},
			Preview: func(c *core.Ctx) (any, error) {
				d, e := LoadDraft(c.Env, c.Arg(0))
				if e != nil {
					return nil, e
				}
				b, _ := os.ReadFile(d.BodyFile)
				return map[string]any{"account": d.Account, "to": d.To, "reply_to": d.ReplyTo, "subject": d.Subject, "body": truncRunes(string(b), 1500), "attachments": d.Attach, "attachment_sha": d.AttachSHA}, nil
			},
			Run: func(c *core.Ctx) (any, error) {
				d, e := LoadDraft(c.Env, c.Arg(0))
				if e != nil {
					return nil, e
				}
				if d.Sent != "" {
					return nil, core.E("REFUSED", "draft "+d.ID+" was already queued as "+d.Sent, "create a new draft")
				}
				q, e := QueueMail(c, d)
				if e != nil {
					return nil, e
				}
				d.Sent = q
				_ = SaveDraft(c.Env, d)
				return MailSendOut{Draft: d.ID, Queued: q, Note: "queued in mailgate; it is delivered only after mailgate's own Telegram approval"}, nil
			},
		},
		waCmd("search", "Search WhatsApp messages (needs the `wa` tool)", []core.ArgSpec{{Name: "query", Type: "string", Required: true}}, []core.FlagSpec{{Name: "chat", Type: "string"}}),
		waCmd("read", "Read a WhatsApp chat (needs the `wa` tool)", []core.ArgSpec{{Name: "chat", Type: "string", Required: true}}, []core.FlagSpec{{Name: "since", Type: "duration"}}),
	}
}
