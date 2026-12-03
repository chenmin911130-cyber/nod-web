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
