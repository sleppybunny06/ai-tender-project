# Send to Tender App (Chrome extension)

Sends the documents you download from tender portals to the tender you are collecting for in the
Tender App, so nobody has to upload them by hand.

**How it is used:** open a shortlisted tender in the app and click **Get documents**. The portal
opens in a new tab. Find the tender, type the captcha, and download the documents as usual. Each
finished download from a portal site is sent to that tender, and the extension's popup shows each
one. Click **Stop** in the app or in the popup when you are done. Collecting also stops by itself
30 minutes after the last file.

The extension never makes requests to a portal, never fills in captchas and never reads pages. It
only reads the files you have already saved.

## Install (each person, once)

1. Get the `send-to-tender-app.zip` file from your admin and unzip it to a folder you will keep,
   for example `Documents\send-to-tender-app`. Chrome loads it from there every time it starts.
2. In Chrome, open `chrome://extensions` and turn on **Developer mode** (top right).
3. Click **Load unpacked** and choose the unzipped folder.
4. On the extension's card, click **Details** and turn on **Allow access to file URLs**. Without it,
   Chrome does not let the extension read the downloaded file, and the popup will remind you.
5. Pin the extension (puzzle icon → pin), click it, and sign in with your Tender App email and
   password. The server address is filled in already.

Microsoft Edge works the same way, from `edge://extensions`.

## Which downloads are sent

A download is sent when its address, final address or the page it came from is on one of these
sites or a subdomain: `gem.gov.in`, `eprocure.gov.in`, `jharkhandtenders.gov.in`. You can add more
under **Portal sites** in the popup. Downloads from anywhere else are ignored.

If no tender is collecting when a download finishes, the file is listed as **Not sent**. Click
**Get documents** in the app, then **Retry** in the popup. Files that failed for another reason
(server asleep, file access off, signed out, Chrome stopping the extension mid-send) can be
retried the same way. A file that already belongs to a tender is only ever retried to that
tender: if another tender is collecting by then, the popup asks you to click **Get documents** on
the right one first.

Every NIC tender lists `Tendernotice_1.pdf`, so Chrome saves the second one as
`Tendernotice_1 (1).pdf`. When the tender lists `Tendernotice_1.pdf`, the file is sent under that
name. A file the portal itself named with a number in brackets keeps its name. The same file sent
twice is stored once.

## For the admin

### Build the zip

`src/config.js` holds the server address that is filled in on the sign-in form
(`DEFAULT_BACKEND_URL`). Change it before zipping if the backend moves. Then, from this folder:

```powershell
Compress-Archive -Path manifest.json, src, popup, icons -DestinationPath send-to-tender-app.zip -Force
```

### Backend setting

The extension calls the backend directly, so the backend must allow its origin. The extension's
ID is fixed by the `key` in `manifest.json`: `bmlbapohahioobdobbmaeaokffhnkfgo`. Add this to the
backend's `CORS_ORIGINS`:

```
["chrome-extension://bmlbapohahioobdobbmaeaokffhnkfgo"]
```

Keep any other origins already in the list.

## Development

```powershell
npm test
```

runs the unit tests (Node 24, no dependencies).

`e2e/e2e.mjs` drives the real extension in Playwright's Chromium against a running backend and a
fake portal. See the comment at the top of that file for how to run it.
