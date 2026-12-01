# Phone QR code: scan to connect and sign in

**Why:** connecting a phone means typing an address like `http://192.168.1.23:8000` and then an
eight-digit passcode. Scanning a code from the screen should do both.

**Goal:** in Settings → System status, a "Phone" section shows a QR code. The phone's camera opens
The Logos already signed in (for the usual 30 days).

**Non-goals:** turning phone access on from the app (it changes the firewall and needs
administrator approval, so `phone-access.ps1` keeps doing that); HTTPS; anything off the home network.

**Anti-goals:** a QR code that leaks the passcode, or one that keeps working if someone photographs it later.

## Approaches

- **One-time sign-in link (chosen by the user).** The QR code holds
  `http://<this PC>:<port>/phone-login?pair=<random code>`. The code works once, for 5 minutes, and
  signs the phone in. The passcode stays as the fallback.
- **Address only.** The QR code only saves typing the address. You still type the passcode. Rejected: it saves half the work.

## Design

- `backend/phone.py`: `PhonePairing` keeps a few outstanding codes. Each one is 128 random bits,
  expires after 5 minutes, and is used up when it is accepted. Making a new code drops the oldest one
  beyond the limit. `PhoneGate` gets the pairing object. `GET /phone-login?pair=<code>` with a valid
  code sets the usual sign-in cookie and answers with a small "Connected" page that moves on to `/`.
  It uses a meta refresh instead of a redirect, so the SameSite=Strict cookie is sent even when
  the camera app opens the link. An expired or used code shows the passcode page and says why.
- `GET /api/phone` returns `{enabled, this_computer}`. `POST /api/phone/pair` makes a code. It answers
  only to this computer (loopback). Any other device gets 403, and it gets 409 when phone access is off.
  It returns `{url, qr, expires_in}`, where `qr` is an SVG data URI from `segno`, a small pure-Python
  library (our call). POST plus the existing Origin guard means other websites cannot make codes.
- Frontend: a "Phone" section in System status. When phone access is off, it shows how to turn it on.
  On another device, it says you are already connected. On this PC, a "Show QR code" button makes
  a code and shows the image, the address, and "works once, for 5 minutes", with a "New code" button.
  Nothing is on screen until you ask for it.
- `phone-access.ps1` mentions the QR code. README, DECISIONS and PROGRESS are updated.

**Left to the builder:** the exact wording and layout of the section.
