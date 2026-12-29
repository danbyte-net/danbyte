---
icon: lucide/contact
---

# Contacts

A contact is someone who is responsible for something: a technician, a supplier, a team. You attach contacts to sites, devices and other objects, and say in which role. Find them under **Organization → Contacts**.

## Add a contact {#add-a-contact}

1. Press **Add contact**.
2. Fill in the **Name**. It can be used once.
3. Add the phone, email and **Working hours** if you have them.
4. Save.

You need *add* on contacts.

**Contact groups** put contacts together, by team or supplier, and can be inside each other. **Contact roles** say what someone does, such as *Technical* or *On call*. You make both yourself. One that is in use can't be deleted.
{ #add-a-contact-group-or-role }

### Working hours {#working-hours}

Set the hours for each day and the **Time zone**. **+** adds a second span for a break, such as 08:00 to 12:00 and 13:00 to 17:00. A night shift goes on the day it begins, *22:00 to 06:00*.

The contact then says **Available now** or **Outside hours**. Without hours it says nothing, because Danbyte doesn't know.

## Attach a contact {#attach-a-contact-to-an-object}

1. Open the site, device or other object and its **Contacts** tab.
2. Pick the contact. Or choose **Danbyte accounts** for a user of Danbyte.
3. Choose the role and the priority: primary, secondary, tertiary or inactive.
4. Save.

A contact's page lists all that it is attached to. So do the pages of a role and a group.
{ #open-a-contact-group }

## Users as contacts {#people-as-contacts}

When you pick a user, Danbyte makes a contact for them, once in each tenant.

- The name and email come from the account and can't be changed on the contact. The other fields can.
- When the account is deleted, the contact stays with its last name and email.
- You only see **Danbyte accounts** when you may [pick users](../architecture/access.md#lists-of-people).
- With [names limited to a site](../access/site-separation.md#names-of-colleagues), a user you may not see reads **Another user**.

Use the API: [Sites and places API](../reference/api/sites.md#contacts).
