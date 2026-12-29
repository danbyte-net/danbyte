---
icon: lucide/play
---

# Deploy with your own runner

Danbyte can start a job in AWX, call a webhook or run a [script](scripts.md) for a device. That job then changes the device, with logins that only it has.

## Connect a runner {#how-the-runner-actually-runs}

1. Open **Integrations → Automation targets** and press **Guided setup**.
2. Pick the kind, and fill in the address and its token or secret.
3. Press **Test**.

| Kind | What Danbyte does |
|---|---|
| **Ansible AWX / AAP** | Starts a job template, with the devices as extra variables. You need its number |
| **Generic webhook** | Sends the devices to your address, signed with your secret |
| **Danbyte script** | Runs one of your [scripts](scripts.md#as-a-deploy-target) {: #danbyte-scripts-as-deploy-targets } |

An internal address must be [allowed first](external-sync.md#turning-it-on). The token is never shown again.

**Extra vars (JSON)** go along each time. **Auto-deploy on change** starts it when a device is saved. **Use for scheduled drift checks** is only for jobs that check and never change a device, see [Config drift](iac-runner.md#scheduled-drift-checks).

## Deploy {#deploy-runs-retries-and-remediate}

Open the device, its **Config** tab, and press **Deploy**. Choose one target or a [pipeline](deploy-pipelines.md). With **Dry run**, the runner is asked to only report. Your runner must know what to do with that. For several devices, tick them in the list.

**Integrations → Deploy runs** has them all. Open one to see its result, its devices and its job. **Retry** sends a failed or cancelled one again. It is grey for a run that can't go again.

| Status | |
|---|---|
| `queued` | Waits for a worker |
| `launched` | The runner has it. In AWX the job waits. A webhook that doesn't report back stays at this |
| `running` | AWX says that the job runs |
| `succeeded`, `failed`, `cancelled` | The result. Only a job in AWX can be `cancelled` |
| `unknown` | Danbyte can't tell how the job ended, or if it started |

## Results from AWX {#awx-results}

Danbyte asks AWX how the job is: each minute in the first hour, every 5 minutes on the first day, then every 30 minutes, for 7 days at most. The run's page has a link to the job, when AWX was last asked, and its answer. The token must be allowed to see the jobs of the template. A plugin's own runner stays at `launched`.

Runs from before 0.24 are not asked about, and stay at `launched`.

### A run is unknown {#unknown}

This happens when AWX didn't answer in time or returned a server error while Danbyte started the job, when the job was deleted in AWX, or when AWX didn't say for 7 days how it ended. The job may be running, so Danbyte never sends the run again, and a pipeline waits.

Danbyte looks for the job in AWX by the `run_id` in its variables. For that, the template needs **Prompt on launch** for the variables. If the job isn't found:

1. Look in AWX if the job ran.
2. Open the run and press **Set result**.
3. Choose *succeeded* or *failed*. The change log keeps who did it.

After *failed*, **Retry** sends it again.

## Report back from a webhook {#reporting-the-outcome-from-a-webhook-runner}

Your program can tell how it went. It gets `run_id`, and sends this when it is done. The signature is made with the same secret, over the run id, a dot and the body:

```python
import hashlib, hmac, json, requests

body = json.dumps({"status": "succeeded", "detail": "12 devices", "log": ["frr restarted"]}).encode()
signed = run_id.encode() + b"." + body
sig = "sha512=" + hmac.new(SECRET.encode(), signed, hashlib.sha512).hexdigest()
requests.post(f"{DANBYTE}/api/deploy-runs/{run_id}/result/", data=body,
              headers={"Content-Type": "application/json", "X-Danbyte-Signature": sig})
```

With `"status": "running"` it adds lines to the log while it works. The rules are on [Automation API](../reference/api/automation.md#deploy).

### Change a runner from before 0.23 {#new-signature}

Until 0.23 a runner signed the body alone. Targets from before the upgrade still accept this old signature, and their page says so.

1. In the runner, sign the run id, a dot and the body, as above.
2. Deploy once, and see that the run gets its result.
3. Edit the target and turn off **Accept the old signature**.

**Old signature last used** on the target's page shows if a runner still needs it. New targets accept only the new one.

## Build a VM {#provisioning-an-intended-vm}

**Provision** on an [intended VM](virtual-machines.md#intended-vms) sends how the VM should be to a target, which builds it. The target must have virtual machines under **Object types**. The next sync then links the new VM. Danbyte itself never makes one on a hypervisor.

## Permissions

| To | You need |
|---|---|
| Set up targets | *add*, *change*, *delete* on automation targets |
| Deploy through a script | *run* on the script, and *trust* if it is trusted |
| Provision | *provision* on virtual machines |
| Set the result of an unknown run | *change* on config deploy runs, and *view* on all its devices |

How it works inside: [Automation: how it works](../architecture/automation.md#deploy).
