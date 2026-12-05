export const CONTACT_EMAIL = 'hello@nodpilot.com'

export const TERMS_SERVICE =
  'Nodpilot is an AI Listening Assistant for live transcription, notes, captions, and on-the-spot spoken-answer drafts. During this free public test, access is not sold as a paid plan. Features can change while the product is in early access.'

export const CONSENT_LEAD =
  'Nodpilot listens through your browser microphone on the web. iPhone uses the phone mic. Windows desktop with Zoom or Teams system audio is a separate product, not in this public test. Speech is sent to AssemblyAI. Text may be sent to a language model. Other people in the call may not know you are transcribing unless you tell them.'

export const CONSENT_USE =
  'Use AI Listening Assistant to transcribe, take notes, and draft a spoken answer. Do not hide the product from people in the room if the law or the rules require notice.'

export const PRIVACY_AUDIO = `
## Native meeting reports (in-app recording)

Last updated: 2026-12-05. This section covers recording a meeting in the iPhone or Android app, uploading the audio, and getting a report. The sections above still describe the rest of the app.

**Consent before the first upload.** Audio is uploaded for transcription: the app asks for your confirmation on a consent sheet before the first upload of a meeting, and no audio leaves the device until you accept. If you decline, no audio is uploaded, and you can still record with On device only.

**Transcription and reports.** Your audio is sent to AssemblyAI for transcription; AssemblyAI processes it in the United States by default. The transcript goes to our servers, which run on Google Cloud Run in australia-southeast1, and there the DeepSeek model hosted by Ollama writes the report. We use Cloudflare for delivery and Cloudflare R2 to hold the uploaded audio until transcription finishes. This is cross-border processing: audio and text are handled outside your country in the places those providers operate, for example the United States and Australia.

**On device only.** If you choose On device only for a meeting, we receive no audio. Your device sends us the text lines it transcribed so we can write the report; that text is all we get, and no audio is uploaded or stored.

**Retention.** Audio is deleted once transcription finishes, and in every case within 24 hours of upload; audio is also deleted when transcription fails. The report text — the transcript and the generated report — is deleted once the app acknowledges that it has been delivered. If delivery is never acknowledged, the report text is kept for 7 days at most and then deleted.

**Deleting your account.** Account → Delete account in the app immediately deletes the meeting audio, transcripts, reports and usage records we hold on our servers; we then ask AssemblyAI and the model provider to delete the copies they hold. Copies a provider has already written into its own logs may be kept longer under its own terms. Email [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}}) if you want us to confirm what was removed.

**Changing providers.** If we switch to a different transcription or model provider, we will update this policy first and ask for your consent again before the next upload.

## 原生会议报告（应用内录音）

本节更新：2026-12-05。这一节说明在 iPhone 或 Android 应用里录制会议、上传音频并生成报告时我们怎么处理数据；上面各节仍然适用于应用的其他功能。

**首次上传前先征得同意。** 会上传音频用于转写：在你第一次上传某场会议之前，应用会先显示同意页，只有你确认后音频才会离开设备。如果你不同意，就不会上传任何音频，你仍然可以选择「只在设备上」录音。

**转写与报告。** 音频会发送到 AssemblyAI 做云端转写，AssemblyAI 默认在美国处理数据。转写文字会发送到我们部署在 Google Cloud Run（australia-southeast1）的服务器，由 Ollama 托管的 DeepSeek 模型生成报告。我们使用 Cloudflare 提供访问，并用 Cloudflare R2 暂存上传的音频，直到转写完成。这意味着跨境处理：音频和文字会在你所在国家或地区之外处理，例如美国、澳大利亚这些服务商运营的地方。

**只在设备上。** 如果一场会议选择「只在设备上」，我们不会收到音频。设备只把已经转写的文字发给我们用来生成报告；我们收到的就只有这些文字，不会上传或保存音频。

**保存期限。** 音频在转写完成后删除，任何情况下都在上传后 24 小时内删除；转写失败时也会删除。报告文字（转写文字和生成的报告）在应用确认已取回后删除；如果一直没有确认取回，最多保留 7 天后删除。

**删除账号。** 在应用里进入「账户」→「删除账号」会立即删除我们服务器上保存的会议音频、转写文字、报告和使用记录；随后我们会要求 AssemblyAI 和模型服务商删除它们保存的副本。服务商已经写入自身日志的副本可能按其条款保留更久。如果想让我们确认删除了什么，请发邮件到 [{{CONTACT_EMAIL}}](mailto:{{CONTACT_EMAIL}})。

**更换服务商。** 如果以后改用其他转写或模型服务商，我们会先更新本政策，并在下一次上传前重新征得你的同意。
`
