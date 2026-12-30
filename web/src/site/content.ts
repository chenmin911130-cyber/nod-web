export const PRIVACY_POLICY = `
Last updated: 2026-12-09

**NodPilot 2.0 for iPhone and Apple Watch (iOS 26 or later).** Recordings stay on your iPhone and are never uploaded. Speech is transcribed on your iPhone, and translation runs on the device as well (iOS 26 or later required). Recordings you make on Apple Watch transfer directly from Apple Watch to your iPhone through Apple's Watch connection, not through our servers.

**AI reports and Analyze Q&A.** In the app, recordings stay on your iPhone and the audio is never uploaded: speech transcription and translation run on the device. Only after you give explicit permission in the app, and only when you use AI reports or Live Analyze Q&A, we send the text transcript, the questions you enter and your meeting notes to our AI language model provider — Ollama API, a cloud AI service operated by Ollama — solely to write the report and answer your questions. That processing happens outside your region, so the text is a cross-border transfer for that purpose only. Our servers do not keep that transcript or the report: the result is returned to the app and stays on your iPhone. You can decline that permission, or revoke it at any time in Account → Privacy, and keep using local recording, transcription and translation.

**Optional iCloud sync.** iCloud sync is off by default for every account. If you turn it on in Account settings, the app syncs your text transcripts and AI reports only, and only through your personal Apple iCloud Private Database. Audio recordings are never synced. The data lives in your own iCloud account, and deleting your NodPilot account also deletes the synced iCloud data.

**Account, daily free minutes and optional profile.** NodPilot gives you 120 free minutes every day. To run that limit, our servers keep your account details and usage counters — recording length, a recording identifier, and report counts — with no meeting content. You may also add a name, phone number, age and gender to your profile; all four fields are optional, none is required to use the app, and they are shown back to you in the app only. They are never sent to the AI providers we use and never used for advertising. A phone number is checked for format only: we do not send an SMS, do not verify it and do not use it to sign in.

**Third-party services we use.** These providers process data on our behalf so the app and the website can work. We collect that data only from what you do while you use a feature — never in the background and never from other apps — and we use it only to provide that feature. Every third-party AI provider is contractually required to provide the same or equal protection of your data as described in this privacy policy, and none of these providers uses your data for advertising.

- Ollama API (a cloud AI service operated by Ollama): receives the text transcript, the questions you enter, your meeting notes and the report text — never your audio — to write reports and answer questions.
- Sign-in and email delivery services: Sign in with Apple, Google sign-in and email verification codes.
- Cloud hosting and network infrastructure: the servers and network that run the app and deliver the website.
- Apple iCloud Private Database: used only if you turn on optional iCloud sync.

Each provider handles data under its own terms, and we send only what the feature you use requires.

**Operation logs.** Our servers also keep operation logs that carry your account ID. We use them only to make the app work and to troubleshoot problems, never for advertising or tracking.

**Deleting your account and data.** In the app, go to Account → Delete account and confirm. It takes effect immediately and cannot be undone. It deletes your account, your usage records and your synced iCloud data, and it removes the app's local data from your iPhone. It does not delete your Apple or Google account itself. You can also email [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}}) and we will delete your account and data for you.

**No selling, no tracking.** We do not sell your personal data and do not use it for advertising. The app contains no advertising, tracking or analytics SDK, does not ask to track you across other apps and sites, and does not build a profile of you.

**Children.** NodPilot is not directed to children under 13, and we do not knowingly collect data from them. Contact us and we will delete it.

**Earlier versions.** Version 1.0 relied on cloud transcription and kept a temporary 30-day history on our servers. Those earlier features are not part of NodPilot 2.0.

**Contact.** Email [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}}).
`

export const SUPPORT = `
NodPilot follows your meeting or lecture on iPhone and Apple Watch and turns it into structured notes and reports. These are the questions people ask most about NodPilot.

**What can I do with NodPilot?** Record a meeting or lecture on iPhone (iOS 26 or later) or Apple Watch, follow live captions (including full-screen captions), get in-meeting help with Reply ideas, Explain, Summarize, and Analyze Q&A, and receive an automatic report with a summary, key decisions, and action items when you stop. You can also search past meetings in History and monitor or stop recordings from Dynamic Island and the Lock Screen.

**How does Apple Watch recording work?** Tap once on your Apple Watch to start recording, even when your iPhone is out of reach. When you stop, the recording transfers directly from your Apple Watch to your iPhone, where it is transcribed and turned into a report.

**When does NodPilot use the microphone, and are recordings uploaded?** The microphone starts only after you tap Start. Recordings stay on your iPhone and are never uploaded.

**How does optional iCloud sync work?** iCloud sync is off by default for every account. If you turn it on in Account settings, the app syncs your text transcripts and AI reports only, through your personal Apple iCloud Private Database. Audio recordings are never synced. Deleting your account also deletes the synced iCloud data.

**How do I delete my account and data?** In the app, go to Account → Delete account and confirm. It immediately and permanently removes your server account and usage data, the app's local data, and any synced iCloud data. You can also email [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}}).

**How do I contact support?** Email [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}}). For how recordings, text and saved content are handled, read the [privacy policy](/privacy).
`
