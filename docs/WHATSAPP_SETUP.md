# WhatsApp reminders: setup

Without any of this, reminders still work by hand: BahiCheck writes the message, opens WhatsApp, and the
shopkeeper presses Send. BahiCheck never claims to know whether that was done.

**Automatic sending has been tested only against a local stand-in for Meta's API. No real message has been
sent, because no WhatsApp Business account was available.** Test it on your own number first.

## 1. In Meta

1. Create an app with the WhatsApp product in [Meta for Developers](https://developers.facebook.com/), and
   note the **phone number ID** and **app secret**. The test number can message only numbers you add to its list.
2. Create a permanent access token (a system user with `whatsapp_business_messaging`). The token on the
   start page expires within a day.
3. Submit this template and wait for approval:

   > Namaste {{1}} ji! Your pending balance at our shop is {{2}}. Kindly let us know when you can make the payment. Thank you!

   `{{1}}` is the customer's name and `{{2}}` the balance, such as ₹550.

**Approval is not certain.** WhatsApp's Business policy restricts debt collection. Read the current policy,
describe the use honestly, and expect that Meta may refuse.

## 2. In `.env` (never committed)

Fill in the `WHATSAPP_…` values listed in `.env.example`, then restart. If your approved text differs, set
`WHATSAPP_TEMPLATE_TEXT` to the same words with `{name}` and `{balance}` in place of the numbers.
`GET /api/whatsapp/status` says whether sending is set up, without showing any value.

## 3. Delivery updates (optional)

Without them a reminder stays at "Given to WhatsApp". To receive sent, delivered, read and failed updates, set
the app secret and a verify token of your choice, then subscribe Meta's `messages` webhook to
`https://<your address>/api/whatsapp/webhook`.

BahiCheck has no login. **Expose only that one path to the internet**, for example with a reverse proxy rule.
Anyone who can reach the rest can read the khata and, once sending is set up, send reminders.

## Rules the server keeps

- Nothing is sent without a yes to the exact customer, number, balance and message. All are checked again on sending.
- The customer must be recorded as having agreed, for that number. A new number needs a new agreement.
- One request sends at most once. A second reminder within 24 hours needs its own yes.
- A timeout is "not known", and is never retried automatically, because WhatsApp could already have sent it.
- Webhooks without a valid signature are refused. States only move forward.
- Reminders live in their own two tables (`customer_contacts`, `whatsapp_reminders`). No balance reads them.

To remove the feature's data, stop the app, take a backup, and drop those two tables.
