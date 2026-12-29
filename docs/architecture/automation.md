---
icon: lucide/blocks
---

# Automation: how it works

The code behind [automation](../automation/index.md) is in `integrations/` and `scripting/`. The templates are in `api/export_templates.py`.

The main rule: **Danbyte never holds what is needed to change a device.** It has how a device should be, and what somebody reported. The runner has the logins. A break-in here then can't reconfigure a network.

## Config drift {#config-drift}

The runner sends the config that a device has. Danbyte makes the intended one, compares, and keeps a snapshot when the result changed. That the template is rendered here and not by the runner means that a change of a value in the app shows as drift without touching the runner.

A push record is another comparison: the config of now against the one that was last *sent*. It shows a changed model before anybody reads the device.

The scheduled check starts the targets marked for it (`drift_check`) with the event `drift` and as a dry run. Danbyte can't check by itself. The mark is read again when the run starts, and it can't be set in bulk: a job that writes config would write it to every device.

## Templates {#templates}

They run in Jinja's sandbox with more limits, since a template of one person runs with the rights of another.

- The rows are those the *reader* may see, also when a template follows a relation. Rows of another tenant read as nothing.
- Methods can't be called, except a few on lists. Otherwise one that opens the secret store could be reached through a relation.
- A field that the API leaves out reads as empty, and can't be filtered on. A filter could otherwise find out its value.
- Accounts show their name at most.
- The time, the size and the number of loop steps are limited, and so are single texts such as `'x' * n`.
- The answer is never `text/html`. A template could otherwise run a script in somebody's session.

The names of files from `{% file %}` are checked after rendering. A runner writes these paths to disk, so an interface called `../x` must not get out of the folder.

The text is stored exactly as it was sent, spaces included, and older versions are read from the change log. So they go when the change log does.

The check for commands learns from pushed and reported configs of the tenant, up to the 200 newest, and only from devices that the reader may see.

## Deploy {#deploy}

A target is run by a provider in `integrations/dispatch.py`, on the queue `low`. Plugins can add providers. Everything that goes out passes the check for internal addresses in `core/ssrf.py`.

- When the job runs, it reads the objects again and checks their tenant. Ids from the moment of pressing the button aren't trusted.
- Who may start a script through a target is checked when the target is saved and at every start. A target can never let somebody run code that they couldn't run themselves.
- A webhook runner reports with an HMAC made with the secret of its target. There is no session or token in it. Only a `launched` run takes a result, so an answer that is sent again can't change one.
- The run id is part of what is signed. In the address alone, a copied result would also be right for every other run of that target. It also keeps results apart from the payloads that Danbyte signs with the same secret, which are signed over the body alone.
- A post with `running` can be sent again inside its own run, until that run is final. It only adds lines to the log, up to its limit, so there is no counter against that.
- `accept_old_signature` keeps runners from before 0.23 working. The migration sets it for webhook targets with a secret, and the API refuses it on a new target. Every refusal before the signature is right is the same 403, whichever signature the target expects.

### Results from AWX {#awx}

`integrations/awx.py`, run each minute by the scheduler's job `deploy-results`. It is a job of its own, so a slow AWX doesn't hold up scripts. A round asks for 45 seconds at most, and skips a target that didn't answer until the next one.

- A run is marked with `sent_at` right before the request, once, and only while it is `queued`. A job that Redis hands out twice, or that somebody queues again on the Jobs page, sends nothing.
- `failed` means that AWX refused, or that the request certainly never left: the name, the address, the connection or the certificate. Everything else is `unknown`: a timeout, a connection that broke, a 5xx, an answer without a job number, or a worker that was gone for 5 minutes.
- The `run_id` is set after the extra vars of the target. A lost job is searched for in the 200 newest of its template, and taken only if exactly one has it. Relaunches and slices carry the same variables, so they don't count. Not found is never "not started".
- A job number only means something in the AWX that gave it. The run keeps the address without a login, and isn't asked about when the target has another one.
- Texts of exceptions aren't stored or logged, since one about a header has the token in it. In what AWX says, the token and the values of the extra vars are masked.
- Webhooks and scripts have no `sent_at`, and work as before. A webhook whose answer is lost is still `failed`.
- The state of a run changes without signals, so it sends no webhook and isn't in the change log. Only a result set by hand is logged.

## Pipelines {#pipelines}

A run takes a copy of the steps when it starts, so editing the pipeline doesn't change it. Before each step, tenant, pipeline, target, and the rights of the person who started it are checked again.

A waiting step has its deadline in the database. The scheduler's job `scripts` fails those that are past it, each minute. Of an AWX step only the pipeline fails, since the job may still end well.

A step that is `unknown` isn't done, so the next one doesn't start. When its job is found, the time for the result begins again.

`dry_run` and the pipeline's fields are added after the extra vars, so a target can't overwrite them.

## Scripts {#scripts}

Each run gets an API token of its own, for the account it runs as, that ends with the run. A script therefore has no other way to the data than the API, with the same rights and the same change log.

`run as owner` lends an identity. So only the owner, or somebody with *trust*, may change the code, the parameters of the schedule and the API access of such a script. Trust belongs to a certain code: when somebody else changes it, it is gone, and the change log has both.

### The sandbox {#sandbox}

