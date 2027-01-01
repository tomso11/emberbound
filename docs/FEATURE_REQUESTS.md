# Feature requests

## Current status

Features 1–8 are implemented and deployed on Cloudflare Workers. OpenRouter is configured, and TypeSafe Jev still needs a private key for live verification. The owner can sign in with the private game password. The existing local save was migrated and verified against the hosted export.

Feature 9 is requested and pending implementation.

## Daily activity capture and classification

Requested on December 13, 2026.

### 1. Connect two AI providers

- Add OpenRouter support and JEV (corrected from the initial transcription “JEB”). A JEV key may already be configured elsewhere or provided privately.
- Check for an existing JEV integration before requesting credentials. No JEV integration was found in the current application source. Its endpoint and API compatibility still need to be identified.
- If JEV is unavailable, another suitable classifier is acceptable; JEV must not block activity classification.
- Configure both API keys privately on the local server. Keep secrets out of source control, browser storage, game exports, and logs.
- Allow selection of the provider and model used for classification. Show whether a key is configured without exposing its value.
- Before sending activities to an external provider, make the selected destination clear. Surface connection failures and allow retry without losing the draft.

Status: implemented and deployed. OpenRouter is configured as a Worker secret and its corrected transport passed a live-provider test in a local Worker. A final hosted OpenRouter preview remains unverified. TypeSafe Jev supports local and hosted configuration and needs a private key for live verification. Local rules are available without credentials.

### 2. Enter an entire day's activities at once

- Provide a multiline input with one activity per line.
- Split deterministically on newlines, trim surrounding whitespace, and ignore blank lines.
- Preserve each activity's wording and order. Classify each resulting activity separately.
- Let the user review and edit the resulting rows before saving. Retries must not create duplicate saved activities.

Status: implemented and deployed. Today previews a batch and saves reviewed rows in one idempotent command.

### 3. Classify activity type and effort from examples

- Start with a few user-labeled examples containing activity text, activity category, and effort tier.
- Use those examples in an LLM classifier to suggest both category and effort for every line. A few-shot prompt is sufficient initially; separate model training is optional future work.
- Use the game's existing activity templates and effort tiers as the initial allowed labels.
- Validate returned labels before applying game rules. The game engine remains responsible for XP calculation.
- Show suggested labels for review and correction. Offer a way to save a corrected activity as an example for future classifications.
- Keep examples locally and provide a way to edit or remove them.

Status: implemented and deployed. Remote classifiers use saved labels as examples. Local rules also reuse exact examples.

### 4. Keep unmatched activities in Other

- If no existing category fits, or the classifier is uncertain, suggest **Other** rather than forcing a match.
- Preserve the activity for review, including cases where effort is also unclear.
- Provide an Other review list so recurring activities reveal missing categories.
- Allow reassignment once a suitable category exists. Do not silently award XP from an unsupported classification.

Status: implemented and deployed. Other activities can be reviewed and reassigned after adding a category.

### Acceptance example for a single day

Given three nonblank activity lines and a blank separator, preview exactly three editable rows. Each row has its original text, a suggested activity category (or Other), and a suggested effort tier (or a request for review). Confirming saves the reviewed activities once. A failed provider request keeps the input available for retry.

### 9. Enter activities for multiple days in one input

- Accept multiple groups of activities in the existing multiline Today input. Each group begins with a weekday or an exact date, and subsequent activities belong to that date until the next date heading.
- Recognize weekday headings such as Monday and Tuesday, and exact dates such as 2026-12-15 or December 15, 2026. Interpret weekday headings using the game's time zone and the relevant calendar week. Ask for clarification when the intended week or date is ambiguous.
- Classify each activity independently, preserving its wording, order, and associated date. Date headings are not activities and must not earn XP.
- Display the resolved exact date on each editable preview row so the user can correct it before saving. Record the reviewed activities against their intended dates using the existing game-day boundary.
- Preserve the current single-day flow for input with no date headings, and save the entire reviewed batch atomically with duplicate-safe retries.

Status: requested. Multi-day date headings and date-aware review are pending implementation.

#### Acceptance example

```text
Monday
Read two chapters
Ran 3 miles

2026-12-15
Practiced Mandarin
Reviewed my notes
```

