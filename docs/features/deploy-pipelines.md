---
icon: lucide/git-branch
---

# Pipelines

A pipeline runs several [automation targets](automation-targets.md) after each other for the same devices or VMs. For example: a script plans the networks, a runner makes them, and another pushes the config. When a step fails, the rest is skipped.

## Make one {#the-pipeline}

1. Open **Integrations → Pipelines** and add one.
2. Choose under **Applies to** whether it is for devices or VMs.
3. Add the steps, and drag them in order. At most 20.
4. Save with **Save pipeline**.

| For a step | At first | |
|---|---|---|
| **Stop on failure** | On | Off: the next one still runs. The pipeline fails anyway |
| **Wait for result** | Off | For webhooks: waits until the runner [reports back](automation-targets.md#reporting-the-outcome-from-a-webhook-runner). For AWX: waits until the job has ended |
| **Timeout, minutes** | 30 | How long it waits for that |

!!! note "A webhook or AWX step is done when it has started"
    Turn on **Wait for result** if the next step needs it finished. Otherwise the pipeline can succeed while the job still runs, or fails later.

When a job in AWX takes longer than the timeout, the pipeline fails and the job goes on. When a step is [unknown](automation-targets.md#unknown), the pipeline waits until AWX answers or somebody sets the result. The timeout doesn't count then.

**Run on change** starts the pipeline when an object is saved. **Default for roles** makes it the first choice for those devices.

## Run it {#deploying}

Press **Deploy** on a device's **Config** tab, or **Provision** on a VM, and choose the pipeline. The run's page shows each step. Click one for its log and files.
{ #the-run-page }

**Cancel run** starts no more steps. A job in AWX goes on. **Re-run** does it all again.

## Files from step to step {#what-each-step-receives}

Each step gets `steps`, with the earlier ones and links to the files that their scripts made. **What the next step receives** on the run's page shows it. The runner needs an API token that may see those runs.

## Keep it in git {#as-code}

```yaml
name: Router
object_types: [device]
steps:
  - target: Plan VNets
  - target: Apply VNets
    wait_for_result: true
```

**As code** on a pipeline gives you the YAML. **Import YAML** makes a pipeline, or changes the one with that name.

## Try it with demo data {#try-it-demo-pipeline}

```bash
python manage.py seed_pipeline_demo --tenant <slug>
```

It makes two harmless scripts, their targets and the pipeline *Router (demo)*. Deploy a device with it that has a primary IP, a platform, a role and a cable. To remove it, delete the pipeline, then the targets, then the scripts.

## Permissions

| To | You need |
|---|---|
| Set up pipelines | *add*, *change*, *delete* on deploy pipelines |
| See runs | *view* on deploy pipeline runs |
| Cancel or re-run | *change* on them |

How it works inside: [Automation: how it works](../architecture/automation.md#pipelines).
