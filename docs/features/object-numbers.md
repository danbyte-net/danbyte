---
icon: lucide/hash
---

# Object numbers

Every object has a short number, such as cable **#27**. You can say it on the phone or print it on a [label](label-templates.md), and type it in the
[search](search.md) to find the object.

- Each kind of object counts on its own, from 1, in each tenant. A device and a cable can both be #27.
- The number never changes, and isn't used again.
- It is on the object's page as **Number**, and a column in the lists.
- A cable is shown by its **Label**, or else by its number.

Parts of a device, such as interfaces, have no number.

## Hide the numbers {#the-human-readable-ids-toggle}

Turn off [**Settings → General → Object numbers**](../reference/app-settings.md#general-object-numbers). The numbers stay, and come back when you turn it on.

## Objects without a number {#backfilling-existing-data}

Objects from before this existed, or from some imports, may have none. An administrator of the server gives them one:

```bash
python manage.py assign_numids
```

You can run it again at any time, and stop it. Users can go on working meanwhile.
