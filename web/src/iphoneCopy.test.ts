import {
  IPHONE_COPY,
  iphoneCopyFor,
  askEntryLabel,
  speakerSuggestText,
  canSwitchWorkspace,
  isListenReadyView,
  readyPreservesCapture,
  listenChipLabel,
  listenChipParts,
  moreMenuEnabled,
  moreSaveRow,
  nativeListenChipOrder,
  notesPageTitle,
  notesChipLabel,
  notesChipParts,
  notesSettingsValue,
  listenClock,
  listenShowsRecClock,
  listenDetectChip,
  listenStatusDot,
  listenControlMode,
  sessionListening,
  notesInChip,
  recClock,
  sameSpokenLine,
  spokenSettingsValue,
  bilingualTapAction,
  showCardTranslation,
  showLineTranslation,
  showLiveTranslation,
  translateFromChip,
  translateSourceName,
  translateSourceTag,
  translateSwapAffordance,
  translateTargetChip,
  translateToChip,
} from './iphoneCopy'
import { listenMetaLine } from './listen'
import { translateLangDisplayName } from './langDisplayNames'
import { watchUiCopy } from './watchCopy'

function eq<T>(got: T, want: T, label: string) {
  if (got !== want) throw new Error(`${label}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`)
}

eq(IPHONE_COPY.saveBannerTitle, 'Save this session?', 'End banner asks to save this session')
eq(IPHONE_COPY.saveRestoreTitle, 'Unsaved', 'History names a pending session Unsaved')
eq(IPHONE_COPY.startTranslate, 'Start voice translation', 'Translate ready CTA is Start voice translation')
eq(IPHONE_COPY.recordingStatus, 'Recording', 'live status is Recording')
eq(IPHONE_COPY.stop, 'End', 'listen control stop label is End')
eq(IPHONE_COPY.translateStatus, 'Listening', 'Translate live status stays Listening')
eq(IPHONE_COPY.translateStop, 'Stop', 'Translate stop capsule stays Stop')
eq(IPHONE_COPY.resume, 'Resume', 'paused listen control is Resume')
eq(IPHONE_COPY.more, 'More', 'PDF/Save/History live in More')
eq(IPHONE_COPY.moreSession, 'This session', 'More sheet names this session')
eq(IPHONE_COPY.moreSaveHint, 'Available when paused or ended', 'disabled Save explains when it unlocks')
eq(IPHONE_COPY.moreSaved, 'Saved', 'kept Save row says Saved')
eq(IPHONE_COPY.moreViewHistory, 'View in History', 'kept Save row points at History')
eq(IPHONE_COPY.meetingNotes, 'Meeting notes', 'Meeting notes page title')
eq(IPHONE_COPY.studyNotes, 'Study notes', 'Lecture notes page title')
eq(notesPageTitle('meeting'), 'Meeting notes', 'meeting notes heading')
eq(notesPageTitle('lecture'), 'Study notes', 'lecture notes heading')
eq(notesPageTitle('interview'), null, 'Live Q&A has no notes page title')
eq(IPHONE_COPY.saveTitle, 'Save to History?', 'Stop asks save only')
eq(IPHONE_COPY.saveBannerTitle, 'Save this session?', 'phone End banner title')
eq(IPHONE_COPY.saveNotNow, 'Not now', 'banner dismisses without discard')
eq(IPHONE_COPY.saveSaving, 'Saving…', 'in-flight keep copy')
eq(IPHONE_COPY.saveFailed, "Couldn't save.", 'keep failed copy')
eq(IPHONE_COPY.saveRetry, 'Retry save', 'failed banner retry')
eq(IPHONE_COPY.saveWaitingSync, 'Waiting to sync', 'native local keep on History')
eq(IPHONE_COPY.saveSavedLine, 'Saved to History', 'ack-only saved line')
eq(IPHONE_COPY.newCompact, '+ New', 'compact Listen New legacy key')
eq(IPHONE_COPY.continueRecording, 'Continue', 'ended sheet Continue')
eq(
  IPHONE_COPY.offlineResumeHint,
  'Back online — tap Continue to keep recording',
  'offline resume hint en',
)
eq(
  iphoneCopyFor('zh').offlineResumeHint,
  '网络已恢复，点继续接着录',
  'offline resume hint zh',
)
eq(IPHONE_COPY.saveCancel, 'Cancel', 'non-native collect cancel')
eq(IPHONE_COPY.keepRecording, 'Continue session', 'iPhone Save sheet continues the session')
eq(
  IPHONE_COPY.keepRecordingHelp,
  'This continues the session. It isn’t saved until you tap Save.',
  'Continue session says nothing is saved until Save',
)
eq(iphoneCopyFor('zh').keepRecording, '继续会话', 'iPhone Save sheet continues the session zh')
eq(
  iphoneCopyFor('zh').keepRecordingHelp,
  '继续这场会话，先不保存。点「保存」后才会进入「历史」。',
  'Continue session zh says nothing is saved until Save',
)
eq(
  IPHONE_COPY.keepRecording.includes('Keep recording'),
  false,
  'Continue session is not the old checkbox label',
)
eq(
  iphoneCopyFor('zh').keepRecording.includes('保留录音'),
  false,
  'Continue session zh is not the old checkbox label',
)
eq(IPHONE_COPY.saveAudioLabel, 'Save audio', 'web checkbox has its own WAV label')
eq(
  IPHONE_COPY.saveAudioLabel.includes('Continue session'),
  false,
  'web WAV checkbox must not be labelled Continue session',
)
eq(
  IPHONE_COPY.saveAudioHelp.includes('30 days'),
  true,
  'web WAV checkbox still says audio stays 30 days',
)
eq(iphoneCopyFor('zh').saveAudioLabel, '保存音频', 'web checkbox WAV label zh')
eq(
  iphoneCopyFor('zh').saveAudioLabel.includes('继续会话'),
  false,
  'web WAV checkbox zh must not be labelled Continue session',
)
eq(listenDetectChip('auto'), 'Auto', 'speech chip is Auto')
eq(listenChipLabel('auto'), 'Auto', 'auto chip is just Auto')
eq(listenChipLabel('en'), 'English', 'pinned listen language')
eq(notesInChip('en'), 'Notes · English', 'notes chip uses Notes · name')
eq(notesChipLabel('en'), 'Notes · English', 'default notes chip is Notes · English')
eq(notesInChip('auto'), 'Notes · Auto', 'auto notes chip is Notes · Auto')
eq(notesInChip('auto', 'ja'), 'Notes · Auto', 'Auto follows speech — chip does not name a bilingual target')
eq(notesInChip('ja'), 'Notes · Japanese', 'concrete notes chip stays Notes · name')
eq(listenChipParts('auto').title, 'Auto', 'listen chip title is just Auto')
eq(notesChipParts('en').title, 'Notes · English', 'notes chip title')
eq(listenChipLabel('auto').includes('听'), false, 'iPhone chrome stays English')
eq(notesChipLabel('en').includes('纪要'), false, 'notes chip stays English')
eq(notesInChip('zh').includes('中文'), false, 'notes chip uses the English language name')
eq(listenClock(8000), '00:08', 'Listen clock is mm:ss')
eq(listenShowsRecClock('listen'), true, 'Meeting / Lecture keep the recording clock')
eq(listenShowsRecClock('translate'), false, 'Translate is not a recording')
eq(listenShowsRecClock('interview'), false, 'Live Q&A is not a recording')
eq(nativeListenChipOrder('meeting').join(','), 'scene,speech,notes', 'meeting chips are Meeting, speech, notes')
eq(nativeListenChipOrder('lecture').join(','), 'scene,speech,notes', 'lecture chips are the same three')
eq(IPHONE_COPY.liveTab, 'Live', 'Live is the stage tab')
eq(IPHONE_COPY.transcriptTab, 'Transcript', 'Transcript keeps the words')
eq(IPHONE_COPY.summaryTab, 'Notes', 'Notes is the notes tab')
eq(IPHONE_COPY.listeningNowLabel, 'Listening now', 'Live content says Listening now')
eq(IPHONE_COPY.keyPoint, 'Key Point', 'Summary still names Key Point')
eq(IPHONE_COPY.actionItem, 'Action Item', 'Summary still names Action Item')
eq(translateTargetChip('en'), '→ English', 'Translate target follows notes')
eq(translateFromChip('auto'), 'Auto-detect', 'Translate from starts unlocked')
eq(translateFromChip('zh'), 'Chinese', 'pinned From uses the language name')
eq(translateToChip('en'), 'English', 'Translate to chip is the language only')
eq(IPHONE_COPY.emptyTranslateTitle, 'Ready to translate', 'Translate empty title is Ready to translate')
eq(IPHONE_COPY.emptyTranslateSub, 'Tap the mic below to speak, or type to translate.', 'Translate empty sub points at mic and typing')
eq(IPHONE_COPY.autoDetectFrom, 'Auto-detect', 'From chip auto label is Auto-detect')
eq(IPHONE_COPY.copyTranslation, 'Copy translation', 'card copy control names the translation')
eq(translateSourceTag({ from: 'en' }), 'EN', 'card badge uses the heard language')
eq(translateSourceTag({ locked: 'zh', heard: 'en' }), 'CH', 'locked From wins the badge')
eq(translateSourceTag({ heard: 'ja' }), 'JA', 'auto From falls back to what was heard')
eq(translateSourceTag({}), 'EN', 'unknown source still shows EN')
eq(translateSourceName({ from: 'en' }), 'English', 'phone card meta uses the language name')
eq(translateSourceName({ locked: 'zh', heard: 'en' }), 'Chinese', 'locked From wins the phone card name')
eq(translateSourceName({ heard: 'ja' }), 'Japanese', 'auto From names what was heard')
eq(translateSourceName({}), '', 'unidentified auto From omits the language name')
eq(translateSwapAffordance({ from: 'auto', heardFrom: null }), 'arrow', 'unlocked auto From is a static arrow')
eq(translateSwapAffordance({ from: 'auto', heardFrom: 'en' }), 'swap', 'heard language turns the arrow into swap')
eq(translateSwapAffordance({ from: 'en', heardFrom: null }), 'swap', 'locked From can swap')
eq(IPHONE_COPY.typeToTranslate, 'Type to translate', 'Translate prompt is Type to translate')
eq(IPHONE_COPY.askEntry, 'Ask', 'Meeting Ask names the question entry')
eq(askEntryLabel('ask'), 'Ask', 'Ask stays Ask whether the field is open')
eq(askEntryLabel('ask', true), 'Ask', 'Ask does not change name when expanded')
eq(askEntryLabel('keyboard'), 'Show keyboard', 'Translate closed names Show keyboard')
eq(askEntryLabel('keyboard', true), 'Hide keyboard', 'Translate open names Hide keyboard')
eq(recClock(724000), 'REC 00:12:04', 'REC is status, not a button')
eq(canSwitchWorkspace({ listening: false }), true, 'Ready can change mode')
eq(canSwitchWorkspace({ listening: true }), false, 'cannot hot-switch while listening')
eq(canSwitchWorkspace({ listening: false, paused: true }), false, 'cannot hot-switch while paused')
eq(showLiveTranslation({ translateOn: true, last: true }), true, 'latest line can show the notes language')
eq(showLiveTranslation({ translateOn: true, last: false }), false, 'older lines stay original only')
eq(showLiveTranslation({ translateOn: false, last: true }), false, 'more-accurate off hides the notes line')
eq(sameSpokenLine('if 75% of their profits go', 'if 75% of their profits go'), true, 'same English is one line')
eq(sameSpokenLine('if 75% of their profits go', '如果利润的 75% 流向那里'), false, 'a real translation stays visible')
eq(
  showLineTranslation({
    translateOn: true,
    native: true,
    original: 'significantly. So, but also having a PE of 6',
    translation: 'significantly. So, but also having a PE of 6',
  }),
  false,
  'Transcript does not paint the same language twice',
)
eq(
  showLineTranslation({
    translateOn: true,
    native: true,
    original: 'significantly. So, but also having a PE of 6',
    translation: '而且市盈率只有 6 也有帮助',
  }),
  true,
  'a different notes language still shows under the transcript',
)
eq(showCardTranslation({ open: false, original: 'Hello', translation: '你好' }), false, 'closed card hides translation')
eq(showCardTranslation({ open: true, original: 'Hello', translation: '你好' }), true, 'open card shows translation')
eq(showCardTranslation({ open: true, original: 'Hello', translation: 'Hello', pending: false }), false, 'open card hides same-language duplicate')
eq(showCardTranslation({ open: true, original: 'Hello', translation: '', pending: true }), true, 'open card shows pending ellipsis')
eq(showCardTranslation({ open: false, bilingual: true, original: 'Hello', translation: '你好' }), true, 'bilingual on shows translation on closed card')
eq(showCardTranslation({ open: false, bilingual: true, original: 'Hello', translation: 'Hello' }), false, 'bilingual on hides same-language duplicate on closed card')
eq(showCardTranslation({ open: false, bilingual: true, original: 'Hello', translation: '', pending: true }), true, 'bilingual on shows pending ellipsis on closed card')
eq(showCardTranslation({ open: false, bilingual: true, original: 'Hello', translation: '', pending: false }), false, 'bilingual on hides empty translation on closed card')
eq(showCardTranslation({ open: false, bilingual: false, original: 'Hello', translation: '你好' }), false, 'bilingual off keeps closed card without translation')
eq(bilingualTapAction(true, false), 'hint', 'Auto notes language shows hint instead of toggling off')
eq(bilingualTapAction(true, true), 'hint', 'Auto notes language shows hint instead of toggling on')
eq(bilingualTapAction(false, false), 'on', 'unlocked tap turns bilingual on')
eq(bilingualTapAction(false, true), 'off', 'unlocked tap turns bilingual off')
eq(IPHONE_COPY.emptyTranscript, 'Waiting for speech…', 'Transcript empty waits for speech')
eq(IPHONE_COPY.fullTranscript, 'Full transcript', 'Transcript header title')
eq(IPHONE_COPY.allCapturedSpeech, 'All captured speech', 'Transcript header subtitle')
eq(IPHONE_COPY.backToLatest, 'Back to latest', 'Transcript jump capsule')
eq(IPHONE_COPY.emptyNotes, 'Start listening', 'Notes empty stays Start listening')
eq(speakerSuggestText('Host', 'Tom'), 'Host is Tom?', 'speaker chip asks to confirm the spoken name')
eq(IPHONE_COPY.listeningEmpty, 'Listening…', 'listening empty stage title is Listening…')
eq(IPHONE_COPY.listeningEmptyHelp, "We'll show what's said here.", 'listening empty stage explains the feed')
eq(IPHONE_COPY.askConversation, 'Ask about this conversation…', 'Live ask placeholder is about this conversation')
eq(IPHONE_COPY.askFollowUp, 'Ask a follow-up…', 'after the first answer the box invites a follow-up')
eq(IPHONE_COPY.askThinking, 'Thinking…', 'pending Live ask card says Thinking…')
eq(IPHONE_COPY.askCouldntAnswer, "Couldn't answer.", 'failed Live ask card names the miss')
eq(IPHONE_COPY.askRetry, 'Retry', 'failed Live ask card offers Retry')
eq(IPHONE_COPY.quickSummarize, 'Summarize 2 min', 'first chip recaps the last 2 minutes')
eq(IPHONE_COPY.quickSummarizeAsk, 'Recap only the last 2 minutes: decisions, owners, and open questions. Keep it short.', '2 min chip asks for a short recap')
eq(IPHONE_COPY.quickActionItems, 'List the action items so far, with who owns each.', 'action-item chip asks with owners')
eq(IPHONE_COPY.quickActionItemsChip, 'List action items', 'Meeting second chip is List action items')
eq(IPHONE_COPY.quickKeyConcepts, 'List the key concepts so far.', 'Lecture chip asks for key concepts')
eq(IPHONE_COPY.quickKeyConceptsChip, 'Key concepts so far', 'Lecture second chip is Key concepts so far')
eq(IPHONE_COPY.readyHelp, 'Tap start to capture, transcribe, and organize your conversation in real time.', 'help stays under Ready to listen')
eq(IPHONE_COPY.readyTitleShort, 'Ready to listen', 'ready stage title has no trailing period')
eq(IPHONE_COPY.readyHelpCapture, "Capture your conversation. We'll organize the rest.", 'ready stage help is the capture line')
eq(IPHONE_COPY.recordingSetup, 'Recording setup', 'scene sheet title')
eq(IPHONE_COPY.notesSheetHelp, 'Notes are written in this language only', 'notes sheet help stays')
eq(spokenSettingsValue('auto'), 'Auto-detect', 'ready spoken row shows Auto-detect')
eq(spokenSettingsValue('zh'), 'Chinese', 'ready spoken row shows the language name')
eq(notesSettingsValue('auto'), 'Auto', 'ready notes row shows Auto')
eq(notesSettingsValue('zh'), 'Chinese', 'ready notes row shows the language name')
eq(IPHONE_COPY.aiNote, 'Your AI listening assistant, ready when you are.', 'closing line is the product line')
eq(IPHONE_COPY.autoNotes, 'Auto notes', 'meta line auto notes segment')
eq(IPHONE_COPY.appliesToNextRecording, 'Applies to next recording', 'ended settings help')
eq(IPHONE_COPY.settingsLocked, 'Settings are locked while recording', 'locked settings toast')
eq(IPHONE_COPY.settingsReadonlyAria, 'Session settings (read-only while recording)', 'meta line aria')
eq(IPHONE_COPY.leaveTitle, 'Start a new session?', 'leave sheet title')
eq(IPHONE_COPY.leaveSubRecording, 'Recording will end first. Your notes stay until you choose.', 'leave sheet while recording')
eq(IPHONE_COPY.leaveSubEnded, "This session isn't saved yet.", 'leave sheet after End')
eq(IPHONE_COPY.leaveSave, 'Save and start new', 'leave save action')
eq(IPHONE_COPY.leaveDiscard, 'Discard and start new', 'leave discard action')
eq(IPHONE_COPY.leaveDiscardHelp, 'This cannot be undone.', 'leave discard is irreversible')
eq(IPHONE_COPY.leaveWaitAnswer, 'Wait for the answer to finish', 'leave save waits for Ask')
eq(IPHONE_COPY.leaveSavedStatus, 'Saved · new session', 'leave save success toast')
eq(
  listenMetaLine({ scene: 'meeting', speakersId: '2', speechLang: 'auto', notesLang: 'zh' }),
  'Meeting · Auto-detect · Chinese notes',
  'Meeting 2 drops the speaker badge',
)
eq(
  listenMetaLine({ scene: 'meeting', speakersId: '3-4', speechLang: 'auto', notesLang: 'zh' }),
  'Meeting · 3–4 · Auto-detect · Chinese notes',
  'Meeting 3–4 keeps the speaker badge',
)
eq(
  listenMetaLine({ scene: 'meeting', speakersId: '5+', speechLang: 'en', notesLang: 'auto' }),
  'Meeting · 5+ · English · Auto notes',
  'auto notes language is Auto notes',
)
eq(
  listenMetaLine({ scene: 'lecture', speakersId: '5+', speechLang: 'auto', notesLang: 'en' }),
  'Lecture · Auto-detect · English notes',
  'Lecture ignores the speaker badge',
)
eq(
  listenMetaLine({ scene: 'interview', speakersId: '2', speechLang: 'auto', notesLang: 'zh', qa: true }),
  'Live Q&A · Auto-detect',
  'Live Q&A omits the notes segment',
)

