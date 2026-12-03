// Mirrors server/site_content/*.md so the React pages show the same copy as the
// server-rendered /privacy and /support HTML. tests/test_site_pages_content.py
// fails if this file and the server markdown drift apart.
// Source: nodpilot-app cbd1559 src/listing/PRIVACY_POLICY_DRAFT.md (review
// banners omitted); the support FAQ restates only 1.0 app facts.

export const PRIVACY_POLICY = `
Last updated: 2026-12-03 (draft)

## English

Nodpilot helps you follow a meeting, lecture, or Live Q&A and keep notes. This draft describes how the 1.0 app handles audio, text, and saved content.

**Microphone.** Nodpilot uses the microphone only after you tap Start. If you already started a session, listening can continue while the screen is locked, and a local notice on the device lets you tap to return to the app.

**Audio and transcription.** Transcription runs on the device by default, using the phone's own speech engine. Audio is sent to the cloud only when on-device transcription is unavailable — an unsupported device or OS version, mixed Chinese and English in the same session, or a language pack that is not installed. In those cases Nodpilot switches to cloud transcription automatically; the cloud transcription service Nodpilot uses is AssemblyAI.

**Text and translation.** Translation runs on the device by default, using the system translation pack. If the pack is missing, or the device or OS cannot translate a language, translation falls back to the cloud in the same way. Summaries and Q&A answers are generated in the cloud: the text of the session is sent to our servers, where a language model writes the summary and answers your Live Q&A questions.

**Notes and History.** Notes you write and sessions you save appear in History so you can review them later. If you sign in, account and session details support that experience. Non-secret display settings, such as the interface language, stay on the device and only affect what you see.

**What this draft does not claim.** This draft is not for health-related use, and it makes no performance guarantees. It does not promise that audio or text is confined to the device: on-device transcription and translation both have a cloud fallback, and summaries and Q&A are generated in the cloud.

## 中文

Nodpilot 帮你在会议、课堂或现场问答中跟上内容，并保存笔记。本草案说明 1.0 版本如何处理音频、文字和保存的内容。

**麦克风。** 只有在你点「开始」后，Nodpilot 才会使用麦克风。如果你已经点了「开始」，锁屏后仍可继续听写；设备上会显示一条本地提示，点按可返回应用。

**音频与转写。** 转写默认在本机完成，使用手机自带的语音引擎。只有当本机转写不可用时（设备或系统版本不支持、同一场次中英混合、语言包未安装），音频才会发送到云端；此时 Nodpilot 会自动改用云端转写。Nodpilot 使用的云端转写服务是 AssemblyAI。

**文字与翻译。** 翻译默认在本机完成，使用系统的翻译语言包。如果语言包缺失，或设备与系统无法翻译某种语言，翻译会以同样的方式回退到云端。摘要和问答在云端生成：场次的文字会发送到我们的服务器，由语言模型生成摘要并回答现场问答的问题。

**笔记与历史。** 你写的笔记和保存的场次会留在「历史」中，方便之后回看；如果你已登录，账户与场次信息用于支持这项功能。界面语言等非机密设置只保存在设备上，仅影响你看到的显示。

**本草案不作出的承诺。** 本草案不涉及健康相关用途，也不保证识别或翻译的表现；它不承诺音频或文字只保留在设备上：本机转写和翻译都有云端回退，摘要和问答也在云端生成。正式上线文案以 Aria 审核后的隐私政策为准。
`

export const SUPPORT = `
## English

Nodpilot helps you follow a meeting, lecture, or Live Q&A and keep notes. This page answers the questions people ask most about the 1.0 app.

**What can I do with Nodpilot?** Choose a mode, tap Start, and follow captions on your phone. You can translate what you hear, write notes, and come back to saved sessions in History.

**When does Nodpilot use the microphone?** Only after you tap Start. If a session has already started, listening can continue while the screen is locked, and a local notice on the device lets you tap to return to the app.

**Where do transcription and translation run?** Both run on the device by default. The cloud is used to generate summaries and Live Q&A answers. When on-device transcription is unavailable — an unsupported device or OS version, mixed Chinese and English in the same session, or a language pack that is not installed — Nodpilot switches to cloud transcription automatically using AssemblyAI. Translation falls back to the cloud in the same way when the system translation pack is missing or the device cannot translate a language.

**Is anything else sent to the cloud?** Yes. Summaries and Live Q&A answers are generated in the cloud: the text of the session is sent to our servers, where a language model writes the summary and answers your questions. Notes, saved sessions, and account details (if you sign in) support History. Non-secret display settings such as the interface language stay on the device.

**Is Nodpilot for health-related use?** No. Nodpilot is not for health-related use and makes no performance guarantees. Audio and text are not promised to stay only on the device, because on-device transcription and translation both have a cloud fallback.

**How do I contact support?** Email [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}}). For how audio, text, and saved content are handled, read the [privacy policy](/privacy).

## 中文

Nodpilot 帮你在会议、课堂或现场问答中跟上内容，并保存笔记。本页回答 1.0 版本最常见的问题。

**Nodpilot 能做什么？** 选择模式并点「开始」，就能在手机上看到字幕。你可以翻译听到的内容、写笔记，之后在「历史」中回看保存的场次。

**Nodpilot 什么时候使用麦克风？** 只有在你点「开始」后才会使用。如果场次已经开始，锁屏后仍可继续听写；设备上会显示一条本地提示，点按可返回应用。

**转写和翻译在哪里运行？** 默认都在本机完成。云端用于生成摘要和现场问答的回答。只有当本机转写不可用时（设备或系统版本不支持、同一场次中英混合、语言包未安装），Nodpilot 才会自动改用云端转写，使用的服务是 AssemblyAI。如果系统翻译语言包缺失，或设备无法翻译某种语言，翻译也会以同样的方式回退到云端。

**还有其他内容会发送到云端吗？** 会。摘要和现场问答的回答在云端生成：场次的文字会发送到我们的服务器，由语言模型生成摘要并回答你的问题。笔记、保存的场次，以及登录后的账户信息用于支持「历史」。界面语言等非机密设置只保存在设备上。

**Nodpilot 是否用于健康相关用途？** 不是。Nodpilot 不涉及健康相关用途，也不保证识别或翻译的表现。它不承诺音频或文字只保留在设备上，因为本机转写和翻译都有云端回退。

**如何联系支持？** 发邮件到 [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}})。音频、文字和保存的内容如何处理，请阅读[隐私政策](/privacy)。
`
