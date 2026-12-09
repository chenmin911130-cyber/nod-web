// Mirrors server/site_content/*.md so the React pages show the same copy as the
// server-rendered /privacy and /support HTML. tests/test_site_pages_content.py
// fails if this file and the server markdown drift apart.

export const PRIVACY_POLICY = `
Last updated: 2026-12-09

## English

**NodPilot 2.0 for iPhone and Apple Watch (iOS 26 or later).** Recordings stay on your iPhone and are never uploaded. Speech is transcribed on your iPhone, and translation runs on the device as well (iOS 26 or later required). Recordings you make on Apple Watch transfer directly from Apple Watch to your iPhone through Apple's Watch connection, not through our servers.

**AI reports and Analyze Q&A.** In the app, recordings stay on your iPhone and the audio is never uploaded: speech transcription and translation run on the device. Only after you give explicit permission in the app, and only when you use AI reports, Live Analyze Q&A or optional Web Search, we send the text transcript, the questions you enter and your meeting notes to our AI language model provider — Ollama API, a cloud AI service operated by Ollama — solely to write the report, answer your questions and run a search you asked for. That processing happens outside your region, so the text is a cross-border transfer for that purpose only. Our servers do not keep that transcript or the report: the result is returned to the app and stays on your iPhone. You can decline that permission, or revoke it at any time in Account → Privacy, and keep using local recording, transcription and translation.

**Web workspace at nodpilot.com.** A browser cannot transcribe on your device, so the web workspace sends what you record or type there to Ollama API to be transcribed, summarised, translated and answered. It reaches the same cloud AI service the app uses, and only when you start that work.

**Optional iCloud sync.** iCloud sync is off by default for every account. If you turn it on in Account settings, the app syncs your text transcripts and AI reports only, and only through your personal Apple iCloud Private Database. Audio recordings are never synced. The data lives in your own iCloud account, and deleting your NodPilot account also deletes the synced iCloud data.

**Account, daily free minutes and optional profile.** NodPilot gives you 120 free minutes every day. To run that limit, our servers keep your account details and usage counters — recording length, a recording identifier, and report counts — with no meeting content. You may also add a name, phone number, age and gender to your profile; all four fields are optional, none is required to use the app, and they are shown back to you in the app only. They are never sent to the AI providers we use and never used for advertising. A phone number is checked for format only: we do not send an SMS, do not verify it and do not use it to sign in.

**Third-party services we use.** These providers process data on our behalf so the app and the website can work. We collect that data only from what you do while you use a feature — never in the background and never from other apps — and we use it only to provide that feature. Every third-party AI provider is contractually required to provide the same or equal protection of your data as described in this privacy policy, and none of these providers uses your data for advertising.

- Ollama API (a cloud AI service operated by Ollama): receives the text transcript, the questions you enter, your meeting notes and the report text — never your audio — to write reports, answer questions, translate, and run a web search only when you turn Web Search on.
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

## 中文

**NodPilot 2.0 iPhone 与 Apple Watch 版（iOS 26 或更高版本）。** 录音只保存在你的 iPhone 上，不会上传。语音在你的 iPhone 本机转写，翻译同样在本机完成（需要 iOS 26 或更高版本）。你在 Apple Watch 上的录音，通过 Apple 的手表连接直接从 Apple Watch 传到你的 iPhone，不经过我们的服务器。

**AI 报告与「分析」问答。** 在应用内，录音只保存在你的 iPhone 上，音频绝不上传：语音转写和翻译都在本机完成。只有在你于应用内明确授权后、并且只有你使用 AI 报告、「分析」实时问答或可选的联网搜索时，我们才会把文字转写、你输入的问题和会议笔记发送给我们的 AI 语言模型服务商——Ollama API，即由 Ollama 运营的云端 AI 服务——仅用于撰写报告、回答你的问题和执行你发起的搜索。处理地点不在你所在地区，因此文字会为这一目的跨境传输。我们的服务器不保存这些转写文字和报告：结果返回应用后保存在你的 iPhone 上。你可以拒绝这项授权，也可以随时在「账户」→「隐私」中撤回授权，并继续使用本机录音、转写和翻译。

**网页版工作区（nodpilot.com）。** 浏览器无法在你本机完成转写，因此网页版工作区会把你录制或输入的内容发送给 Ollama API，用于转写、摘要、翻译和问答。它使用的是与应用相同的云端 AI 服务，并且只在你发起时才会发生。

**可选的 iCloud 同步。** iCloud 同步对每个账号默认关闭。如果你在「账户」设置里打开它，应用只同步文字转写和 AI 报告，并且只通过你个人的 Apple iCloud 私有数据库进行。录音从不同步。这些数据存放在你自己的 iCloud 账号里；删除 NodPilot 账号时，已同步的 iCloud 数据也会一并删除。

**账号、每日免费时长与可选资料。** NodPilot 每天提供 120 分钟免费时长。为了执行这个限额，我们的服务器会保留你的账号资料和使用计数——录音时长、录音标识和报告次数——不含会议内容。你也可以为账号添加姓名、手机号、年龄和性别；这四项都是可选的，没有任何一项是使用应用的前提，并且只用于在应用里向你展示。它们绝不会发送给我们使用的 AI 服务商，也不会用于广告。手机号只做格式检查：我们不发送短信、不验证号码，也不用于登录。

**我们使用的第三方服务。** 以下服务商代表我们处理数据，用于让应用和网站正常运行。我们只从你在使用某项功能时的操作中收集这些数据——绝不在后台收集，也绝不从其他应用收集——并且只用于提供该功能。每一家第三方 AI 服务商都被要求对我们的用户数据提供与本隐私政策所述同等或相同的保护，并且没有任何一家会把你的数据用于广告。

- Ollama API（由 Ollama 运营的云端 AI 服务）：为撰写报告、回答问题、翻译以及在你打开联网搜索时执行搜索，接收文字转写、你输入的问题、会议笔记和报告文本，绝不会收到音频。
- 登录与邮件发送服务：通过 Apple 登录、Google 登录和邮箱验证码。
- 云托管与网络基础设施：运行应用、提供网站的服务器与网络。
- Apple iCloud 私有数据库：仅在你打开可选的 iCloud 同步时使用。

各服务商按自己的条款处理数据，我们只发送你所使用功能需要的内容。

**运行/操作日志。** 我们的服务器还会保留带有你账号 ID 的运行/操作日志，仅用于让应用正常运行和排查问题，绝不用于广告或跟踪。

**删除账号和数据。** 在应用里进入「账户」→「删除账号」并确认。删除立即生效，且无法撤销。它会删除你的账号、使用记录和已同步的 iCloud 数据，并清除应用在你 iPhone 上的本地数据。它不会删除你的 Apple 或 Google 账号本身。你也可以发邮件到 [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}})，由我们为你删除账号和数据。

**不出售，不跟踪。** 我们不会出售你的个人数据，也不会将其用于广告。应用内没有广告、跟踪或分析 SDK，不会请求跨其他应用和网站跟踪你，也不会为你建立画像。

**儿童。** NodPilot 不面向 13 岁以下的儿童，我们也不会在知情的情况下收集他们的数据。请联系我们，我们会将其删除。

**早期版本。** 1.0 版本依赖云端转写，并在我们的服务器上保留 30 天的临时历史记录。这些早期功能不属于 NodPilot 2.0。

**联系我们。** 发邮件到 [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}})。
`