eq(readyPreservesCapture({ capture: 'off', autoOn: false }), false, 'fresh connect may reset capture on ready')
eq(readyPreservesCapture({ capture: 'listening', autoOn: true }), true, 'live listen keeps capture on ready')
eq(readyPreservesCapture({ capture: 'off', autoOn: true }), true, 'reattach with autoOn keeps capture until phase')

const readyBase = { phone: true, listening: false, paused: false, ended: false, lines: 0, partial: false }
eq(isListenReadyView(readyBase), true, 'phone idle empty session is ready')
eq(isListenReadyView({ ...readyBase, listening: true }), false, 'listening is not ready')
eq(isListenReadyView({ ...readyBase, paused: true }), false, 'paused is not ready')
eq(isListenReadyView({ ...readyBase, ended: true }), true, 'ended with no lines is ready')
eq(isListenReadyView({ ...readyBase, ended: true, lines: 1 }), false, 'ended with a line is not ready')
eq(isListenReadyView({ ...readyBase, lines: 1 }), false, 'lines are not ready')
eq(isListenReadyView({ ...readyBase, partial: true }), false, 'partial is not ready')
eq(isListenReadyView({ ...readyBase, phone: false }), false, 'desktop is not the ready page')
eq(IPHONE_COPY.pausedStatus, 'Paused', 'paused status stays Paused')
eq(IPHONE_COPY.endedStatus, 'Ended', 'ended status is Ended')
eq(listenControlMode({ listening: true, paused: false, ended: true, hasContent: true }), 'recording', 'live chrome wins over ended')
eq(listenControlMode({ listening: false, paused: true, ended: false, hasContent: true }), 'paused', 'paused chrome stays paused')
eq(listenControlMode({ listening: false, paused: false, ended: true, hasContent: true }), 'ended', 'ended with content shows Ended + Start')
eq(listenControlMode({ listening: false, paused: false, ended: true, hasContent: false }), 'ready', 'ended without content stays Start')
eq(listenControlMode({ listening: false, paused: false, ended: true, hasContent: true, variant: 'translate' }), 'ready', 'Translate ignores ended')
eq(listenControlMode({ listening: false, paused: false, ended: false, hasContent: false }), 'ready', 'fresh session is Start')
eq(listenStatusDot({ listening: false, paused: false }), 'standby', 'idle uses the gray standby dot')
eq(listenStatusDot({ listening: true, paused: false }), 'recording', 'live uses the red recording dot')
eq(listenStatusDot({ listening: false, paused: true }), 'paused', 'pause uses the yellow paused dot')
eq(sessionListening({ capture: 'listening' }), true, 'backend listen keeps Listening chrome')
eq(sessionListening({ capture: 'recording' }), true, 'manual record keeps Listening chrome')
eq(sessionListening({ capture: 'off' }), false, 'stopped session shows Start')
eq(sessionListening({ capture: 'paused' }), false, 'Pause leaves the live chrome')

