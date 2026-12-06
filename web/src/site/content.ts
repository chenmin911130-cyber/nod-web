// Mirrors server/site_content/*.md so the React pages show the same copy as the
// server-rendered /privacy and /support HTML. tests/test_site_pages_content.py
// fails if this file and the server markdown drift apart.

export const PRIVACY_POLICY = `
Last updated: 2026-12-06

## English

**NodPilot 2.0 iPhone app and Apple Watch app (build 154 and later).** Recordings stay on your iPhone and are never uploaded. Speech is transcribed on your iPhone (iOS 26 or later; earlier versions keep the recording without a transcript or report). Apple Watch recordings go straight from your Apple Watch to your iPhone through Apple's Watch connection, not through our servers. To write a report, or to answer a question you ask in Analyze, the app sends the meeting's text transcript (not audio) to our servers, which pass it to DeepSeek hosted on Ollama Cloud (DeepSeek's own API as a fallback); that processing is outside your region, so the text is a cross-border transfer for that purpose only. Our servers do not keep that transcript or the report: the answer goes back to the app and stays on your iPhone. Our servers keep your account details and usage records for the daily free minutes (recording length, an identifier for the recording and report counts, with no meeting content); deleting your account deletes them. Translation in the Translate tab runs on your iPhone. The rest of this policy describes the 1.0 app and the website.

**Optional profile.** In the 2.0 app you can add a name, phone number, age and gender to your account, or skip that step and use every feature without it. All four fields are optional: none of them is needed to use the app. We use them only to show your profile back to you in the app; they are not sent to the AI providers listed below and are not used for advertising. You can edit or clear them at any time from Account, and deleting your account erases them. A phone number is checked for format only: we do not send an SMS, do not verify the number, and do not use it to sign in or to link accounts.

Nodpilot helps you follow a meeting, lecture, or Live Q&A and keep notes. This policy describes how the 1.0 app handles audio, text, and saved content.

**Microphone.** Nodpilot uses the microphone only after you tap Start. If you already started a session, listening can continue while the screen is locked, and a local notice on the device lets you tap to return to the app.

**Audio and transcription.** On iPhone, audio in Listen is sent to AssemblyAI for cloud transcription, because Listen uses automatic language detection, and that applies for the whole session, not only when you tap Start. Listen has no language picker. Translate transcribes on the device only when all of these hold: you pick a specific From language instead of Auto (the Auto-detect choice in the Translate From picker), the system supports it, and the language pack is installed and usable. In every other case — From is Auto, an unsupported device or OS version, a language pack that is not installed, a language that already failed once in this app run, a server kill switch, a capability probe that times out, or an on-device start that fails — Translate sends audio to AssemblyAI as well. If on-device transcription fails partway through a session, that session does not switch to the cloud; the failure is remembered for the rest of the app run, and the next session you start in that language uses AssemblyAI.

**Text and translation.** Text you type to translate runs on the device by default, using the system translation pack. If the pack is missing, or the device or OS cannot translate a language, typed translation falls back to the cloud. Translation of speech in the Translate tab is done on our servers by the language models listed below. Summaries and Q&A answers are generated in the cloud: the text of the session is sent to our servers, where a language model writes the summary and answers your Live Q&A questions.

**Notes and History.** Notes you write and sessions you save appear in History so you can review them later. If you sign in, account and session details support that experience. Non-secret display settings, such as the interface language, stay on the device and only affect what you see.

**Third-party services we use.** These providers process data on our behalf to run the app. None of them is used for advertising.

- AssemblyAI: cloud speech-to-text (audio when cloud transcription is used).
- Ollama Cloud (hosting the DeepSeek deepseek-v4.1-flash model) and DeepSeek (api.deepseek.com, fallback): language models that write summaries, notes and answers and cloud translation; they receive the session text, your questions and any file text you attach.
- Think mode: your question goes to DeepSeek and a web-search provider (Parallel); ask questions can also use web search through Ollama when the model decides it needs current information.
- ElevenLabs: reads translations aloud (the text to be spoken is sent to it).
- Sign-in providers: Sign in with Apple; Google sign-in through our web sign-in (Clerk); email one-time code sent via Resend.
- Hosting and storage: Google Cloud (app servers) and Cloudflare (network and R2 file storage).

These providers handle data under their own terms; we send them only what is needed for the feature you use.

**Where your data is stored and how long.** When you are signed in, text of a session (transcript lines, translations, your questions, AI answers) is written to our servers while the session runs. Notes and attached files you save are stored there too. On-device transcription sends text lines (not a transcript file) to our servers; with cloud transcription audio is also sent. After you sign in, your notes and saved sessions are stored on our servers for History.

Audio: for sessions with cloud transcription, if you are signed in and have agreed to recording, audio is also stored on our servers during the session. If you save the session, the audio is kept with it; if you tap Don't save, it is deleted; sessions you never decide on are discarded automatically once they are about 24 hours old; the cleanup runs when you next open History.

Retention: saved sessions (text, notes and audio) are kept for 30 days from the session start, then deleted automatically; the cleanup runs when you next open History. You can delete a saved session yourself at any time in History.

Settings such as interface language stay on the device; your sign-in token is kept in the device's secure storage.

Typed translation: text you type to translate is translated on the device when the language pack is installed. Otherwise it is sent to our servers and translated by our language-model providers (Ollama Cloud / DeepSeek). Typed translation text is not saved to History and is not written to our logs (we log only its length, the languages and whether it succeeded); a copy may be held in memory for up to 10 minutes to avoid repeat work.

**Deleting your account and data.** In the app, go to Account → Delete account and confirm. It takes effect immediately and cannot be undone. It deletes your saved sessions, notes, exported PDFs, kept audio and usage records on our servers, and removes your email and name from your account (the account is anonymised and you are signed out).

It does not delete your Apple or Google account itself. Some records may remain: feedback messages you sent us, sign-in code records, and limited security/event logs on our servers; email [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}}) and we will remove them on request. Copies held by third-party providers are governed by their terms.

**Data we collect, no selling, no tracking.** This list describes the data our app and servers hold for your account: email address and name (for sign-in and your account, and your email if you send feedback), the phone number, age and gender you may add to your optional profile, user ID, audio, other user content (transcripts, translations, questions, answers, notes, attached files, and text you type to translate), feedback you send, and usage counts (sessions, transcription time, AI usage) for plan limits. All of it is linked to your account, used only to provide the app and support, and not used for tracking. We do not sell your personal data and do not use it for advertising. The app contains no advertising, tracking or analytics SDK and does not ask to track you across other apps and sites. On our website (not the app) we keep simple first-party event counts (event name, page and IP address, not linked to an account) and use Cloudflare for delivery and Clerk for web sign-in. Our servers also keep operation logs that carry your account ID. We use them only to make the app work and to troubleshoot problems, never for advertising or tracking.

**Children.** Nodpilot is not directed to children under 13, and we do not knowingly collect data from them. Contact us and we will delete it.

**Limits.** This policy does not promise that audio or text is confined to the device: on-device transcription and typed translation both have a cloud fallback, and summaries and Q&A are generated in the cloud.

**Contact.** Email [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}}).

## 中文

**NodPilot 2.0 iPhone 应用与 Apple Watch 应用（build 154 及以后）。** 录音只保存在你的 iPhone 上，不会上传。语音在 iPhone 本机转写（需要 iOS 26 或更高版本；更早的版本只保存录音，不生成转写和报告）。Apple Watch 上的录音通过 Apple 的手表连接直接传到你的 iPhone，不经过我们的服务器。生成报告，或回答你在「分析」里提出的问题时，应用会把会议的文字转写（不是音频）发送到我们的服务器，再交给托管在 Ollama Cloud 上的 DeepSeek（DeepSeek 官方接口作为备用）；处理地点不在你所在地区，因此文字会跨境传输，且只用于这一目的。我们的服务器不保存这些转写文字和报告：回答返回应用后保存在你的 iPhone 上。我们的服务器保留你的账户资料和每日免费时长的使用记录（录音时长、录音标识和报告次数，不含会议内容）；删除账户会一并删除。「翻译」页的翻译在 iPhone 本机完成。本政策其余部分说明 1.0 版本应用和网站。

**可选资料。** 在 2.0 应用里，你可以为账号添加姓名、手机号、年龄和性别，也可以跳过这一步，跳过不影响使用任何功能。这四项都是可选的，没有任何一项是使用应用的前提。我们只用它们在你的账号资料里向你展示；不会把它们发送给下面列出的 AI 服务商，也不会用于广告。你可以随时在「账户」里修改或清除，删除账号时会一并删除。手机号只做格式检查：我们不会发送短信、不会验证号码，也不会用它登录或关联账号。

Nodpilot 帮你在会议、课堂或现场问答中跟上内容，并保存笔记。本政策说明 1.0 版本如何处理音频、文字和保存的内容。

**麦克风。** 只有在你点「开始」后，Nodpilot 才会使用麦克风。如果你已经点了「开始」，锁屏后仍可继续听写；设备上会显示一条本地提示，点按可返回应用。

**音频与转写。** iPhone 上，「听写」使用自动语言识别，所以音频会送到 AssemblyAI 进行云端转写。整场会话都走云端，不只是点「开始」的那一刻。「听写」里没有语言选择。「翻译」只有在以下条件全部成立时才在本机转写：「从」里选了具体语言，而不是「自动」（即「翻译」的「从」选项里的「自动识别」）、系统支持、且语言包已安装并可用。其他情况——「从」是「自动」、设备或系统版本不支持、语言包未安装、该语言在本次应用运行中已经失败过一次、服务器端的停用开关、能力探测超时，或本机启动失败——「翻译」的音频也会送到 AssemblyAI。如果本机转写在会话中途出错，这一场不会切换到云端；本次应用运行会记住这次失败，之后你用该语言开始的下一场会走 AssemblyAI。

**文字与翻译。** 你输入要翻译的文字：默认在本机完成，使用系统的翻译语言包。如果语言包缺失，或设备与系统无法翻译某种语言，输入文字的翻译会回退到云端。「翻译」页里语音内容的翻译由我们服务器上使用的语言模型完成（见下方服务商列表）。摘要和问答在云端生成：场次的文字会发送到我们的服务器，由语言模型生成摘要并回答现场问答的问题。

**笔记与历史。** 你写的笔记和保存的场次会出现在「历史」中，方便之后回看。如果你已登录，账户与场次信息用于支持这项功能。界面语言等非机密设置只保存在设备上，仅影响你看到的显示。

**我们使用的第三方服务。** 这些服务商代表我们处理数据，用于运行应用；没有任何一家用于广告。

- AssemblyAI：云端语音转文字（使用云端转写时处理音频）。
- Ollama Cloud（托管 DeepSeek deepseek-v4.1-flash 模型）和 DeepSeek（api.deepseek.com，备用）：语言模型，用于撰写摘要、笔记和回答，以及云端翻译；它们会收到场次文字、你的问题和你附加的文件文字。
- 思考模式：你的问题会发送给 DeepSeek 和一个网页搜索服务（Parallel）；提问时，如果模型判断需要最新信息，也可能通过 Ollama 使用网页搜索。
- ElevenLabs：朗读翻译内容（要朗读的文字会发送给它）。
- 登录方式：通过 Apple 登录；通过我们的网页登录（Clerk）使用 Google 登录；通过 Resend 发送邮箱一次性验证码。
- 托管与存储：Google Cloud（应用服务器）和 Cloudflare（网络与 R2 文件存储）。

这些服务商按各自的条款处理数据；我们只发送所使用功能需要的内容。

**数据存放位置与保存期限。** 登录后，场次的文字（转写行、翻译、你的问题、AI 回答）会在场次进行期间写入我们的服务器。你保存的笔记和附加文件也存放在那里。本机转写只把文字行（不是转写文件）发送到我们的服务器；使用云端转写时还会发送音频。登录后，你的笔记和保存的场次会保存在我们的服务器上，用于历史记录。

音频：使用云端转写的场次，如果你已登录并同意录音，场次进行期间音频也会保存在我们的服务器上。如果你保存该场次，音频会随之一并保留；如果你点「不保存」，音频会被删除；一直未做选择的场次在超过约 24 小时后会被自动丢弃；清理会在你下次打开「历史」时执行。

保存期限：保存的场次（文字、笔记和音频）自场次开始起保留 30 天，之后自动删除；清理会在你下次打开「历史」时执行。你也可以随时在「历史」中自行删除某个保存的场次。

界面语言等设置保存在设备上；登录凭证保存在设备的安全存储中。

你输入要翻译的文字：如果已安装本机语言包，就在本机翻译；否则会发送到我们的服务器，由我们的语言模型服务（Ollama Cloud / DeepSeek）翻译。输入的翻译文字不会保存到历史记录，也不会写入我们的日志（仅记录字数、语言和是否成功）；为避免重复处理，副本最多在内存中保留 10 分钟。

**删除账号和数据。** 在应用里进入「账户」→「删除账号」并确认。删除立即生效，且无法撤销。它会删除我们服务器上你保存的场次、笔记、导出的 PDF、保留的音频和使用记录，并从你的账号中移除邮箱和姓名（账号会被匿名化，你也会退出登录）。

它不会删除你的 Apple 或 Google 账号本身。有些记录可能保留：你发送给我们的反馈、登录验证码记录，以及服务器上有限的安全/事件日志；发邮件到 [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}})，我们会按你的要求删除。第三方服务商保存的副本按其条款处理。

**我们收集的数据，不出售、不跟踪。** 这份清单说明我们的应用和服务器为你的账号保存哪些数据：邮箱地址和姓名（用于登录和账号；如果你发送反馈，也包括你的邮箱）、你可以在可选资料里填写的手机号、年龄和性别、用户 ID、音频、其他用户内容（转写、翻译、问题、回答、笔记、附加文件，以及你输入要翻译的文字）、你发送的反馈，以及用于套餐限额的使用次数（场次、转写时长、AI 使用量）。这些数据都与你的账号关联，仅用于提供应用和支持，不用于跟踪。我们不会出售你的个人数据，也不会将其用于广告。应用内没有广告、跟踪或分析 SDK，也不会请求跨其他应用和网站跟踪你。在我们的网站（不是应用）上，我们会记录简单的第一方事件计数（事件名称、页面和 IP 地址，不与账号关联），并使用 Cloudflare 提供访问、Clerk 处理网页登录。我们的服务器还会保留带有你账号 ID 的运行/操作日志，仅用于让应用正常运行和排查问题，绝不用于广告或跟踪。

**儿童。** Nodpilot 不面向 13 岁以下的儿童，我们也不会在知情的情况下收集他们的数据。请联系我们，我们会将其删除。

**说明。** 本政策不承诺音频或文字只保留在设备上：本机转写和输入文字的翻译都有云端回退，摘要和问答也在云端生成。

**联系我们。** 发邮件到 [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}})。
`