export const SUPPORT = `
## English

NodPilot follows a meeting, a lecture or a Live Q&A for you and turns it into notes and reports. These are the questions people ask most about NodPilot 2.0.

**What can I do with NodPilot?** Get live bilingual captions on iPhone (iOS 26 or later), record from your Apple Watch, and turn a session into an instant AI report. You also get 120 free minutes every day.

**When does NodPilot use the microphone, and are recordings uploaded?** The microphone starts only after you tap Start. Recordings stay on your iPhone and are never uploaded.

**How does optional iCloud sync work?** iCloud sync is off by default for every account. If you turn it on in Account settings, the app syncs your text transcripts and AI reports only, through your personal Apple iCloud Private Database. Audio recordings are never synced. Deleting your account also deletes the synced iCloud data.

**How do the daily free minutes work?** You get 120 free minutes every day, and they reset at local midnight on your iPhone. Our servers keep usage counters — recording length, a recording identifier and report counts — with no meeting content.

**How do I delete my account and data?** In the app, go to Account → Delete account and confirm. It immediately and permanently removes your server account and usage data, the app's local data, and any synced iCloud data. You can also email [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}}).

**How do I contact support?** Email [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}}). For how recordings, text and saved content are handled, read the [privacy policy](/privacy).

## 中文

NodPilot 帮你在会议、课堂或现场问答中跟上内容，并整理成笔记和报告。以下是关于 NodPilot 2.0 最常见的几个问题。

**NodPilot 能做什么？** 在 iPhone 上看实时双语字幕（iOS 26 或更高版本），用 Apple Watch 录音，并把一场内容立即整理成 AI 报告。你每天还有 120 分钟免费时长。

**什么时候使用麦克风？录音会上传吗？** 只有在你点「开始」后才会启用麦克风。录音只保存在你的 iPhone 上，不会上传。

**可选的 iCloud 同步如何工作？** iCloud 同步对每个账号默认关闭。如果你在「账户」设置里打开它，应用只同步文字转写和 AI 报告，并且只通过你个人的 Apple iCloud 私有数据库进行。录音从不同步。删除账号时，已同步的 iCloud 数据也会一并删除。

**每天免费时长如何计算？** 你每天有 120 分钟免费时长，在你 iPhone 的本地时间午夜重置。我们的服务器只保留使用计数——录音时长、录音标识和报告次数——不含会议内容。

**如何删除账号和数据？** 在应用里进入「账户」→「删除账号」并确认。它会立即且永久删除你在服务器上的账号和使用数据、应用的本地数据，以及已同步的 iCloud 数据。你也可以发邮件到 [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}})。

**如何联系支持？** 发邮件到 [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}})。录音、文字和保存的内容如何处理，请阅读[隐私政策](/privacy)。
`