const idleMore = moreMenuEnabled({ hasContent: false, canSave: false })
eq(idleMore.pdf, false, 'idle More grays PDF')
eq(idleMore.save, false, 'idle More grays Save')
eq(idleMore.history, true, 'idle More keeps History on')
eq(idleMore.newSession, false, 'idle More grays New')

const liveMore = moreMenuEnabled({ hasContent: true, canSave: true })
eq(liveMore.pdf, true, 'content lights PDF')
eq(liveMore.save, true, 'unsaved content lights Save')
eq(liveMore.history, true, 'History stays on')
eq(liveMore.newSession, true, 'content lights New')

const savedMore = moreMenuEnabled({ hasContent: true, canSave: false })
eq(savedMore.pdf, true, 'saved session can still export')
eq(savedMore.save, false, 'already saved stays gray')
eq(savedMore.newSession, true, 'saved session can start New')

const liveSaveRow = moreSaveRow({ saved: false, canSave: false })
eq(liveSaveRow.label, 'Save', 'recording Save row stays Save')
eq(liveSaveRow.hint, 'Available when paused or ended', 'recording Save row shows the after-end hint')
eq(liveSaveRow.trailing, '', 'recording Save row has no History trail')
eq(liveSaveRow.disabled, true, 'recording Save row stays disabled')