export const SUPPORT = `
## English

Nodpilot helps you follow a meeting, lecture, or Live Q&A and keep notes. This page answers the questions people ask most about the 1.0 app.

**What can I do with Nodpilot?** Choose a mode, tap Start, and follow captions on your phone. You can translate what you hear, write notes, and come back to saved sessions in History.

**When does Nodpilot use the microphone?** Only after you tap Start. If a session has already started, listening can continue while the screen is locked, and a local notice on the device lets you tap to return to the app.

**Where do transcription and translation run?** On iPhone, audio in Listen is sent to AssemblyAI for cloud transcription, because Listen uses automatic language detection, and that applies for the whole session, not only when you tap Start. Listen has no language picker. Translate transcribes on the device only when you pick a specific From language instead of Auto (the Auto-detect choice in the picker), the system supports it, and the language pack is installed; when From is Auto, or when any of these conditions is unmet, Translate sends audio to AssemblyAI as well. A mid-session on-device failure does not switch that session to the cloud; the next session you start in that language uses AssemblyAI. The cloud is also used to generate summaries and Live Q&A answers. Text you type to translate uses an installed on-device language pack; otherwise it is sent to our servers, and it is not saved to History. Translation of speech in the Translate tab is done on our servers by the language models listed in the Privacy Policy.

**Is anything else sent to the cloud?** Yes. Summaries and Live Q&A answers are generated in the cloud by language models: the text of the session is sent to our servers. After you sign in, your notes and saved sessions are stored on our servers for History. Saved sessions are kept for 30 days and then deleted. Interface settings stay on the device. The [privacy policy](/privacy) lists the service providers and explains retention.

**How do I delete my account and data?** In the app, go to Account → Delete account and confirm. It immediately and permanently deletes your saved sessions, notes, exported PDFs, kept audio and usage records, and removes your email and name from your account. You can also delete a single saved session in History. For anything else, such as feedback you sent us, email [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}}).

**How do I contact support?** Email [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}}). For how audio, text, and saved content are handled, read the [privacy policy](/privacy).

## 中文

Nodpilot 帮你在会议、课堂或现场问答中跟上内容，并保存笔记。本页回答 1.0 版本最常见的问题。

**Nodpilot 能做什么？** 选择模式并点「开始」，就能在手机上看到字幕。你可以翻译听到的内容、写笔记，之后在「历史」中回看保存的场次。

**Nodpilot 什么时候使用麦克风？** 只有在你点「开始」后才会使用。如果场次已经开始，锁屏后仍可继续听写；设备上会显示一条本地提示，点按可返回应用。

**转写和翻译在哪里运行？** iPhone 上，「听写」使用自动语言识别，所以音频会送到 AssemblyAI 进行云端转写。整场会话都走云端，不只是点「开始」的那一刻。「听写」里没有语言选择。「翻译」只有在「从」里选了具体语言（不是「自动」）、系统支持、且语言包已安装时才在本机转写；「从」是「自动」（即选项里的「自动识别」），或任一条件不满足时，「翻译」的音频也会送到 AssemblyAI。本机转写在会话中途出错，不会切换到云端；之后你用该语言开始的下一场会走 AssemblyAI。云端还用于生成摘要和现场问答的回答。你输入要翻译的文字，如果已安装本机语言包，就在本机翻译；否则会发送到我们的服务器，且不会保存到「历史」。「翻译」页里语音内容的翻译由我们服务器上使用的语言模型完成（见隐私政策）。

**还有其他内容会发送到云端吗？** 会。摘要和现场问答的回答由语言模型在云端生成：场次的文字会发送到我们的服务器。登录后，你的笔记和保存的场次会保存在我们的服务器上，用于历史记录。保存的场次保留 30 天后删除。界面设置只保存在设备上。服务商和保存期限见[隐私政策](/privacy)。

**如何删除账号和数据？** 在应用里进入「账户」→「删除账号」并确认。它会立即且永久删除你保存的场次、笔记、导出的 PDF、保留的音频和使用记录，并从账号中移除你的邮箱和姓名。你也可以在「历史」中删除单个保存的场次。其他内容（例如你发送给我们的反馈），请发邮件到 [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}})。

**如何联系支持？** 发邮件到 [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}})。音频、文字和保存的内容如何处理，请阅读[隐私政策](/privacy)。
`