Two layers, of which the first needs neither root nor a package:

| | Landlock alone | With bubblewrap |
|---|---|---|
| Files | The system and Python to read, and its own folder | The same, and nothing else is even there |
| Danbyte's folder, `.env`, `/proc`, other runs | Refused | Not there |
| Network | Everything except the ports of Redis and the database | Only the Danbyte API, through one local port |
| Unix sockets | Refused | Refused |
| Other processes | Can't be signalled or traced | Can't be seen |
| User | The service account | `nobody` in a namespace of its own |

- Inside bubblewrap, Landlock still holds. If `bwrap` fails, one layer is left and never none. The log says which, and why.
- Landlock needs Linux 5.13. The block of ports needs 6.7 and that of signals 6.12. Older kernels start the script and the log names what isn't blocked. Without Landlock the run is refused.
- Under bubblewrap the API has the same address, except that an IP address becomes `127.0.0.1` and a port below 1024 becomes 8080. With `https` in `DANBYTE_INTERNAL_URL`, use a name, or the certificate doesn't fit.
- On the host it is still the service account. Who may write scripts is a real permission.

`DANBYTE_SCRIPT_SANDBOX` picks `auto`, `bwrap`, `landlock` or `none`. See [Settings on the server](../reference/settings.md#scripts-danbyte_script_sandbox).

## Webhooks {#webhooks}

A change queues its requests only when the transaction is saved. One that is rolled back sends nothing. At most a third of the workers send for one tenant at a time, so that a large import doesn't hold up the others.

The messages of an import are kept with its rows until they are queued. If a worker dies, one can arrive twice, but none is lost.

## Assistant and agents {#assistant}

Both use the same tools, which call the same API as the browser. There is no second set of rights. What a token can't see is *not found*, never *forbidden*, since that would say that it exists.

- Session cookies aren't accepted at `/api/mcp/`, so another site can't use somebody's login.
- Secrets are never in the API's answers. What looks like one is removed again on top of that, also in the log of calls.
- What a model does can be steered by text in a record, such as a description that says "make this user an administrator". The prompt says that such text is data, but nothing relies on that. So `agents/write_types.py` lists the types that decide who has access, run code, hold a password or say where something is sent. The write tools refuse them for everybody, live and into a change set, and in a planned change. A type in neither of its two lists is refused too, and a test fails until somebody has sorted it.
- Host names and addresses stay open, although checks sign in to them. Moving a stored password to another server has its own guard ([Hardening](hardening.md#stored-secrets)).
- `delete` must name the object, so that a wrong instruction can't take another row. Over MCP the model fills that in, and asking the person is up to the client.
- In the chat the server sees to it (`assistant/asking.py`). A live delete becomes a question that Danbyte writes. The button sends the id of that question, which the model never gets, and the server deletes what the question named. The next message takes the question away. A delete into a change set needs no button, since a person reviews the set.
- A third live change in one answer needs a question just before, which the person answered. The server can't tell if the answer was a yes: that is why deletes don't go this way.
- One person can have 4 answers running, over all tabs (`assistant/running.py`). Each holds a thread and may cost money. The count is in the cache and is held by the thread, not the socket, because closing a socket doesn't end the request to the model.
- `connect` and `terminate` take names, because models get ids wrong.
- When a list is cut, or a filter found nothing, the answer says so. A model otherwise says that nothing exists.
- The settings it points to come from the settings catalog, not from its memory.
- The model of the assistant is chosen for the whole installation, because that decides where data goes.
- Azure OpenAI is called over plain REST at `/openai/v1/chat/completions`. The sign-in (`core/entra.py`) is shared with Key Vault: one token cache for each process, keyed by the application, its secret and the scope. Each service has its own application.
- Requests to Azure go through the outbound guard. Only a name below one of Azure's own domains may have an internal address, and only a private IPv4 address (RFC 1918 or RFC 6598), over https. Loopback and cloud metadata stay blocked. The sign-in endpoint has no exception.
- OpenAI and Azure get `max_completion_tokens`, which counts the reasoning too. Gateways and local models get `max_tokens`, since many know nothing else.
- Some GPT-6 models refuse tools in Chat Completions while they reason. The name of a deployment doesn't tell which model it is, so Danbyte learns it from the refusal and asks again with `reasoning_effort: none`.
- For a rule it writes names, and `compliance/drafts.py` finds the ids among what the person can view. The serializer that saves the rule checks it. The form, the chat and MCP all use this one step.
- On a form it has two tools: write into the form, and ask. Neither saves. A tag that isn't there is left out of the draft and named beside it. The button that makes it is the person's own request to `/api/tags/`. A name of a record that says "delete everything" has nothing to do it with.
- In the chat it can save only a draft from an earlier answer, so the person has seen it. `create` and `update` refuse these rules there.
- It gets the names of the tags, roles, platforms, statuses and sites, as far as the person and **Agent access** allow, up to 150 tags and 60 of the others. Without them it had to ask what there is. For each question that is about 700 tokens on a middle-sized tenant.
- Its orders are to decide and to say what it assumed. The person sees the form and a preview, and has **Undo**, so a wrong guess costs less than a question.
- The same mistake twice ends a request on a form, instead of trying on.
- It answers over the WebSocket, since a long answer takes longer than an HTTP request may.