const readySaveRow = moreSaveRow({ saved: false, canSave: true })
eq(readySaveRow.label, 'Save', 'ended Save row stays Save')
eq(readySaveRow.hint, '', 'ended Save row has no hint')
eq(readySaveRow.disabled, false, 'ended Save row is enabled')

const keptSaveRow = moreSaveRow({ saved: true, canSave: false })
eq(keptSaveRow.label, 'Saved', 'kept Save row says Saved')
eq(keptSaveRow.hint, '', 'kept Save row does not keep the disabled hint')
eq(keptSaveRow.trailing, 'View in History', 'kept Save row trails View in History')
eq(keptSaveRow.disabled, false, 'kept Save row stays tappable')
eq(IPHONE_COPY.uplinkUnavailable, 'Background recording is unavailable. Reopen the app and try again.', 'missing native uplink is a short reopen notice')
eq(IPHONE_COPY.uplinkFailed, 'Background recording could not start. You can still record while the app is open.', 'uplink connect failure keeps foreground recording')

const zh = iphoneCopyFor('zh')
const watchZh = watchUiCopy('zh-Hans')
eq(zh.listenTab, '听写', 'zh Listen tab')
eq(zh.startListening, '开始听写', 'zh start listening')
eq(zh.stop, '结束', 'zh End is 结束 not Watch 停止')
eq(zh.more, '更多', 'zh More')
eq(zh.saveYes, '保存', 'zh Save matches Watch')
eq(zh.saveNotNow, '暂不', 'phone End defer is 暂不')
eq(zh.saveNo, '不保存', 'dialog discard is 不保存')
eq(zh.saveNotNow !== zh.saveNo, true, 'defer and discard differ in zh')
eq(zh.saveSavedLine, '已保存到 History', 'saved line matches Swift savedHistory')
eq(watchZh.save, zh.saveYes, 'phone Save matches watchUiCopy save')
eq(watchZh.dontSave, zh.saveNo, 'dialog discard matches watch dontSave wording')
eq(zh.saveSavedLine !== watchZh.saved, true, 'phone saved line is History not drifted 已同步到手机')
eq(zh.consentPrivacyLink, '隐私政策', 'zh consent privacy link')
eq(zh.consentNoteLink, '同意说明', 'zh consent note link')
eq(zh.notesMetaWord, '笔记', 'zh notes meta word')
eq(
  `${translateLangDisplayName('zh', 'zh')} ${zh.notesMetaWord}`,
  '中文 笔记',
  'zh UI listen meta notes segment',
)
eq(iphoneCopyFor('it').saveYes, 'Salva', 'it overlap Save from Watch')
eq(iphoneCopyFor('it').listenTab, 'Listen', 'it non-overlap falls back to en')
eq(iphoneCopyFor('zh').quickSummarizeAsk, IPHONE_COPY.quickSummarizeAsk, 'model prompt stays English in zh UI')
eq(zh.sceneHelpMeeting, '决定与待办', 'zh scene help meeting')
eq(zh.enhanceOn, '开', 'zh enhance on')
eq(zh.enhanceOff, '关', 'zh enhance off')
eq(zh.accountHelpFeedback, '帮助与反馈', 'zh account help')
eq(IPHONE_COPY.shareApp, 'Share Nodpilot', 'en share app row')
eq(zh.shareApp, '分享 Nodpilot', 'zh share app row')
eq(IPHONE_COPY.shareAppBody.includes('https://nodpilot.com'), true, 'share body includes app link')
eq(zh.toastPaused, '已暂停 · 准备好再继续', 'zh pause toast')
eq(zh.histToday, '今天', 'zh history today')
eq(zh.histUntitled, '未命名', 'zh history untitled')
eq(IPHONE_COPY.moreNew, 'New session', 'moreNew stays en in node tests')
eq(IPHONE_COPY.newShort, 'New', 'en compact New label beside ring')
eq(zh.newShort, '新建', 'zh compact New label beside ring')
eq(
  IPHONE_COPY.speechLockHelp,
  'Only the selected language is transcribed. For mixed languages, choose Auto-detect.',
  'en speech lock help',
)
eq(zh.speechLockHelp, '只转写所选语言；多语言场合请选自动识别。', 'zh speech lock help')

