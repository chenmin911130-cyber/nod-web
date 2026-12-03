import { CONSENT_LEAD, CONSENT_USE, CONTACT_EMAIL, TERMS_SERVICE } from './legalCopy'
import { PRIVACY_POLICY } from './site/content'

const privacy = PRIVACY_POLICY.split('{{CONTACT_EMAIL}}').join(CONTACT_EMAIL)

if (!/Transcription runs on the device by default/.test(privacy)) {
  throw new Error('Privacy must say transcription runs on the device by default')
}

if (!/AssemblyAI/.test(privacy)) {
  throw new Error('Privacy must name AssemblyAI as the cloud transcription fallback')
}

if (!/uses the microphone only after you tap Start/.test(privacy)) {
  throw new Error('Privacy must say the microphone starts only after tapping Start')
}

if (!/not for health-related use/.test(privacy)) {
  throw new Error('Privacy must say it is not for health-related use')
}

if (!/转写默认在本机完成/.test(privacy) || !/不涉及健康相关用途/.test(privacy)) {
  throw new Error('Privacy must carry the same 1.0 claims in Chinese')
}

if (/30 days/.test(privacy)) {
  throw new Error('Privacy must not carry the old 30-day retention claim')
}

if (/Keep recording/.test(privacy)) {
  throw new Error('Privacy must not carry the old Keep recording / WAV claim')
}

if (/streamed to AssemblyAI/.test(privacy)) {
  throw new Error('Privacy must not say audio is always streamed to AssemblyAI')
}

if (/DRAFT FOR ARIA/.test(privacy)) {
  throw new Error('Privacy must not publish the internal review banner')
}

if (/interview rehearsal/.test(TERMS_SERVICE)) {
  throw new Error('Terms must not lead with interview rehearsal')
}

if (/hidden prompt in a live interview/.test(CONSENT_USE)) {
  throw new Error('Consent must not position Nodpilot as a live-interview cheat')
}

if (/coming soon/.test(CONSENT_LEAD)) {
  throw new Error('Consent must not advertise Windows desktop as part of this test')
}