The preview shows four editable activities under their two resolved dates. Saving creates four dated activity records exactly once.

## Commitment capture and automatic follow-up

Requested on December 13, 2026.

### 5. Ask about commitments when they are due

- Track saved commitments and their proposed dates automatically.
- On the due date, prominently ask “Did you complete this?” in the UI, with Completed, Not completed, and Postpone actions.
- Reevaluate due commitments while the app is open and when it is reopened. Keep unanswered overdue commitments visible without automatically treating silence as failure.
- Respect the user's time zone and the game's day boundary. Show the interpreted date and time clearly.
- Keep the existing rule that only explicitly confirmed misses add Strain. Avoid repeated prompts after an outcome has been recorded.
- In-app tracking is the initial scope. Notifications while the app is closed require a separate delivery mechanism.

Status: implemented and deployed. The app reevaluates due prompts on load and while the page is visible.

### 6. Postpone a commitment

- Offer Postpone beside the due-date question and on unresolved commitment rows.
- Let the user choose a new date, review it, and save it without recreating the commitment.
- Preserve the original deadline and rescheduling history. Schedule the next prompt for the new date without duplicating prompts or applying a missed penalty solely for postponing.
- Define how postponement interacts with settled days before supporting retroactive rescheduling; existing settled outcomes must not be silently rewritten.

Status: implemented and deployed. Unresolved commitments can move to a later deadline, with the original deadline and reschedule history retained.

### 7. Describe commitments in natural language

- Accept a description such as “Finish the proposal next Friday at 5 pm.”
- Interpret it into an editable structured draft: title, deadline, time zone, and any required game fields such as stake.
- Resolve relative dates against the current date in the user's time zone. Show the exact resulting date before saving.
- Ask for missing or ambiguous information instead of inventing a deadline or stake. Use an explicit visible default where appropriate.
- Reuse the classifier/provider configuration where practical. Preserve the draft if parsing fails.

Status: implemented and deployed. Supported relative dates are resolved in the game time zone and presented for review.

### Acceptance example

A natural-language commitment produces a reviewable draft with an exact due date. Once saved, it appears in the due-date question automatically. Postponing it updates the same commitment, retains the previous deadline in history, and moves the next prompt. Marking it completed stops the prompt. Leaving it unanswered preserves an unknown outcome.

## Secure online hosting

Requested on December 13, 2026.

### 8. Use Emberbound online with a free-tier target

- Make the app accessible from multiple devices without requiring the local computer to stay running.
- Evaluate Cloudflare as the preferred hosting option, targeting zero recurring infrastructure cost for personal use within free-tier limits.
- Candidate architecture: static web assets, a Workers API, and D1 persistent storage, with authenticated access restricted to the owner initially.
- Prototype runtime compatibility before committing to this architecture. The current Python HTTP server and direct SQLite file access need adaptation; a static upload alone cannot host the full game.
- Plan a verified import of the existing local save, private backups, and export/restore before switching to the hosted version.
- Maintain one authoritative save with conflict detection and safe retries across devices.
- Require HTTPS and authentication/authorization on every private API, export, import, restore, and AI request. If using Cloudflare Access, verify its signed identity server-side and prevent alternate URLs from bypassing it.
- Store provider keys as server-side secrets; keep them out of browser code, responses, exports, and logs. Add request limits, validation, and protection against forged cross-site mutations.
- Document free-tier ceilings and behavior when limits are reached. Treat model usage and an optional custom domain as separate possible costs; free infrastructure does not guarantee free AI calls.

Status: deployed on Workers Free with a password-protected canonical hostname and D1 storage. The existing personal save was imported and its exported snapshot verified. The live password login, protected APIs, and cross-site request rejection were verified after deployment. See [the hosting runbook](HOSTING.md).

Cloudflare references checked December 13, 2026: [Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/), [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/), and [Zero Trust plans](https://www.cloudflare.com/plans/zero-trust-services/). Workers and D1 offer free tiers with usage limits. Confirm authentication availability and runtime fit during implementation.

### Acceptance example

The owner can sign in from a phone and a computer and see the same save. An unauthenticated request cannot read or change game data or invoke the classifier. Provider secrets never reach the browser. Restoring a backup is verified, and quota exhaustion produces a clear recoverable error without corrupting the save.