const staleConsent = [
  'Nodpilot transcribes on the device by default',
  'on the device by default',
  'switches to cloud transcription automatically',
  '默认在本机转写',
  '默认在本机',
  '会自动改用云端',
  '任意语言',
]
for (const body of [IPHONE_COPY.consentBody, zh.consentBody]) {
  for (const bad of staleConsent) {
    if (body.includes(bad)) {
      throw new Error(`iPhone consent must not claim all audio goes to AssemblyAI: ${bad}`)
    }
  }
}

const enConsent = [
  'audio in Listen is sent to AssemblyAI for cloud transcription, because Listen uses automatic language detection',
  'whole session',
  'AssemblyAI',
  'specific From language instead of Auto',
  'Auto-detect',
  'language pack is installed',
  'language model',
  'Tell others in the room if they must know',
  'delete a saved session in History',
]
for (const want of enConsent) {
  if (!IPHONE_COPY.consentBody.includes(want)) {
    throw new Error(`en iPhone consent must say where audio goes: missing ${want}`)
  }
}

const zhConsent = [
  '「听写」使用自动语言识别，所以音频会送到 AssemblyAI 进行云端转写',
  '整场会话都走云端',
  'AssemblyAI',
  '「翻译」只有在「从」里选了具体语言',
  '「自动识别」',
  '语言包已安装',
  '语言模型',
  '在场的人需要知情',
  '在「历史」里删除',
]
for (const want of zhConsent) {
  if (!zh.consentBody.includes(want)) {
    throw new Error(`zh iPhone consent must say where audio goes: missing ${want}`)
  }
}

for (const staleLead of [
  'Listen (dictation) always sends',
  'Listen（听写）的音频总是送到云端',
]) {
  if (IPHONE_COPY.consentBody.includes(staleLead) || zh.consentBody.includes(staleLead)) {
    throw new Error(`iPhone consent must not keep the first-commit Listen lead: ${staleLead}`)
  }
}

for (const latinLabel of ['Listen', 'Translate', 'From']) {
  if (zh.consentBody.includes(latinLabel)) {
    throw new Error(`zh iPhone consent must use「听写」/「翻译」/「从」, not ${latinLabel}`)
  }
}

for (const staleDeletion of [
  'delete stored history from Account',
  '账户页删除已存储的历史',
  '可在账户里删除已存记录',
]) {
  if (IPHONE_COPY.consentBody.includes(staleDeletion) || zh.consentBody.includes(staleDeletion)) {
    throw new Error(`iPhone consent must not delete saved sessions from Account: ${staleDeletion}`)
  }
}

console.log('iphoneCopy.test.ts ok')
