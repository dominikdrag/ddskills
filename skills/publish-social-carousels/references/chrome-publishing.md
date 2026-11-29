# Chrome publishing mechanics

These are observed recovery paths, not permanent selectors. Read the current Computer Use tool documentation and derive controls from fresh UI state. Never carry element IDs, coordinates or tab numbers into another run.

## Browser and account selection

Prefer the Chrome browser binding when the harness exposes it. If Chrome is available only as a native app, bind it through the Computer Use API, for example `cua.getApp("com.google.Chrome")`. Keep computer interaction in that API; a local preparation helper is not a browser-control fallback.

Use task-specific tabs. Preserve tabs opened by the user for authentication.

**Instagram and Facebook go through Meta Business Suite only.** Never drive instagram.com in a signed-in session: no composer, scheduler, account switcher, page scripts, in-page fetch loops or bulk reads of feeds or lists. In November 2026 an account was locked with an "automated behaviour" warning after exactly that, and a scheduled post was lost. A project that has a token for Meta's publishing API may use its own API publisher instead; follow the project's rules for which accounts have one. Opening a single public permalink logged out, to verify a post, is fine.

Verify the TikTok account and YouTube channel identity in the current uploader or profile. In Business Suite, the selected Facebook page does not by itself establish an Instagram connection: check that the composer offers the intended Instagram account. If it does not, report that the account is not connected; do not fall back to instagram.com.

## Choosing a time

Before choosing a schedule time, read each target account's scheduled list (Business Suite `/latest/posts/scheduled_posts?asset_id=<page id>`, TikTok Studio content, YouTube Posts) and avoid a slot another post already holds.

A scheduled record is not a published one. After the scheduled time passes, open the post itself (its permalink, or the platform's published list) before recording it as published. A post missing at its time stays `scheduled` or uncertain, not published.

## Native file selection

Open the uploader, invoke the macOS file picker's **Go to Folder** (`super+shift+g`), enter the exact export directory and confirm it. Read UI state between navigation steps.

Select the first numbered slide and Shift-click the last. Verify the picker reports the intended number of documents before opening. A Select All sent while a filename is focused may select its text rather than all files. Verify the uploaded count and ascending order in the platform preview.

Uploads without the native picker: Meta creates its file input only on click. Override `HTMLInputElement.prototype.click` in the page to capture that input and attach it to the DOM, click **Add photo/video**, then use the browser's file-upload tool on the captured input. TikTok Studio and YouTube already have a hidden file input.

Native accessibility trees sometimes expose both an outer and inner button for the same control. If the outer crop/menu button has no effect, inspect the screenshot or try the observed inner button. Fetch a new state after each action. A stale element error warrants refreshing the native app binding and reading current state, not repeating the action blindly.

## Captions and clipboard

Prefer browser-supported field filling or clipboard APIs when available. In native Chrome, the reliable path observed in Studio was:

1. Click the matching **Copy caption / Copy title / Copy description** button in Studio.
2. Read state to let the copy action settle, then switch to the destination tab.
3. Click the real editor and press `super+v`.
4. Verify the actual caption and updated character count. Compare against the canonical file; resolve any stale Studio copy before publishing.

Native `setValue()` on a web contenteditable can change visible text without updating the site's editor state. Avoid it for captions. The native app's temporary-clipboard `paste()` was also unreliable in this workflow. Ordinary address-bar controls can use `setValue()`; verify navigation after Return.

For TikTok, copy the title and description separately. Inspect the final preview and count rather than assuming multiline typing delivered the exact text. Keep an observed caption mismatch unresolved until the live post or edit dialog shows the full canonical text.

## Platform controls and verification

- **Instagram and Facebook (Meta Business Suite):** open `business.facebook.com/latest/composer?asset_id=<page id>`. Tick only the accounts (Facebook page, Instagram account) that do not have this post yet. Upload through the captured file input one image at a time, in slide order, and check the order in the preview after each upload. Type the caption, end it with a space and click away instead of pressing Escape on the hashtag menu (Escape deleted the last hashtag); read the text back. Decline the boost or ad offer. Schedule from the composer's date and time controls, or publish now. A Publish click once landed on a sideways-scrolled page and did nothing: check the published (or scheduled) list before clicking Publish a second time. Business Suite may not expose a native AI switch; record a truthful caption disclosure when needed. Get the Instagram permalink from Content → the post's insights → **View post on Instagram** (an `l.facebook.com` redirect; decode its `u` parameter), and the Facebook permalink from the page post. If a caption was lost, edit the existing post instead of creating a duplicate. Open the Instagram permalink logged out (for example a private window or the built-in browser) to verify it is public.
- **TikTok:** Use the photo uploader. Under **More options**, enable AI disclosure for generated scenes and **Your brand** for promotion of the account's own app. These toggles may require screenshot-based interaction when absent from accessibility output; observe the expanded controls and checked state afterward. A first-use AI notice may need its ordinary enable action. After publishing, refresh the content list once if it still shows older posts. Open the new entry: the content list may link to `/video/<id>` while the live carousel resolves to `/photo/<id>`. Save the live photo URL without transient image-position parameters.
- **YouTube:** Switch to the intended channel, create an image Post and verify the current picker supports the full count. Use the canonical image-Post body. In the observed workflow the picker accepted up to ten images; inspect the current UI if the pack exceeds that count. Verify the public `/post/<id>` page, not only a creation toast. Image Posts and Shorts are separate formats.

Enable disclosures from the campaign's actual provenance, not from these examples alone. A truthful fallback for a campaign whose generated cover and closing scene frame a genuine app capture is: “Cover and closing scene are AI-generated. App screenshot is real, with example data.” Adapt only to facts that are documented for the assets being posted.

If submit leaves an uncertain result, inspect the profile/content list before trying again. Do independent preparation while processing; keep user updates brief. Save publication screenshots outside the repository and include an appropriate proof screenshot in the final response.
