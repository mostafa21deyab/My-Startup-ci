'use strict';
// The Workspace in the concept design (#100): the shared header (/ui.js: EN/DE and theme, kept per device), the
// sidebar shell, and each view's words in the viewer's language. Every read route gets `?lang=`, so what the server
// writes follows the same switch (#96); a language switch fetches again and redraws without a reload.
// Colour rule: badge tones are neutral unless a warning ('warn', amber), a fault ('fault', red) or model output
// ('model', blue).
const E = window.Embodiq;
const t = (...args) => E.t(...args);
E.words({
  en: {
    skip: 'Skip to workspace', wsName: 'Operations workspace', wsSub: 'Local · shared workflow', wsNav: 'Workspace navigation',
    machines: 'Machines', liveBoard: 'Live board', recordedLink: 'Recorded source events', localLabels: 'Local labels · no authentication',
    actingAs: 'Acting as', actorAria: 'Local actor label', actorPlaceholder: 'Your local label', sync: 'Sync reports', refresh: '↻ Refresh',
    loadingEvidence: 'Loading recorded evidence…', close: 'Close', closeInspection: 'Close evidence inspection',
    v_overview: 'Overview', v_incidents: 'Incidents', v_warnings: 'Warnings', v_agents: 'Agents', v_plans: 'Plans',
    v_checklists: 'Checklists', v_notifications: 'Notifications', v_recorded: 'Recorded imports',
    k_fault: 'Fault reported', k_coverage: 'Missing coverage', k_rule: 'Rule interpretation', k_quality: 'Quality review',
    s_open: 'open', s_acknowledged: 'acknowledged', s_resolved: 'resolved', w_open: 'open', w_closed: 'closed',
    timeUnavailable: 'Time unavailable', localWorkflow: 'Local workflow', recordedHistory: 'Recorded history',
    inference: 'Inference', observation: 'Observation', newEpisode: 'New monitored episode',
    demoMetadata: 'Demo metadata', locationNone: 'Location not configured', version: n => 'Version ' + n,
    truncated: 'Evidence response truncated. Some records are omitted; narrow the window in the detailed evidence view. Missing rows do not prove an event did not occur.',
    // incidents
    incidentsTitle: 'Team incidents', incidentsIntro: 'Review collected facts and respond as a shared team. Detection settings are in Agents.',
    syncAttached: 'History stays recorded. New monitored reports may notify configured stakeholders.',
    syncFirst: 'Sync reports to attach this dataset. Existing reports import as recorded history.',
    syncMore: 'More reports remain · sync the next bounded page.', recordedEventsLink: 'Recorded source events ↗',
    attachSummary: 'Dataset attachment', attachText: 'Replacement files require a new recorded generation. Old references stay unavailable.',
    attachButton: 'Attach as new recorded dataset', inboxIncidents: 'Team incident inbox', searchIncidents: 'Search incidents',
    searchIncidentsHint: 'Search incidents or sources…', incidentStatus: 'Incident status', allStatuses: 'All statuses',
    selectedIncident: 'Selected team incident', nIncidents: n => n + ' incidents', noMatchingIncidents: 'No matching team incidents.',
    notInInbox: 'Incident not in this inbox', noIncidents: 'No saved incidents yet',
    notInInboxText: 'Clear filters or choose an incident. Direct links remain available after reopening.',
    noIncidentsText: 'Use Sync reports to import recorded history and process new reports. A stopped report alone does not establish failure.',
    loadingIncident: 'Loading incident…', sourceFacts: 'source facts', ruleFacts: 'declared simulator interpretation',
    whatHappened: 'What happened', eventLog: 'Event log', supporting: 'Supporting source records',
    collectionRecord: 'Collection record', report: 'Report', responseTeam: 'Response team',
    stakeholdersNone: 'Stakeholder recipients not configured', sharedOwnership: 'Shared ownership · local actor labels',
    observedRecovery: 'Observed recovery', recoveryReported: 'Recovery reported', unconfirmed: 'Unconfirmed',
    gapRecovered: '. Earlier missing coverage remains unknown.', clearingRecorded: '. A usable clearing report was recorded.',
    noClearing: 'No supported clearing report has been synchronized.', recoverySeparate: 'Recovery and team resolution are separate.',
    teamResponse: 'Team response', status: 'Status', statusAria: 'Team incident status', outcomeNote: 'Outcome note',
    outcomeNoteAria: 'Resolution outcome note', requiredToResolve: 'Required to resolve',
    confirmedOptional: 'Confirmed cause · optional', tickNothing: 'Tick nothing to resolve with no cause found.',
    saveResponse: 'Save team response', usesLabel: 'Uses your local label above. Conflicting changes require review.',
    responsePlan: 'Incident response plan', planChecklist: 'Shared checklist progress is saved separately from observed recovery and resolution.',
    planReady: 'An applicable approved source is available for review.', openPlan: 'Open response plan →',
    sourceIdentity: 'Source identity', datasetVerified: id => 'Dataset ' + id + ' · exact report signatures are verified on inspection.',
    tickOneCorrection: 'Tick at least one cause for the correction.',
    // takeover and prior warning (ADR 0008)
    takeoverTag: 'Warning episode, then this stop',
    takeoverText: 'This record opened as a warning episode. The station stopped while it was open, so it became this incident episode. What it held before the stop is kept, marked "before the stop".',
    priorStands: 'That warning episode stays closed; its outcome stands as recorded.',
    // warnings
    warningsTitle: 'Warning episodes', warningsIntro: 'An early warning opens a warning episode: the machine may stop. Read why and ask questions before the stop. It stays open until a person closes it with an outcome.',
    inboxWarnings: 'Warning episode inbox', searchWarnings: 'Search warnings', searchWarningsHint: 'Search warnings or machines…',
    selectedWarning: 'Selected warning episode', nWarnings: n => n + ' warning episodes', noWarningsListed: 'No warning episodes.',
    noWarnings: 'No warning episodes yet', noWarningsText: 'An early warning on a machine opens one. A warning is a forecast, not a reported state.',
    loadingWarning: 'Loading warning episode…', forecastUnavailable: 'Forecast unavailable', whenOpened: 'When it opened', now: 'Now',
    forecastNoRead: 'Forecast unavailable: its inferences cannot be read.', closedBy: who => 'Closed by ' + who,
    closeTitle: 'Close this warning episode', outcome: 'Outcome', note: 'Note', outcomeAria: 'Outcome note',
    requiredOther: 'Required for Other', confirmedRequired: 'Confirmed cause · required when fixed',
    closeButton: 'Close warning episode', closeUses: 'Uses your local label above. The forecast clearing does not close it.',
    pValue: p => 'conformal p-value ' + p + ' (not the chance this is the cause)',
    namedAtOpen: 'Named when the warning opened, from the evidence up to then. Inferred; not a confirmed cause.',
    likelyNotNamed: 'Likely cause · not named', warningEyebrow: 'Warning episode · may stop',
    forecastNotState: 'What happened · a forecast, not a reported state', reportN: n => 'Report #' + n,
    tickOneFixed: 'Tick at least one cause: a fixed warning needs its confirmed cause.',
    // confirmed cause
    other: 'Other', otherCause: 'Other cause', otherHint: 'Describe what failed', fix: 'Fix', fixHint: 'What was done',
    minutes: 'Time taken (minutes)', current: 'Current', correctedBy: n => 'Corrected by #' + n, record: n => 'Record #' + n,
    corrects: n => ' · corrects #' + n, fixLine: (fix, min) => 'Fix: ' + fix + ' · ' + min + ' min', reason: r => 'Reason: ' + r,
    confirmedNone: 'None recorded. Resolved with no cause found.', confirmedCause: 'Confirmed cause',
    confirmedHuman: 'Confirmed cause · human record', earlierRecords: n => 'Earlier records (' + n + ')',
    correctCause: 'Correct confirmed cause', correctionKeeps: 'Saves a new linked record. The original is kept.',
    correctionReason: 'Reason', correctionReasonAria: 'Correction reason', correctionHint: 'Why the record was wrong',
    saveCorrection: 'Save correction',
    // inferences
    deviationsTitle: 'Deviations from the healthy baseline', noDeviation: 'No band deviation held when it opened.',
    reportsRange: (a, b) => 'reports #' + a + '–#' + b,
    deviationsNote: 'Inferred from the evidence when this incident opened; not a reported state.',
    availabilityNone: 'Throughput, forecasts and production orders are unavailable. No order or capacity inputs are configured.',
    availabilityRuns: label => 'Early warning runs: ' + label + '. Throughput and production orders are unavailable. No order or capacity inputs are configured.',
    hAhead: h => h + ' h ahead', warningNote: 'Forecast from the stroke times reported before this incident; not a reported state.',
    caseMemory: 'Case memory', matchesCase: n => 'Matches case #' + n, minutesShort: m => m + ' min',
    episodeOpened: when => 'episode opened ' + when, distance: d => 'distance ' + d,
    casesDisagree: 'The close cases disagree: ', similarEpisode: 'Similar episode · no cause found last time',
    noClose: 'No earlier episode on this station is close enough.', noFingerprint: 'No fingerprint: too few reports before this episode.',
    fallbackTo: why => ' · fallback: ' + why, tspulseNotLoaded: 'TSPulse not loaded',
    caseNote: 'Compared only with episodes the team had recorded before this one opened. Inferred from the evidence; not a confirmed cause.',
    firstChecks: title => 'Generic first checks · ' + title, approvedSop: (id, v) => 'Approved SOP ' + id + ' v' + v,
    noFirstChecks: 'No approved generic first-checks SOP applies here. Ask the response team for a suitable approved source.',
    inferredNotConfirmed: 'Inferred from the evidence; not a confirmed cause.',
    pValueTitle: 'Conformal p-value: how typical this evidence is of the incidents of that known cause the model was calibrated on. Not the chance that this is the cause.',
    belowLevel: ' · the most supported cause; below the confidence level', sharedCause: s => ' · one shared cause for ' + s,
    and: ' and ', noKnownCause: 'No known cause reaches this confidence level.',
    notReported: s => 'Not reported here: ' + s + '. Named from the other signals.',
    // explanation and follow-up questions
    explanationTitle: 'Incident explanation', followUps: 'Follow-up questions', packOnly: 'From this evidence pack only',
    yourQuestion: 'Your question', ask: 'Ask', askAbout: episode => 'Ask about this ' + episode,
    warningEpisode: 'warning episode', incidentEpisode: 'incident episode', answering: 'Answering from the evidence pack…',
    notAnswered: 'Follow-up question not answered. ', openEvidence: id => 'Open evidence #' + id,
    followUpNote: episode => 'Answers use only this ' + episode + '\'s evidence pack and SOP. The local model gets no tools and cannot change anything. Code checks every number, unit, component, cause, step and evidence ID; an answer that fails is not shown.',
    // safety steps and errors (owner, 2026-11-28)
    safety: 'Safety', error: 'Error',
    // investigation
    investigation: 'Investigation', ready: 'Ready', notConfigured: 'Not configured', inProgress: 'Investigation in progress',
    runNew: 'Run new investigation', run: 'Run investigation', runFacts: (s, r, n) => s + ' · ' + r + ' model rounds · ' + n + ' reads',
    noRun: 'No investigation has run for this incident.', reportActivity: 'Report & activity →',
    readOnlyRun: 'Only the selected incident snapshot and applicable approved procedures can be read. Source text cannot grant permissions.',
    progressUnavailable: 'Investigation progress unavailable. ',
    // overview
    overviewTitle: 'Operations overview', overviewIntro: 'Configured assets, current reported state and saved team follow-up.',
    needsAttention: 'Needs team attention', openOrAck: n => 'Open or acknowledged · ' + n + ' total incidents',
    recoveredOpen: 'Recovered · follow-up open', recoveryNotResolve: 'Observed recovery does not resolve team work',
    stepsRemaining: 'Checklist steps remaining', stepsAcross: (n, u) => 'Remaining steps across ' + n + ' checklists · ' + u + ' unread alerts',
    countsUnavailable: 'Workflow counts unavailable.', reviewDetection: 'Review detection & automatic allowance →',
    openIncidents: 'Open team incidents →', dataAvailability: 'Data availability',
    configuredAsset: 'Configured asset', unconfiguredSource: 'Unconfigured observed source', fictionalDemo: ' · FICTIONAL DEMO',
    machine: s => 'Machine: ' + s, collection: s => 'Collection: ' + s, unknown: 'Unknown', statusUnavailable: 'Status unavailable',
    awaiting: 'Awaiting current monitored evidence.', teamIncidents: 'Team incidents →', noAssets: 'No assets configured',
    noAssetsText: 'Configure asset names and locations on the server. Unreported assets remain unknown.',
    // notifications
    notificationsTitle: 'Notifications', notificationsIntro: 'Facts-first local notifications for configured stakeholders. No external messages are sent.',
    read: 'Read', unread: 'Unread', readBy: who => 'Read by ' + who, markRead: 'Mark read',
    investigationStatus: s => 'Investigation: ' + s, readReport: 'Read report & activity →', noNotifications: 'No notifications',
    noNotificationsText: 'Recorded imports do not send live alerts. Configure stakeholder labels and sync new monitored reports to receive local notifications.',
    // current assessment
    currentAssessment: 'Current assessment', machineUnknown: 'Machine unknown', separate: 'Separate from recorded history',
    noLiveStatus: 'No monitored collection status available. Current machine state is unknown.', outOfDate: 'Status out of date',
    liveExpires: 'Live status expires after six seconds. Historical recovery does not close a workflow incident.',
    // page messages
    evidenceUnavailable: 'Source evidence unavailable. Saved workflow remains accessible; source citations must verify before inspection.',
    workflowUnavailable: 'Saved workflow unavailable. ', investigatorUnavailable: 'Investigator status unavailable. ',
    evidenceFailed: 'Evidence unavailable. Check the database and selected window, then retry.',
    notRefreshed: ' Previously displayed history has not refreshed.', newUpdates: 'New workflow updates · Refresh when ready',
    actorFirst: 'Enter your local actor label above before recording a team action.', requestFailed: 'Request failed',
    verified: 'Verified source evidence', frozenContext: 'Frozen investigation context & report',
    retainedSource: 'Retained procedure source snapshot', readingSource: 'Reading source…', updated: at => 'updated ' + at,
    watch_off: 'Off', watch_detection_only: 'Detection only', watch_automatic: 'Automatic investigations enabled',
    watch_automatic_unavailable: 'Automatic investigation unavailable', watch_unavailable: 'Unavailable',
    // agents (#101): model workers, detection and automatic investigation, investigations
    agentsTitle: 'Investigation agent', agentsIntro: 'Bounded, read-only investigation of a saved incident. Human response stays separate.',
    localModel: name => 'Local model ' + name,
    limits: (r, n, s, c, p) => r + ' rounds · ' + n + ' reads · ' + s + 's · ' + c + ' concurrent / ' + p + ' pending maximum',
    inboxAgents: 'Investigation incident inbox', searchIncidentsShort: 'Search incidents…', selectedInvestigation: 'Selected investigation',
    noRuns: 'No runs', savedIncident: 'Saved incident', incidentFacts: 'Incident & source facts →',
    r_queued: 'queued', r_running: 'running', r_completed: 'completed', r_failed: 'failed', r_interrupted: 'interrupted',
    workersTitle: 'Model workers', workersIntro: 'One server thread per model layer. An error that cleared shows its count and last time.',
    ws_running: 'Running', ws_error: 'Error', ws_stopped: 'Stopped', noWorkers: 'No model layer runs on this server.',
    errorsSeen: (n, at) => n + ' errors seen' + (at ? ' · last ' + at : ''),
    watchUnavailable: 'Detection settings unavailable.', watchTitle: 'Detection & automatic investigation',
    watchReads: (n, s) => 'Detection reads up to ' + n + ' new collected records every ' + s + 's, including when this browser is closed. Existing history stays recorded.',
    watchEnabled: 'Watch new collected events', watchAutomatic: 'Automatically investigate new eligible live episodes',
    watchLimit: 'Total automatic attempt allowance', watchSave: 'Save watch settings',
    watchUsed: (u, r, l) => u + ' attempts used · ' + r + ' remaining · ' + l + ' total. Failures and interrupted attempts consume allowance. Manual starts use the shared queue and remain available when configured.',
    watchNote: 'Enabling excludes earlier events. Allowance persists across restarts and toggles; increasing it permits future episodes. No automatic retries.',
    lastSync: at => 'Last sync: ' + at, noSync: 'No background sync in this session.',
    watchReplaced: ' · explicit attachment is required for replaced evidence.',
    attempts: n => 'Automatic attempt receipts · ' + n, attemptLink: 'Incident investigation',
    attemptDispatched: 'Attempt dispatched; see persisted run status', attemptClaimed: 'Claim retained; no automatic retry',
    noAttempts: 'No automatic attempts.',
    explanationWritten: 'Incident explanation written', modelPassed: 'The local model\'s text passed the check and is shown.',
    templateShown: 'The template is shown.', modelText: 'Model text', template: 'Template',
    explanationFacts: (pack, model, template, s) => 'Evidence pack ' + pack + ' · checks passed: local model ' + model + ', template ' + template + ' · ' + s + ' s',
    scopedEvidence: id => 'Scoped evidence #' + id, causeUnresolved: 'Physical cause remains unresolved.',
    unverified: 'Model text is an unverified interpretation. Citations verify the source reference, not a claimed physical cause.',
    modelReport: 'Model report', interpretation: 'Interpretation', findings: n => 'Evidence-linked findings · ' + n,
    hypotheses: n => 'Unverified hypotheses · ' + n, unresolvedMissing: 'Unresolved causes & missing evidence',
    suggestedSteps: n => 'Suggested approved-source steps · ' + n, fictionalOnly: 'FICTIONAL DEMO ONLY',
    awaitingReview: 'Awaiting human review and action. Open the response plan to review current applicability and create or update a checklist.',
    noProposed: 'No approved-source steps proposed. Review procedure suitability with the response team.',
    reviewPlan: 'Review response plan →', readActivity: n => 'Read activity · ' + n + ' receipts', noReads: 'No scoped reads recorded.',
    constraintsHistory: 'Evidence constraints & run history', inspectContext: 'Inspect frozen context & report',
    frozenNote: 'Context was frozen when this run started. New reports and later procedure changes require human review or a new run.',
    inspectPrevious: 'Inspect previous run',
    // plans and checklists (#101)
    plansTitle: 'Incident response plans', plansIntro: 'Review the response, procedure source and shared progress for each saved incident.',
    checklistsTitle: 'Shared incident checklists', checklistsIntro: 'Apply a suitable approved source and record shared step progress with your local actor label.',
    inboxPlans: 'Response plan inbox', searchPlansHint: 'Search response plans…', selectedPlan: 'Selected response plan',
    stepsComplete: (c, n) => c + '/' + n + ' steps complete', noChecklistReview: 'No checklist · review procedure source',
    sourceReady: 'Source ready for review', procedureNeeded: 'Procedure needed', procedureVersion: (id, v) => id + ' / version ' + v,
    incidentResponse: team => 'Incident response · ' + team, teamStatus: s => 'Team: ' + s, incidentLog: 'Incident & event log ↗',
    sharedChecklistLink: 'Shared checklist →', responsePlanLink: 'Response plan →', sharedTeam: 'Shared response team',
    recoveryLine: r => 'Observed recovery: ' + r + '. Checklist completion does not resolve this incident.',
    catalogRetained: ' The retained source snapshot and shared progress remain available.',
    appliedSnapshot: 'Applied procedure snapshot', declaredApproved: 'Source-declared approved',
    titleVersion: (title, v) => title + ' · version ' + v, inspectRetained: 'Inspect retained procedure source',
    provenance: 'Source provenance & checklist details', createdBy: (who, when, v) => 'Created by ' + who + ' · ' + when + ' · Checklist version ' + v,
    catalogMatches: 'Current catalog matches this saved source signature.',
    catalogState: state => 'Current catalog source ' + state + '. These steps retain the originally applied source/version; review the change with the team.',
    cat_changed: 'changed', cat_unavailable: 'unavailable', sharedChecklist: 'Shared checklist', ofComplete: (c, n) => c + ' of ' + n + ' complete',
    stepSource: (section, id) => 'Source ' + section + ' · ' + id, lastAction: (who, when) => 'Last action: ' + who + ' · ' + when,
    sharedState: 'Shared state', stateFor: id => 'State for ' + id, saveStep: 'Save step',
    'st_pending': 'Pending', 'st_in-progress': 'In progress', 'st_complete': 'Complete',
    teamActivity: (n, cut) => 'Team activity · ' + n + ' actions' + (cut ? ' (latest 100)' : ''),
    createdFromSource: 'Created checklist from the approved source snapshot', reviewSources: 'Review applicable approved sources',
    noChecklistYet: 'No checklist created', fictionalNoApproval: 'FICTIONAL DEMO ONLY · no real-machine approval',
    readSource: 'Read source instructions & applicability', createChecklist: 'Create shared checklist',
    reviewTask: 'Review task for the response team', fictionalMatching: 'Fictional instructions only apply to matching sources explicitly configured as demo metadata.',
    // recorded source events (#101)
    recordedTitle: 'Recorded imports', recordedIntro: 'Inspect source events and their supporting evidence before using the saved team workflow.',
    inboxRecorded: 'Recorded event inbox', searchRecorded: 'Search recorded events', searchRecordedHint: 'Search events or sources…',
    eventType: 'Event type', allEvents: 'All events', selectedRecorded: 'Selected recorded event', nEvents: n => n + ' events',
    noMatchingRecorded: 'No matching recorded events.', noSourceEvents: 'No source events available.',
    notInWindow: 'Recorded event not in this window', notInWindowText: 'Choose an event from the inbox or inspect another evidence window.',
    noFilterMatch: 'No events match these filters', noFilterMatchText: 'Clear the search or choose another event type.',
    emptyWindow: 'No recorded events in this window', emptyWindowText: 'A stopped report alone does not establish failure. Choose another evidence window to inspect more history.',
    noDatabase: 'Evidence database not found', noDatabaseText: 'Start collection or choose a saved database when launching the dashboard. Inspection has not created a database.',
    openDetailed: 'Open detailed evidence →', q_absent: 'Quality absent', q_good: 'Good quality', q_uncertain: 'Uncertain quality', q_bad: 'Bad quality',
    c_coverage_interrupted: 'Coverage interruption detected', c_collector_stopped: 'Collector stopped', c_collector_started: 'Collection started',
    c_subscribed: 'Subscription restored', c_connection_started: 'Connection attempt started', c_collector_heartbeat: 'Collector monitoring record',
    logCollection: 'Collection', recordedEvent: when => 'Recorded event · ' + when, fullTimeline: 'Full timeline ↗',
    inspectReport: id => 'Inspect report #' + id + ' →', gapBefore: 'Gap began before this window. See the full timeline for its boundary.',
    moreRecords: n => n + ' more supporting records →', evidenceNext: 'Evidence and next action', likelyExplanation: 'Likely explanation',
    declaredRule: 'Declared rule interpretation', physicalUnresolved: 'Physical cause unresolved', missingEvidence: 'Missing evidence',
    restoredAt: at => 'Subscription restored ' + at + '. The earlier gap remains unknown.', nextAction: 'Next action',
    reviewRecords: 'Review the supporting records', qualityLink: 'Quality, timestamps & decoded reports ↗',
    recordedTeam: 'This is a recorded event. Open Team incidents to use the saved shared workflow.', investigatorOff: 'Investigator not configured',
  },
  de: {
    skip: 'Zum Arbeitsbereich springen', wsName: 'Betriebsarbeitsbereich', wsSub: 'Lokal · gemeinsamer Ablauf', wsNav: 'Navigation im Arbeitsbereich',
    machines: 'Maschinen', liveBoard: 'Live-Tafel', recordedLink: 'Aufgezeichnete Quellereignisse', localLabels: 'Lokale Namen · keine Anmeldung',
    actingAs: 'Handelnd als', actorAria: 'Lokaler Name', actorPlaceholder: 'Ihr lokaler Name', sync: 'Meldungen abgleichen', refresh: '↻ Aktualisieren',
    loadingEvidence: 'Aufgezeichnete Evidenz lädt…', close: 'Schließen', closeInspection: 'Evidenzprüfung schließen',
    v_overview: 'Übersicht', v_incidents: 'Störungen', v_warnings: 'Warnungen', v_agents: 'Agenten', v_plans: 'Pläne',
    v_checklists: 'Checklisten', v_notifications: 'Benachrichtigungen', v_recorded: 'Importierte Aufzeichnungen',
    k_fault: 'Störung gemeldet', k_coverage: 'Fehlende Erfassung', k_rule: 'Regeldeutung', k_quality: 'Qualitätsprüfung',
    s_open: 'offen', s_acknowledged: 'quittiert', s_resolved: 'erledigt', w_open: 'offen', w_closed: 'geschlossen',
    timeUnavailable: 'Zeit nicht verfügbar', localWorkflow: 'Lokaler Ablauf', recordedHistory: 'Aufgezeichneter Verlauf',
    inference: 'Inferenz', observation: 'Beobachtung', newEpisode: 'Neue überwachte Episode',
    demoMetadata: 'Demo-Metadaten', locationNone: 'Ort nicht eingestellt', version: n => 'Version ' + n,
    truncated: 'Evidenzantwort gekürzt. Einige Einträge fehlen; grenzen Sie das Fenster in der ausführlichen Evidenzansicht ein. Fehlende Zeilen belegen nicht, dass ein Ereignis nicht stattfand.',
    incidentsTitle: 'Störungen des Teams', incidentsIntro: 'Gesammelte Fakten prüfen und als Team reagieren. Die Erkennungseinstellungen stehen unter Agenten.',
    syncAttached: 'Der Verlauf bleibt aufgezeichnet. Neue überwachte Meldungen können eingestellte Beteiligte benachrichtigen.',
    syncFirst: 'Gleichen Sie Meldungen ab, um diesen Datensatz anzubinden. Vorhandene Meldungen kommen als aufgezeichneter Verlauf.',
    syncMore: 'Weitere Meldungen stehen aus · die nächste begrenzte Seite abgleichen.', recordedEventsLink: 'Aufgezeichnete Quellereignisse ↗',
    attachSummary: 'Datensatz anbinden', attachText: 'Ersatzdateien brauchen eine neue Aufzeichnungsgeneration. Alte Verweise bleiben unerreichbar.',
    attachButton: 'Als neuen aufgezeichneten Datensatz anbinden', inboxIncidents: 'Störungseingang des Teams', searchIncidents: 'Störungen suchen',
    searchIncidentsHint: 'Störungen oder Quellen suchen…', incidentStatus: 'Störungsstatus', allStatuses: 'Alle Status',
    selectedIncident: 'Gewählte Störung des Teams', nIncidents: n => n + ' Störungen', noMatchingIncidents: 'Keine passenden Störungen des Teams.',
    notInInbox: 'Störung nicht in diesem Eingang', noIncidents: 'Noch keine gespeicherten Störungen',
    notInInboxText: 'Filter leeren oder eine Störung wählen. Direkte Links bleiben nach dem erneuten Öffnen erreichbar.',
    noIncidentsText: 'Mit „Meldungen abgleichen“ den aufgezeichneten Verlauf einlesen und neue Meldungen verarbeiten. Eine Stopp-Meldung allein belegt keinen Ausfall.',
    loadingIncident: 'Störung lädt…', sourceFacts: 'Fakten der Quelle', ruleFacts: 'festgelegte Deutung des Simulators',
    whatHappened: 'Was geschah', eventLog: 'Ereignisprotokoll', supporting: 'Belegende Quelleinträge',
    collectionRecord: 'Erfassungseintrag', report: 'Meldung', responseTeam: 'Reaktionsteam',
    stakeholdersNone: 'Keine Empfänger eingestellt', sharedOwnership: 'Gemeinsame Verantwortung · lokale Namen',
    observedRecovery: 'Beobachtete Erholung', recoveryReported: 'Erholung gemeldet', unconfirmed: 'Unbestätigt',
    gapRecovered: '. Die frühere fehlende Erfassung bleibt unbekannt.', clearingRecorded: '. Eine brauchbare Freimeldung wurde aufgezeichnet.',
    noClearing: 'Keine belegte Freimeldung wurde abgeglichen.', recoverySeparate: 'Erholung und Erledigung durch das Team sind getrennt.',
    teamResponse: 'Reaktion des Teams', status: 'Status', statusAria: 'Status der Störung', outcomeNote: 'Notiz zum Ergebnis',
    outcomeNoteAria: 'Notiz zum Ergebnis der Erledigung', requiredToResolve: 'Zum Erledigen nötig',
    confirmedOptional: 'Bestätigte Ursache · optional', tickNothing: 'Nichts ankreuzen, um ohne gefundene Ursache zu erledigen.',
    saveResponse: 'Reaktion des Teams speichern', usesLabel: 'Nutzt Ihren lokalen Namen oben. Widersprüchliche Änderungen brauchen eine Prüfung.',
    responsePlan: 'Reaktionsplan zur Störung', planChecklist: 'Der Fortschritt der gemeinsamen Checkliste wird getrennt von beobachteter Erholung und Erledigung gespeichert.',
    planReady: 'Eine passende freigegebene Quelle liegt zur Prüfung bereit.', openPlan: 'Reaktionsplan öffnen →',
    sourceIdentity: 'Identität der Quelle', datasetVerified: id => 'Datensatz ' + id + ' · exakte Meldungssignaturen werden bei der Prüfung geprüft.',
    tickOneCorrection: 'Kreuzen Sie für die Korrektur mindestens eine Ursache an.',
    takeoverTag: 'Warnepisode, dann dieser Stillstand',
    takeoverText: 'Dieser Eintrag öffnete als Warnepisode. Die Station blieb stehen, während sie offen war, daher wurde er diese Störungsepisode. Was er vor dem Stillstand enthielt, bleibt, markiert „vor dem Stillstand“.',
    priorStands: 'Diese Warnepisode bleibt geschlossen; ihr Ergebnis gilt wie aufgezeichnet.',
    warningsTitle: 'Warnepisoden', warningsIntro: 'Eine Frühwarnung öffnet eine Warnepisode: die Maschine kann stehen bleiben. Lesen Sie, warum, und stellen Sie Fragen vor dem Stillstand. Sie bleibt offen, bis eine Person sie mit einem Ergebnis schließt.',
    inboxWarnings: 'Eingang der Warnepisoden', searchWarnings: 'Warnungen suchen', searchWarningsHint: 'Warnungen oder Maschinen suchen…',
    selectedWarning: 'Gewählte Warnepisode', nWarnings: n => n + ' Warnepisoden', noWarningsListed: 'Keine Warnepisoden.',
    noWarnings: 'Noch keine Warnepisoden', noWarningsText: 'Eine Frühwarnung an einer Maschine öffnet eine. Eine Warnung ist eine Prognose, kein gemeldeter Zustand.',
    loadingWarning: 'Warnepisode lädt…', forecastUnavailable: 'Prognose nicht verfügbar', whenOpened: 'Beim Öffnen', now: 'Jetzt',
    forecastNoRead: 'Prognose nicht verfügbar: ihre Inferenzen sind nicht lesbar.', closedBy: who => 'Geschlossen von ' + who,
    closeTitle: 'Diese Warnepisode schließen', outcome: 'Ergebnis', note: 'Notiz', outcomeAria: 'Notiz zum Ergebnis',
    requiredOther: 'Nötig bei Sonstiges', confirmedRequired: 'Bestätigte Ursache · nötig bei Behoben',
    closeButton: 'Warnepisode schließen', closeUses: 'Nutzt Ihren lokalen Namen oben. Eine aufgehobene Prognose schließt sie nicht.',
    pValue: p => 'konformer p-Wert ' + p + ' (nicht die Wahrscheinlichkeit, dass dies die Ursache ist)',
    namedAtOpen: 'Beim Öffnen der Warnung benannt, aus der Evidenz bis dahin. Inferiert; keine bestätigte Ursache.',
    likelyNotNamed: 'Wahrscheinliche Ursache · nicht benannt', warningEyebrow: 'Warnepisode · Stillstand möglich',
    forecastNotState: 'Was geschah · eine Prognose, kein gemeldeter Zustand', reportN: n => 'Meldung #' + n,
    tickOneFixed: 'Kreuzen Sie mindestens eine Ursache an: eine behobene Warnung braucht ihre bestätigte Ursache.',
    other: 'Sonstiges', otherCause: 'Sonstige Ursache', otherHint: 'Beschreiben Sie, was ausfiel', fix: 'Behebung', fixHint: 'Was getan wurde',
    minutes: 'Benötigte Zeit (Minuten)', current: 'Aktuell', correctedBy: n => 'Korrigiert durch #' + n, record: n => 'Eintrag #' + n,
    corrects: n => ' · korrigiert #' + n, fixLine: (fix, min) => 'Behebung: ' + fix + ' · ' + min + ' min', reason: r => 'Grund: ' + r,
    confirmedNone: 'Keine aufgezeichnet. Ohne gefundene Ursache erledigt.', confirmedCause: 'Bestätigte Ursache',
    confirmedHuman: 'Bestätigte Ursache · Eintrag einer Person', earlierRecords: n => 'Frühere Einträge (' + n + ')',
    correctCause: 'Bestätigte Ursache korrigieren', correctionKeeps: 'Speichert einen neuen verknüpften Eintrag. Das Original bleibt.',
    correctionReason: 'Grund', correctionReasonAria: 'Grund der Korrektur', correctionHint: 'Warum der Eintrag falsch war',
    saveCorrection: 'Korrektur speichern',
    deviationsTitle: 'Abweichungen vom Normalband', noDeviation: 'Beim Öffnen lag keine Bandabweichung vor.',
    reportsRange: (a, b) => 'Meldungen #' + a + '–#' + b,
    deviationsNote: 'Aus der Evidenz beim Öffnen dieser Störung inferiert; kein gemeldeter Zustand.',
    availabilityNone: 'Durchsatz, Prognosen und Fertigungsaufträge sind nicht verfügbar. Keine Auftrags- oder Kapazitätseingaben sind eingestellt.',
    availabilityRuns: label => 'Frühwarnung läuft: ' + label + '. Durchsatz und Fertigungsaufträge sind nicht verfügbar. Keine Auftrags- oder Kapazitätseingaben sind eingestellt.',
    hAhead: h => h + ' h vorher', warningNote: 'Prognose aus den vor dieser Störung gemeldeten Hubzeiten; kein gemeldeter Zustand.',
    caseMemory: 'Fallgedächtnis', matchesCase: n => 'Passt zu Fall #' + n, minutesShort: m => m + ' min',
    episodeOpened: when => 'Episode geöffnet ' + when, distance: d => 'Abstand ' + d,
    casesDisagree: 'Die nahen Fälle sind uneins: ', similarEpisode: 'Ähnliche Episode · beim letzten Mal keine Ursache gefunden',
    noClose: 'Keine frühere Episode an dieser Station ist nah genug.', noFingerprint: 'Kein Fingerabdruck: zu wenige Meldungen vor dieser Episode.',
    fallbackTo: why => ' · Ersatzweg: ' + why, tspulseNotLoaded: 'TSPulse nicht geladen',
    caseNote: 'Nur mit Episoden verglichen, die das Team vor dem Öffnen dieser aufgezeichnet hatte. Aus der Evidenz inferiert; keine bestätigte Ursache.',
    firstChecks: title => 'Allgemeine Erstprüfung · ' + title, approvedSop: (id, v) => 'Freigegebene SOP ' + id + ' v' + v,
    noFirstChecks: 'Hier gilt keine freigegebene allgemeine Erstprüfungs-SOP. Bitten Sie das Reaktionsteam um eine passende freigegebene Quelle.',
    inferredNotConfirmed: 'Aus der Evidenz inferiert; keine bestätigte Ursache.',
    pValueTitle: 'Konformer p-Wert: wie typisch diese Evidenz für die Störungen dieser bekannten Ursache ist, auf denen das Modell kalibriert wurde. Nicht die Wahrscheinlichkeit, dass dies die Ursache ist.',
    belowLevel: ' · die am stärksten gestützte Ursache; unter dem Konfidenzniveau', sharedCause: s => ' · eine gemeinsame Ursache für ' + s,
    and: ' und ', noKnownCause: 'Keine bekannte Ursache erreicht dieses Konfidenzniveau.',
    notReported: s => 'Hier nicht gemeldet: ' + s + '. Aus den anderen Signalen benannt.',
    explanationTitle: 'Erklärung zur Störung', followUps: 'Rückfragen', packOnly: 'Nur aus diesem Evidenzpaket',
    yourQuestion: 'Ihre Frage', ask: 'Fragen', askAbout: episode => 'Fragen zu dieser ' + episode,
    warningEpisode: 'Warnepisode', incidentEpisode: 'Störungsepisode', answering: 'Antwort aus dem Evidenzpaket…',
    notAnswered: 'Rückfrage nicht beantwortet. ', openEvidence: id => 'Beleg #' + id + ' öffnen',
    followUpNote: episode => 'Antworten nutzen nur das Evidenzpaket und die SOP dieser ' + episode + '. Das lokale Modell bekommt keine Werkzeuge und kann nichts ändern. Code prüft jede Zahl, Einheit, Komponente, Ursache, jeden Schritt und jede Evidenz-ID; eine Antwort, die durchfällt, wird nicht gezeigt.',
    safety: 'Sicherheit', error: 'Fehler',
    investigation: 'Untersuchung', ready: 'Bereit', notConfigured: 'Nicht eingerichtet', inProgress: 'Untersuchung läuft',
    runNew: 'Neue Untersuchung starten', run: 'Untersuchung starten', runFacts: (s, r, n) => s + ' · ' + r + ' Modellrunden · ' + n + ' Lesezugriffe',
    noRun: 'Für diese Störung lief noch keine Untersuchung.', reportActivity: 'Bericht & Aktivität →',
    readOnlyRun: 'Nur der gewählte Störungsstand und passende freigegebene Anweisungen sind lesbar. Quelltext kann keine Rechte geben.',
    progressUnavailable: 'Fortschritt der Untersuchung nicht verfügbar. ',
    overviewTitle: 'Betriebsübersicht', overviewIntro: 'Eingestellte Anlagen, aktueller gemeldeter Zustand und gespeicherte Nacharbeit des Teams.',
    needsAttention: 'Braucht das Team', openOrAck: n => 'Offen oder quittiert · ' + n + ' Störungen insgesamt',
    recoveredOpen: 'Erholt · Nacharbeit offen', recoveryNotResolve: 'Beobachtete Erholung erledigt die Arbeit des Teams nicht',
    stepsRemaining: 'Offene Checklistenschritte', stepsAcross: (n, u) => 'Offene Schritte in ' + n + ' Checklisten · ' + u + ' ungelesene Meldungen',
    countsUnavailable: 'Zahlen des Ablaufs nicht verfügbar.', reviewDetection: 'Erkennung & automatisches Kontingent prüfen →',
    openIncidents: 'Störungen des Teams öffnen →', dataAvailability: 'Datenverfügbarkeit',
    configuredAsset: 'Eingestellte Anlage', unconfiguredSource: 'Nicht eingestellte beobachtete Quelle', fictionalDemo: ' · FIKTIVE DEMO',
    machine: s => 'Maschine: ' + s, collection: s => 'Erfassung: ' + s, unknown: 'Unbekannt', statusUnavailable: 'Status nicht verfügbar',
    awaiting: 'Warte auf aktuelle überwachte Evidenz.', teamIncidents: 'Störungen des Teams →', noAssets: 'Keine Anlagen eingestellt',
    noAssetsText: 'Stellen Sie Anlagennamen und Orte am Server ein. Nicht gemeldete Anlagen bleiben unbekannt.',
    notificationsTitle: 'Benachrichtigungen', notificationsIntro: 'Lokale Benachrichtigungen, Fakten zuerst, für eingestellte Beteiligte. Es werden keine Nachrichten nach außen gesendet.',
    read: 'Gelesen', unread: 'Ungelesen', readBy: who => 'Gelesen von ' + who, markRead: 'Als gelesen markieren',
    investigationStatus: s => 'Untersuchung: ' + s, readReport: 'Bericht & Aktivität lesen →', noNotifications: 'Keine Benachrichtigungen',
    noNotificationsText: 'Aufgezeichnete Importe senden keine Live-Meldungen. Stellen Sie Namen der Beteiligten ein und gleichen Sie neue überwachte Meldungen ab, um lokale Benachrichtigungen zu bekommen.',
    currentAssessment: 'Aktuelle Einschätzung', machineUnknown: 'Maschine unbekannt', separate: 'Getrennt vom aufgezeichneten Verlauf',
    noLiveStatus: 'Kein überwachter Erfassungsstatus verfügbar. Der aktuelle Maschinenzustand ist unbekannt.', outOfDate: 'Status veraltet',
    liveExpires: 'Der Live-Status verfällt nach sechs Sekunden. Eine Erholung im Verlauf schließt keine Störung des Ablaufs.',
    evidenceUnavailable: 'Evidenz der Quelle nicht verfügbar. Der gespeicherte Ablauf bleibt erreichbar; Quellbelege müssen vor der Prüfung bestätigt werden.',
    workflowUnavailable: 'Gespeicherter Ablauf nicht verfügbar. ', investigatorUnavailable: 'Status der Untersuchung nicht verfügbar. ',
    evidenceFailed: 'Evidenz nicht verfügbar. Prüfen Sie die Datenbank und das gewählte Fenster, dann erneut versuchen.',
    notRefreshed: ' Der zuvor gezeigte Verlauf wurde nicht aktualisiert.', newUpdates: 'Neue Änderungen im Ablauf · Aktualisieren, wenn bereit',
    actorFirst: 'Geben Sie oben Ihren lokalen Namen ein, bevor Sie eine Aktion des Teams aufzeichnen.', requestFailed: 'Anfrage fehlgeschlagen',
    verified: 'Geprüfte Evidenz der Quelle', frozenContext: 'Eingefrorener Kontext & Bericht der Untersuchung',
    retainedSource: 'Aufbewahrter Stand der Anweisungsquelle', readingSource: 'Quelle wird gelesen…', updated: at => 'aktualisiert ' + at,
    watch_off: 'Aus', watch_detection_only: 'Nur Erkennung', watch_automatic: 'Automatische Untersuchungen an',
    watch_automatic_unavailable: 'Automatische Untersuchung nicht verfügbar', watch_unavailable: 'Nicht verfügbar',
    agentsTitle: 'Untersuchungsagent', agentsIntro: 'Begrenzte Untersuchung einer gespeicherten Störung, nur lesend. Die Reaktion der Menschen bleibt getrennt.',
    localModel: name => 'Lokales Modell ' + name,
    limits: (r, n, s, c, p) => r + ' Runden · ' + n + ' Lesezugriffe · ' + s + ' s · höchstens ' + c + ' gleichzeitig / ' + p + ' wartend',
    inboxAgents: 'Störungseingang der Untersuchungen', searchIncidentsShort: 'Störungen suchen…', selectedInvestigation: 'Gewählte Untersuchung',
    noRuns: 'Keine Läufe', savedIncident: 'Gespeicherte Störung', incidentFacts: 'Störung & Fakten der Quelle →',
    r_queued: 'in Warteschlange', r_running: 'läuft', r_completed: 'abgeschlossen', r_failed: 'fehlgeschlagen', r_interrupted: 'unterbrochen',
    workersTitle: 'Modellschichten', workersIntro: 'Ein Server-Thread je Modellschicht. Ein behobener Fehler zeigt seine Anzahl und letzte Zeit.',
    ws_running: 'Läuft', ws_error: 'Fehler', ws_stopped: 'Gestoppt', noWorkers: 'Auf diesem Server läuft keine Modellschicht.',
    errorsSeen: (n, at) => n + ' Fehler gesehen' + (at ? ' · zuletzt ' + at : ''),
    watchUnavailable: 'Erkennungseinstellungen nicht verfügbar.', watchTitle: 'Erkennung & automatische Untersuchung',
    watchReads: (n, s) => 'Die Erkennung liest bis zu ' + n + ' neue erfasste Einträge alle ' + s + ' s, auch wenn dieser Browser geschlossen ist. Der vorhandene Verlauf bleibt aufgezeichnet.',
    watchEnabled: 'Neue erfasste Ereignisse beobachten', watchAutomatic: 'Neue geeignete Live-Episoden automatisch untersuchen',
    watchLimit: 'Gesamtkontingent automatischer Versuche', watchSave: 'Beobachtung speichern',
    watchUsed: (u, r, l) => u + ' Versuche genutzt · ' + r + ' übrig · ' + l + ' insgesamt. Fehlschläge und unterbrochene Versuche verbrauchen Kontingent. Manuelle Starts nutzen die gemeinsame Warteschlange und bleiben verfügbar, wenn eingerichtet.',
    watchNote: 'Das Einschalten schließt frühere Ereignisse aus. Das Kontingent bleibt über Neustarts und Umschalten erhalten; eine Erhöhung erlaubt künftige Episoden. Keine automatischen Wiederholungen.',
    lastSync: at => 'Letzter Abgleich: ' + at, noSync: 'Kein Abgleich im Hintergrund in dieser Sitzung.',
    watchReplaced: ' · ersetzte Evidenz muss ausdrücklich angebunden werden.',
    attempts: n => 'Belege automatischer Versuche · ' + n, attemptLink: 'Untersuchung der Störung',
    attemptDispatched: 'Versuch gestartet; siehe gespeicherten Laufstatus', attemptClaimed: 'Anspruch behalten; keine automatische Wiederholung',
    noAttempts: 'Keine automatischen Versuche.',
    explanationWritten: 'Erklärung zur Störung geschrieben', modelPassed: 'Der Text des lokalen Modells bestand die Prüfung und wird gezeigt.',
    templateShown: 'Die Vorlage wird gezeigt.', modelText: 'Modelltext', template: 'Vorlage',
    explanationFacts: (pack, model, template, s) => 'Evidenzpaket ' + pack + ' · bestandene Prüfungen: lokales Modell ' + model + ', Vorlage ' + template + ' · ' + s + ' s',
    scopedEvidence: id => 'Beleg im Umfang #' + id, causeUnresolved: 'Physische Ursache bleibt ungeklärt.',
    unverified: 'Modelltext ist eine ungeprüfte Deutung. Belege prüfen den Quellverweis, nicht eine behauptete physische Ursache.',
    modelReport: 'Modellbericht', interpretation: 'Deutung', findings: n => 'Belegte Befunde · ' + n,
    hypotheses: n => 'Ungeprüfte Hypothesen · ' + n, unresolvedMissing: 'Ungeklärte Ursachen & fehlende Evidenz',
    suggestedSteps: n => 'Vorgeschlagene Schritte aus freigegebener Quelle · ' + n, fictionalOnly: 'NUR FIKTIVE DEMO',
    awaitingReview: 'Wartet auf Prüfung und Handeln durch Menschen. Öffnen Sie den Reaktionsplan, um die aktuelle Eignung zu prüfen und eine Checkliste anzulegen oder zu ändern.',
    noProposed: 'Keine Schritte aus freigegebener Quelle vorgeschlagen. Prüfen Sie die Eignung der Anweisung mit dem Reaktionsteam.',
    reviewPlan: 'Reaktionsplan prüfen →', readActivity: n => 'Lesezugriffe · ' + n + ' Belege', noReads: 'Keine Lesezugriffe im Umfang aufgezeichnet.',
    constraintsHistory: 'Grenzen der Evidenz & Laufverlauf', inspectContext: 'Eingefrorenen Kontext & Bericht prüfen',
    frozenNote: 'Der Kontext wurde beim Start dieses Laufs eingefroren. Neue Meldungen und spätere Änderungen der Anweisung brauchen eine Prüfung durch Menschen oder einen neuen Lauf.',
    inspectPrevious: 'Früheren Lauf prüfen',
    plansTitle: 'Reaktionspläne zu Störungen', plansIntro: 'Reaktion, Anweisungsquelle und gemeinsamen Fortschritt jeder gespeicherten Störung prüfen.',
    checklistsTitle: 'Gemeinsame Checklisten zu Störungen', checklistsIntro: 'Eine passende freigegebene Quelle anwenden und den gemeinsamen Fortschritt der Schritte mit Ihrem lokalen Namen aufzeichnen.',
    inboxPlans: 'Eingang der Reaktionspläne', searchPlansHint: 'Reaktionspläne suchen…', selectedPlan: 'Gewählter Reaktionsplan',
    stepsComplete: (c, n) => c + '/' + n + ' Schritte erledigt', noChecklistReview: 'Keine Checkliste · Anweisungsquelle prüfen',
    sourceReady: 'Quelle zur Prüfung bereit', procedureNeeded: 'Anweisung nötig', procedureVersion: (id, v) => id + ' / Version ' + v,
    incidentResponse: team => 'Reaktion auf Störung · ' + team, teamStatus: s => 'Team: ' + s, incidentLog: 'Störung & Ereignisprotokoll ↗',
    sharedChecklistLink: 'Gemeinsame Checkliste →', responsePlanLink: 'Reaktionsplan →', sharedTeam: 'Gemeinsames Reaktionsteam',
    recoveryLine: r => 'Beobachtete Erholung: ' + r + '. Eine erledigte Checkliste erledigt diese Störung nicht.',
    catalogRetained: ' Der aufbewahrte Quellstand und der gemeinsame Fortschritt bleiben verfügbar.',
    appliedSnapshot: 'Angewandter Stand der Anweisung', declaredApproved: 'Laut Quelle freigegeben',
    titleVersion: (title, v) => title + ' · Version ' + v, inspectRetained: 'Aufbewahrte Anweisungsquelle prüfen',
    provenance: 'Herkunft der Quelle & Details der Checkliste', createdBy: (who, when, v) => 'Angelegt von ' + who + ' · ' + when + ' · Checklistenversion ' + v,
    catalogMatches: 'Der aktuelle Katalog passt zu dieser gespeicherten Quellsignatur.',
    catalogState: state => 'Aktuelle Katalogquelle ' + state + '. Diese Schritte behalten die ursprünglich angewandte Quelle und Version; prüfen Sie die Änderung mit dem Team.',
    cat_changed: 'geändert', cat_unavailable: 'nicht verfügbar', sharedChecklist: 'Gemeinsame Checkliste', ofComplete: (c, n) => c + ' von ' + n + ' erledigt',
    stepSource: (section, id) => 'Quelle ' + section + ' · ' + id, lastAction: (who, when) => 'Letzte Aktion: ' + who + ' · ' + when,
    sharedState: 'Gemeinsamer Zustand', stateFor: id => 'Zustand für ' + id, saveStep: 'Schritt speichern',
    'st_pending': 'Ausstehend', 'st_in-progress': 'In Arbeit', 'st_complete': 'Erledigt',
    teamActivity: (n, cut) => 'Aktivität des Teams · ' + n + ' Aktionen' + (cut ? ' (neueste 100)' : ''),
    createdFromSource: 'Checkliste aus dem freigegebenen Quellstand angelegt', reviewSources: 'Passende freigegebene Quellen prüfen',
    noChecklistYet: 'Keine Checkliste angelegt', fictionalNoApproval: 'NUR FIKTIVE DEMO · keine Freigabe für echte Maschinen',
    readSource: 'Quellanweisungen & Eignung lesen', createChecklist: 'Gemeinsame Checkliste anlegen',
    reviewTask: 'Prüfaufgabe für das Reaktionsteam', fictionalMatching: 'Fiktive Anweisungen gelten nur für passende Quellen, die ausdrücklich als Demo-Metadaten eingestellt sind.',
    recordedTitle: 'Importierte Aufzeichnungen', recordedIntro: 'Quellereignisse und ihre Belege prüfen, bevor Sie den gespeicherten Ablauf des Teams nutzen.',
    inboxRecorded: 'Eingang der aufgezeichneten Ereignisse', searchRecorded: 'Aufgezeichnete Ereignisse suchen', searchRecordedHint: 'Ereignisse oder Quellen suchen…',
    eventType: 'Ereignisart', allEvents: 'Alle Ereignisse', selectedRecorded: 'Gewähltes aufgezeichnetes Ereignis', nEvents: n => n + ' Ereignisse',
    noMatchingRecorded: 'Keine passenden aufgezeichneten Ereignisse.', noSourceEvents: 'Keine Quellereignisse verfügbar.',
    notInWindow: 'Aufgezeichnetes Ereignis nicht in diesem Fenster', notInWindowText: 'Wählen Sie ein Ereignis im Eingang oder prüfen Sie ein anderes Evidenzfenster.',
    noFilterMatch: 'Keine Ereignisse passen zu diesen Filtern', noFilterMatchText: 'Suche leeren oder eine andere Ereignisart wählen.',
    emptyWindow: 'Keine aufgezeichneten Ereignisse in diesem Fenster', emptyWindowText: 'Eine Stopp-Meldung allein belegt keinen Ausfall. Wählen Sie ein anderes Evidenzfenster, um mehr Verlauf zu prüfen.',
    noDatabase: 'Evidenzdatenbank nicht gefunden', noDatabaseText: 'Starten Sie die Erfassung oder wählen Sie beim Start des Dashboards eine gespeicherte Datenbank. Die Prüfung hat keine Datenbank angelegt.',
    openDetailed: 'Ausführliche Evidenz öffnen →', q_absent: 'Qualität fehlt', q_good: 'Gute Qualität', q_uncertain: 'Unsichere Qualität', q_bad: 'Schlechte Qualität',
    c_coverage_interrupted: 'Erfassungsunterbrechung erkannt', c_collector_stopped: 'Erfassung gestoppt', c_collector_started: 'Erfassung gestartet',
    c_subscribed: 'Abonnement wiederhergestellt', c_connection_started: 'Verbindungsversuch gestartet', c_collector_heartbeat: 'Überwachungseintrag der Erfassung',
    logCollection: 'Erfassung', recordedEvent: when => 'Aufgezeichnetes Ereignis · ' + when, fullTimeline: 'Ganze Zeitachse ↗',
    inspectReport: id => 'Meldung #' + id + ' prüfen →', gapBefore: 'Die Lücke begann vor diesem Fenster. Ihre Grenze steht in der ganzen Zeitachse.',
    moreRecords: n => n + ' weitere belegende Einträge →', evidenceNext: 'Evidenz und nächster Schritt', likelyExplanation: 'Wahrscheinliche Erklärung',
    declaredRule: 'Festgelegte Regeldeutung', physicalUnresolved: 'Physische Ursache ungeklärt', missingEvidence: 'Fehlende Evidenz',
    restoredAt: at => 'Abonnement wiederhergestellt ' + at + '. Die frühere Lücke bleibt unbekannt.', nextAction: 'Nächster Schritt',
    reviewRecords: 'Belegende Einträge prüfen', qualityLink: 'Qualität, Zeitstempel & dekodierte Meldungen ↗',
    recordedTeam: 'Dies ist ein aufgezeichnetes Ereignis. Öffnen Sie die Störungen des Teams, um den gespeicherten gemeinsamen Ablauf zu nutzen.', investigatorOff: 'Untersuchung nicht eingerichtet',
  },
});

const $ = id => document.getElementById(id);
const VIEWS = ['overview', 'incidents', 'warnings', 'agents', 'plans', 'checklists', 'notifications', 'recorded'];
const KINDS = ['fault', 'coverage', 'rule', 'quality'];
const kindMark = kind => kind === 'fault' ? 'fault' : kind === 'coverage' ? 'gap' : 'unknown';
const escape = value => String(value ?? '').replace(/[&<>"']/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character]));
// A badge: neutral unless a warning ('warn'), a fault ('fault') or model output ('model'); 'strong' is neutral, bold.
const TONES = ['warn', 'fault', 'model', 'strong'];
const badge = (text, tone = '') => `<span class="badge${TONES.includes(tone) ? ' ' + tone : ''}">${escape(text)}</span>`;
// A state mark (concept pill): a dot and the word; a fault also says "!".
const pill = (text, mark) => `<span class="pill ${mark}"><span class="pw">${escape(text)}</span>${mark === 'fault' ? '<span class="bang" aria-hidden="true">!</span>' : ''}</span>`;
const kindPill = kind => pill(t('k_' + kind), kindMark(kind));
// A step of an approved source, wherever it shows (explanations, answers, plans, checklists, proposed steps): a
// safety step stands out without red (owner, 2026-11-28): its words bold (.step-words), a thick neutral left edge
// (li.safety) and the label '⚠ Safety' in neutral ink. `label`: the label's words; `language`: the label's own.
const safetyClass = step => step.safety ? ' class="safety"' : '';
const safetyMark = (step, label = t('safety'), language = '') => step.safety ? `<span class="safety-label"${language ? ` lang="${escape(language)}"` : ''}><span aria-hidden="true">⚠︎</span> ${escape(label)}</span>` : '';
// An error is neutral, never red (owner, 2026-11-28): an icon and the word "Error" before its message.
const errorMark = () => `<span class="error-mark" aria-hidden="true">✕</span><strong class="error-word">${escape(t('error'))}</strong> `;
const errorLine = message => `<p class="error-line" role="alert">${errorMark()}${escape(message)}</p>`;
const runStatus = status => ['queued', 'running', 'completed', 'failed', 'interrupted'].includes(status) ? t('r_' + status) : status;
const locale = () => E.language() === 'de' ? 'de-DE' : 'en-GB';
// Times in UTC, as the shared header says once.
const time = value => value ? new Date(value).toLocaleTimeString(locale(), { timeZone: 'UTC', hour12: false }) : t('timeUnavailable');
const date = value => value ? new Date(value).toLocaleDateString(locale(), { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' }) : '';
// A number the server sent, in the viewer's format (German decimal comma); a text stays as sent.
const n = value => typeof value === 'number' && E.language() === 'de' ? String(value).replace('.', ',') : value ?? '';
const lang = () => 'lang=' + encodeURIComponent(E.language());
let data = null, workflowData = null, agentData = null, overviewData = null, currentOverview = null, overviewReceived = 0, pending = false, again = false, live = null, liveReceived = 0;

const detailPath = identifier => '/api/incidents/' + identifier + '?' + lang();
// A warning episode (#75) has its own routes: /api/warnings/<id>, beside an incident's /api/incidents/<id>.
const warningPath = identifier => '/api/warnings/' + identifier + '?' + lang();
const routeBase = item => item.kind === 'warning' ? '/api/warnings/' : '/api/incidents/';
// The explanation's own words follow the language it is worded in (#55), which the viewer picks in the header.
const EXPLANATION_WORDS = {
  en: {writing: 'The local model is wording this explanation.', safety: 'Safety',
       pack: 'Evidence pack', approved: sop => `Safety — approved wording (${{de: 'German', en: 'English'}[sop] || sop})`,
       open: id => `Open evidence #${id}`,
       notYet: 'The local model has not worded this explanation in English. It words the site language live; other languages on request.',
       ask: 'Word in English with the local model'},
  de: {writing: 'Das lokale Modell formuliert diese Erklärung.', safety: 'Sicherheit',
       pack: 'Evidenzpaket', approved: sop => `Sicherheit — freigegebener Wortlaut (${{de: 'Deutsch', en: 'Englisch'}[sop] || sop})`,
       open: id => `Beleg #${id} öffnen`,
       notYet: 'Das lokale Modell hat diese Erklärung noch nicht auf Deutsch formuliert. Es formuliert live die Sprache des Standorts, andere Sprachen auf Anfrage.',
       ask: 'Mit dem lokalen Modell auf Deutsch formulieren'},
};

function state() {
  const params = new URLSearchParams(location.search);
  return { view: VIEWS.includes(params.get('view')) ? params.get('view') : 'incidents', event: params.get('event'),
    status: params.get('status') || '', q: params.get('q') || '', kind: KINDS.includes(params.get('kind')) ? params.get('kind') : '' };
}
function url(patch) {
  const target = new URL(location.href);
  for (const [key, value] of Object.entries(patch)) value ? target.searchParams.set(key, value) : target.searchParams.delete(key);
  return target.pathname + target.search;
}
function navigate(patch, replace = false) {
  history[replace ? 'replaceState' : 'pushState']({}, '', url(patch));
  render();
}
function evidenceLink(observation) {
  const params = new URLSearchParams({ start: data.window.start, end: data.window.end, limit: data.window.limit });
  if (observation) params.set('observation', observation);
  return '/evidence?' + params;
}
function filtered() {
  const selected = state(), query = selected.q.toLocaleLowerCase();
  return data.events.filter(event => (!selected.kind || event.kind === selected.kind) &&
    [event.title, event.source, event.endpoint, event.summary].some(value => value.toLocaleLowerCase().includes(query)));
}
function intro(title, description) {
  const teamView = ['overview','incidents','warnings','notifications','plans','checklists','agents'].includes(state().view);
  return `<div class="intro"><div><h1>${escape(title)}</h1><p>${escape(description)}</p>${teamView ? '' : `<div class="recorded-window">${escape(date(data.window.start))} · ${escape(time(data.window.start))} – ${escape(time(data.window.end))}</div>`}</div>${badge(teamView ? t('localWorkflow') : t('recordedHistory'))}</div>`;
}
// An inbox beside the selected record's detail (shared by every list view, #101 too).
function split(inbox, search, hint, filter, detail) {
  const selected = state();
  return `<div class="split"><section class="inbox" aria-label="${escape(inbox)}"><div class="filters"><input type="search" aria-label="${escape(search)}" placeholder="${escape(hint)}" value="${escape(selected.q)}"><div class="filter-row">${filter}<span id="result-count"></span></div></div><div id="event-list"></div></section><section id="detail" class="detail" aria-label="${escape(detail)}"></section></div>`;
}
function render() {
  if (!data) return;
  const selected = state();
  $('view-name').textContent = t('v_' + selected.view);
  for (const link of document.querySelectorAll('[data-view]')) {
    link.href = url({ view: link.dataset.view, event: null, q: null, kind: null, status: null });
    if (link.dataset.view === selected.view) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  $('nav-count').textContent = overviewData?.counts.attention ?? 0;
  $('warning-count').textContent = overviewData?.counts.open_warnings || '';
  $('notification-count').textContent = overviewData?.counts.unread_notifications || '';
  $('actor').placeholder = t('actorPlaceholder');
  const warning = data.window.truncated ? `<p class="notice">${escape(t('truncated'))}</p>` : '';
  let content;
  if (selected.view === 'recorded') {
    content = intro(t('recordedTitle'), t('recordedIntro')) + warning +
      split(t('inboxRecorded'), t('searchRecorded'), t('searchRecordedHint'), `<select aria-label="${escape(t('eventType'))}"><option value="">${escape(t('allEvents'))}</option>${KINDS.map(kind => `<option value="${kind}"${kind === selected.kind ? ' selected' : ''}>${escape(t('k_' + kind))}</option>`).join('')}</select>`, t('selectedRecorded'));
  } else if (selected.view === 'incidents') {
    content = intro(t('incidentsTitle'), t('incidentsIntro')) +
      `<div class="workflow-strip">${badge(t('localWorkflow'))}<span>${escape(workflowData?.dataset ? t('syncAttached') : t('syncFirst'))}</span>${workflowData?.sync.more ? `<strong>${escape(t('syncMore'))}</strong>` : ''}<a href="${escape(url({view:'recorded', event:null}))}" data-route>${escape(t('recordedEventsLink'))}</a>${workflowData?.dataset ? `<details><summary>${escape(t('attachSummary'))}</summary><p>${escape(t('attachText'))}</p><button type="button" data-attach>${escape(t('attachButton'))}</button></details>` : ''}</div>` +
      split(t('inboxIncidents'), t('searchIncidents'), t('searchIncidentsHint'), `<select aria-label="${escape(t('incidentStatus'))}"><option value="">${escape(t('allStatuses'))}</option>${['open','acknowledged','resolved'].map(status => `<option value="${status}"${selected.status === status ? ' selected' : ''}>${escape(t('s_' + status))}</option>`).join('')}</select>`, t('selectedIncident'));
  } else if (selected.view === 'warnings') {
    content = intro(t('warningsTitle'), t('warningsIntro')) + split(t('inboxWarnings'), t('searchWarnings'), t('searchWarningsHint'), '', t('selectedWarning'));
  } else if (['plans','checklists'].includes(selected.view)) {
    content = intro(t(selected.view + 'Title'), t(selected.view + 'Intro')) +
      split(t('inboxPlans'), t('searchIncidents'), t('searchPlansHint'), '', t('selectedPlan'));
  } else if (selected.view === 'notifications') {
    const notifications = workflowData?.notifications || [];
    content = intro(t('notificationsTitle'), t('notificationsIntro')) +
      `<section class="notifications">${notifications.map(item => `<article class="notification"><div>${badge(item.read_at ? t('read') : t('unread'), item.read_at ? '' : 'strong')}<small>${escape(item.recipient)} · ${escape(item.response_team)}</small><h3><a href="${escape(item.href)}" data-route>${escape(item.title)}</a></h3><p>${escape(item.summary)}</p><small>${escape(item.asset_name || item.source)} · ${escape(item.location || t('locationNone'))}${item.demo_metadata ? ' · ' + escape(t('demoMetadata')) : ''}</small><small>${escape(date(item.at))} · ${escape(time(item.at))}</small>${item.investigation ? `<p>${badge(t('investigationStatus', item.investigation.status))} <a href="${escape(url({view:'agents',event:item.incident_id}))}" data-route>${escape(t('readReport'))}</a></p>` : ''}</div>${item.read_at ? `<small>${escape(t('readBy', item.read_by))}</small>` : `<button data-read="${item.id}" type="button">${escape(t('markRead'))}</button>`}</article>`).join('') || `<div class="empty"><h2>${escape(t('noNotifications'))}</h2><p>${escape(t('noNotificationsText'))}</p></div>`}</section>`;
  } else if (selected.view === 'overview') {
    const counts = overviewData?.counts;
    content = intro(t('overviewTitle'), t('overviewIntro')) +
      (counts ? `<div class="cards"><article class="card"><h3>${escape(t('needsAttention'))}</h3><div class="metric">${counts.attention}</div><p>${escape(t('openOrAck', counts.incidents))}</p></article><article class="card"><h3>${escape(t('recoveredOpen'))}</h3><div class="metric">${counts.recovered_follow_up}</div><p>${escape(t('recoveryNotResolve'))}</p></article><article class="card"><h3>${escape(t('stepsRemaining'))}</h3><div class="metric">${counts.remaining_steps}</div><p>${escape(t('stepsAcross', counts.checklists, counts.unread_notifications))}</p></article></div>` : `<p class="notice">${escape(t('countsUnavailable'))}</p>`) +
      `<div class="workflow-strip">${badge(watchLabel(agentData?.watch?.status))}<a href="${escape(url({view:'agents',event:null}))}" data-route>${escape(t('reviewDetection'))}</a><a href="${escape(url({view:'incidents',event:null}))}" data-route>${escape(t('openIncidents'))}</a></div><div id="overview-assets" class="source-grid"></div><details class="data-availability"><summary>${escape(t('dataAvailability'))}</summary><p>${forecastAvailability(overviewData?.metrics?.forecast)}</p></details>`;
  } else if (selected.view === 'agents') {
    const limits = agentData?.limits, configured = agentData?.availability === 'configured';
    content = intro(t('agentsTitle'), t('agentsIntro')) +
      `${watchControls()}${modelWorkers()}<div class="workflow-strip">${badge(configured ? t('localModel', agentData.model) : t('notConfigured'))}<span>${configured ? escape(t('limits', limits.max_rounds, limits.max_tools, n(limits.deadline_seconds), limits.max_concurrent, limits.max_pending)) : escape(agentData?.setup || '')}</span></div>` +
      split(t('inboxAgents'), t('searchIncidents'), t('searchIncidentsShort'), '', t('selectedInvestigation'));
  }
  $('workspace').innerHTML = content;
  if (selected.view === 'recorded') {
    renderEvents();
    document.querySelector('.inbox input[type=search]').addEventListener('input', event => {
      history.replaceState({}, '', url({ q: event.target.value, event: null }));
      renderEvents();
    });
    document.querySelector('.inbox select').addEventListener('change', event => navigate({ kind: event.target.value, event: null }));
  }
  if (selected.view === 'warnings') {
    renderWarnings();
    document.querySelector('.inbox input[type=search]').addEventListener('input', event => {
      history.replaceState({}, '', url({q: event.target.value, event:null})); renderWarnings();
    });
  }
  if (['incidents','plans','checklists','agents'].includes(selected.view)) {
    renderTeamEvents();
    document.querySelector('.inbox input[type=search]').addEventListener('input', event => {
      history.replaceState({}, '', url({q: event.target.value, event:null})); renderTeamEvents();
    });
    document.querySelector('.inbox select')?.addEventListener('change', event => navigate({status:event.target.value,event:null}));
  }
  renderWatchForm();
  renderLive();
}
function emptyMessage() {
  return `<div class="empty"><h2>${escape(t(data.available ? 'emptyWindow' : 'noDatabase'))}</h2><p>${escape(t(data.available ? 'emptyWindowText' : 'noDatabaseText'))}</p><a href="${escape(evidenceLink())}">${escape(t('openDetailed'))}</a></div>`;
}
// A report's OPC UA quality (status code severity bits), in the viewer's language.
const quality = code => t(code === null ? 'q_absent' : code >>> 30 === 0 ? 'q_good' : code >>> 30 === 1 ? 'q_uncertain' : 'q_bad');
const COLLECTION_KINDS = ['coverage_interrupted', 'collector_stopped', 'collector_started', 'subscribed', 'connection_started', 'collector_heartbeat'];
function renderEvents() {
  const events = filtered(), selected = state();
  let current = selected.event ? events.find(event => event.id === selected.event) : events[0];
  if (current && !selected.event) history.replaceState({}, '', url({ event: current.id }));
  $('result-count').textContent = t('nEvents', events.length);
  $('event-list').innerHTML = events.map(event => `<a class="event" href="${escape(url({ view: 'recorded', event: event.id }))}" data-event="${escape(event.id)}" aria-current="${event === current}"><div class="event-top">${kindPill(event.kind)}<time datetime="${escape(event.recorded_at)}">${escape(time(event.recorded_at))}</time></div><h3>${escape(event.title)}</h3><small>${escape(event.source)}</small></a>`).join('') || `<div class="empty">${escape(t(data.events.length ? 'noMatchingRecorded' : 'noSourceEvents'))}</div>`;
  $('event-list').onkeydown = event => inboxKey(event, events);
  if (!current) {
    const empty = (title, text) => `<div class="empty"><h2>${escape(t(title))}</h2><p>${escape(t(text))}</p></div>`;
    $('detail').innerHTML = selected.event && events.length ? empty('notInWindow', 'notInWindowText') : data.events.length && !events.length ? empty('noFilterMatch', 'noFilterMatchText') : emptyMessage();
    return;
  }
  const source = data.sources.find(item => item.source === current.source && item.endpoint === current.endpoint);
  const reports = source.observations.filter(row => current.evidence_ids.includes(row.id));
  const diagnostics = source.diagnostics.filter(row => current.kind === 'coverage' ? row.recorded_at >= current.recorded_at && (!current.end || row.recorded_at <= current.end) && row.kind !== 'collector_heartbeat' : current.diagnostic_ids?.includes(row.id));
  const log = reports.map(row => ({ time: row.received_at, collection: false, text: row.signal + ' = ' + JSON.parse(row.value_json), id: row.id, quality: quality(row.status_code) }));
  log.push(...diagnostics.map(row => ({ time: row.recorded_at, collection: true, text: COLLECTION_KINDS.includes(row.kind) ? t('c_' + row.kind) : row.kind })));
  log.sort((a, b) => Date.parse(a.time) - Date.parse(b.time));
  const kindWord = item => escape(t(item.collection ? 'logCollection' : 'observation'));
  $('detail').innerHTML = `<div class="detail-heading"><div class="eyebrow">${escape(t('recordedEvent', date(current.recorded_at)))}</div><h2>${escape(current.title)}</h2><div class="identity"><span class="avatar" aria-hidden="true">□</span><strong>${escape(current.source)}</strong><span class="muted">·</span><span class="muted">${escape(t('locationNone'))}</span>${kindPill(current.kind)}</div></div><div class="detail-grid"><div class="story"><div><div class="eyebrow">${escape(t('whatHappened'))}</div><p class="summary">${escape(current.summary)}</p></div><div><div class="section-label"><h3>${escape(t('eventLog'))}</h3><a href="${escape(evidenceLink())}">${escape(t('fullTimeline'))}</a></div><ol class="event-log">${log.slice(0, 8).map(item => `<li class="${item.collection ? 'collection' : ''}"><time datetime="${escape(item.time)}">${escape(time(item.time))} · ${kindWord(item)}</time><p>${escape(item.text)}${item.quality ? badge(item.quality) : ''}</p>${item.id ? `<a href="${escape(evidenceLink(item.id))}">${escape(t('inspectReport', item.id))}</a>` : ''}</li>`).join('') || `<li class="collection"><time>${escape(time(current.recorded_at))} · ${escape(t('logCollection'))}</time><p>${escape(t('gapBefore'))}</p></li>`}</ol>${log.length > 8 ? `<a href="${escape(evidenceLink())}">${escape(t('moreRecords', log.length - 8))}</a>` : ''}</div><div id="current-assessment"></div></div><aside class="action-panel" aria-label="${escape(t('evidenceNext'))}"><section><div class="eyebrow">${escape(t('likelyExplanation'))}</div><h3>${escape(t(current.kind === 'rule' ? 'declaredRule' : 'physicalUnresolved'))}</h3><p>${escape(current.explanation)}</p></section><section><div class="eyebrow">${escape(t('missingEvidence'))}</div><p>${escape(current.missing)}</p>${current.kind === 'coverage' && current.end ? `<p>${escape(t('restoredAt', time(current.end)))}</p>` : ''}</section><section><div class="eyebrow">${escape(t('nextAction'))}</div><h3>${escape(t('reviewRecords'))}</h3><div class="evidence-links">${current.evidence_ids.map(id => `<a href="${escape(evidenceLink(id))}">${escape(t('reportN', id))}</a>`).join('')}</div><a href="${escape(evidenceLink())}">${escape(t('qualityLink'))}</a></section><section><div class="eyebrow">${escape(t('responseTeam'))}</div><p>${escape(t('recordedTeam'))}</p>${badge(t('investigatorOff'))}</section><details><summary class="muted">${escape(t('sourceIdentity'))}</summary><p>${escape(current.endpoint)}</p></details></aside></div>`;
  renderLive();
}
function renderTeamEvents() {
  const selected = state(), query = selected.q.toLocaleLowerCase();
  const incidents = (workflowData?.incidents || []).filter(item => (!selected.status || item.status === selected.status) &&
    [item.title,item.source,item.endpoint,item.asset_name,item.location || '',item.response_team].some(value => value.toLocaleLowerCase().includes(query)));
  const current = selected.event ? incidents.find(item => item.id === selected.event) : incidents[0];
  if (current && !selected.event) history.replaceState({}, '', url({event:current.id}));
  $('result-count').textContent = t('nIncidents', incidents.length);
  $('event-list').innerHTML = incidents.map(item => `<a class="event" href="${escape(url({view:selected.view,event:item.id}))}" data-event="${escape(item.id)}" aria-current="${item === current}"><div class="event-top"><span>${kindPill(item.kind)}${badge(t('s_' + item.status), item.status === 'resolved' ? '' : 'strong')}</span><time>${escape(time(item.recorded_at))}</time></div><h3>${escape(item.title)}</h3><small>${escape(item.asset_name)} · ${escape(item.origin === 'live' ? t('newEpisode') : t('recordedHistory'))}</small>${selected.view === 'agents' ? `<small data-agent-status="${escape(item.id)}">${escape(agentStatus(item.id))}</small>` : ''}${['plans','checklists'].includes(selected.view) ? `<small>${listProgress(item.id)}</small>` : ''}</a>`).join('') || `<div class="empty">${escape(t('noMatchingIncidents'))}</div>`;
  $('event-list').onkeydown = event => inboxKey(event, incidents);
  if (current || selected.event && !selected.q && !selected.status) renderTeamDetail(current?.id || selected.event);
  else $('detail').innerHTML = `<div class="empty"><h2>${escape(selected.event ? t('notInInbox') : t('noIncidents'))}</h2><p>${escape(selected.event ? t('notInInboxText') : t('noIncidentsText'))}</p></div>`;
}
// The latest run's status on an incident, for the Agents inbox.
const agentStatus = identifier => runStatus(agentData?.runs.find(run => run.incident_id === identifier)?.status) || t('noRuns');
function inboxKey(event, items) {
  if (!['ArrowDown','ArrowUp','Home','End'].includes(event.key) || !items.length) return;
  event.preventDefault();
  const index = items.findIndex(item => item.id === event.target.closest('[data-event]')?.dataset.event);
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : Math.max(0, Math.min(items.length - 1, index + (event.key === 'ArrowDown' ? 1 : -1)));
  if (state().event !== items[next].id) navigate({event:items[next].id});
  document.querySelectorAll('[data-event]')[next].focus();
}
function references(item) {
  return `<section><h3>${escape(t('supporting'))}</h3><div class="evidence-links">${item.references.map(ref => `<button type="button" data-reference="${escape(ref.url)}">${escape(ref.kind === 'diagnostic' ? t('collectionRecord') : t('report'))} #${ref.row_id}</button>`).join('')}</div></section>`;
}
function eventLog(item) {
  return `<section><div class="section-label"><h3>${escape(t('eventLog'))}</h3><span class="muted">${escape(t('version', item.version))}</span></div><ol class="event-log">${item.activity.slice().reverse().map(activity => `<li class="${activity.actor === 'Evidence sync' ? 'collection' : ''}"><time>${escape(time(activity.at))} · ${escape(activity.actor)}</time><p><strong>${escape(activity.action_label || activity.action)}</strong> ${escape(activity.note)}</p></li>`).join('')}</ol></section>`;
}
async function renderTeamDetail(identifier) {
  $('detail').innerHTML = `<div class="empty" role="status">${escape(t('loadingIncident'))}</div>`;
  try {
    const item = await readJSON(detailPath(identifier));
    if (!['incidents','plans','checklists','agents'].includes(state().view) || state().event !== identifier) return;
    if (state().view === 'agents') {
      $('detail').innerHTML = `<div class="detail-heading"><div class="eyebrow">${escape(t('savedIncident'))}</div><h2>${escape(item.title)}</h2><div class="identity"><strong>${escape(item.asset_name)}</strong><span class="muted">${escape(item.location || t('locationNone'))}</span>${item.demo_metadata ? badge(t('demoMetadata')) : ''}</div><p>${escape(item.summary)}</p><a href="${escape(url({view:'incidents',event:item.id}))}" data-route>${escape(t('incidentFacts'))}</a></div><div class="plan-body" id="investigation-panel"></div>`;
      renderInvestigation(item, true); return;
    }
    if (state().view !== 'incidents') { renderPlanDetail(item); return; }
    const fields = item.confirmed_cause ? '' : `<fieldset class="confirmed-fields" data-when-resolved${item.status === 'resolved' ? '' : ' hidden'}><legend>${escape(t('confirmedOptional'))}</legend>${causeFields(item)}<small>${escape(t('tickNothing'))}</small></fieldset>`;
    $('detail').innerHTML = `<div class="detail-heading"><div class="eyebrow">${escape(item.origin === 'live' ? t('newEpisode') : t('recordedHistory'))} · ${escape(date(item.recorded_at))}</div><h2>${escape(item.title)}</h2><div class="identity"><span class="avatar" aria-hidden="true">□</span><strong>${escape(item.asset_name)}</strong><span class="muted">${escape(item.location || t('locationNone'))}</span>${kindPill(item.kind)}${badge(t('s_' + item.status), item.status === 'resolved' ? '' : 'strong')}${item.demo_metadata ? badge(t('demoMetadata')) : ''}</div></div>` +
      `<div class="detail-grid"><div class="story"><div><div class="eyebrow">${escape(t('whatHappened'))} · ${escape(item.kind === 'rule' ? t('ruleFacts') : t('sourceFacts'))}</div><p class="summary">${escape(item.summary)}</p></div>${eventLog(item)}${references(item)}${takeoverSection(item)}${priorWarningSection(item)}${explanationSection(item)}${followUpSection(item)}${beforeStopSection(item)}${deviationSection(item)}${likelyCausesSection(item)}${caseMemorySection(item)}${earlyWarningSection(item)}<div id="current-assessment"></div></div>` +
      `<aside class="action-panel" aria-label="${escape(t('teamResponse'))}"><section><div class="eyebrow">${escape(t('responseTeam'))}</div><h3>${escape(item.response_team)}</h3><p>${item.stakeholders.length ? item.stakeholders.map(escape).join(' · ') : escape(t('stakeholdersNone'))}</p><small>${escape(t('sharedOwnership'))}</small></section><section><div class="eyebrow">${escape(t('observedRecovery'))}</div>${badge(item.recovery === 'reported' ? t('recoveryReported') : t('unconfirmed'))}<p>${item.recovered_at ? escape(time(item.recovered_at)) + escape(item.kind === 'coverage' ? t('gapRecovered') : t('clearingRecorded')) : escape(t('noClearing'))}</p><p>${escape(t('recoverySeparate'))}</p></section><form id="transition-form"><div class="eyebrow">${escape(t('teamResponse'))}</div><label>${escape(t('status'))}<select name="status" aria-label="Team incident status">${['open','acknowledged','resolved'].map(status => `<option value="${status}"${item.status === status ? ' selected' : ''}>${escape(t('s_' + status))}</option>`).join('')}</select></label><label>${escape(t('outcomeNote'))}<textarea name="note" aria-label="Resolution outcome note" maxlength="2000" rows="3" placeholder="${escape(t('requiredToResolve'))}">${escape(item.resolution_note || '')}</textarea></label>${fields}<button type="submit">${escape(t('saveResponse'))}</button><small>${escape(t('usesLabel'))}</small></form>${confirmedPanel(item)}<section><div class="eyebrow">${escape(t('responsePlan'))}</div>${planBadge(item.response_plan)}<p>${item.response_plan.checklist ? escape(t('planChecklist')) : item.response_plan.state === 'ready' ? escape(t('planReady')) : escape(item.response_plan.review_task)}</p><a href="${escape(url({view:'plans',event:item.id}))}" data-route>${escape(t('openPlan'))}</a></section><section id="investigation-panel"></section><details><summary>${escape(t('sourceIdentity'))}</summary><p>${escape(item.source)}<br>${escape(item.endpoint)}</p><small>${escape(t('datasetVerified', item.dataset_id))}</small></details></aside></div>`;
    renderInvestigation(item, false);
    const transition = $('transition-form');
    transition.elements.status.addEventListener('change', () => {
      const fields = transition.querySelector('[data-when-resolved]');
      if (fields) fields.hidden = transition.elements.status.value !== 'resolved';
    });
    transition.addEventListener('submit', async event => {
      event.preventDefault(); const form = new FormData(event.target);
      const body = {version:item.version,actor:actor(),status:form.get('status'),note:form.get('note')};
      const confirmed = form.get('status') === 'resolved' && !item.confirmed_cause ? readCauses(event.target) : null;
      if (confirmed) body.confirmed_cause = confirmed;
      await action('/api/incidents/' + identifier + '/transition', body);
    });
    $('correction-form')?.addEventListener('submit', async event => {
      event.preventDefault();
      const confirmed = readCauses(event.target);
      if (!confirmed) { showError(t('tickOneCorrection')); return; }
      await action('/api/incidents/' + identifier + '/confirmed-cause', {version:item.version,actor:actor(),
        corrects:item.confirmed_cause.id,reason:new FormData(event.target).get('reason'),confirmed_cause:confirmed});
    });
    renderLive();
  } catch (error) { if ($('detail')) $('detail').innerHTML = errorLine(error.message); }
}
// Warning episodes (#75): an early warning opens one: the machine may stop. Its explanation and follow-up questions
// come before the stop. The forecast clearing never closes it; a person closes it with an outcome (owner decision D3).
// When its station stops while it is open, the same record becomes the incident episode (ADR 0008): the incident
// shows how far ahead it warned and its two anchors, labelled apart (ADR 0001), and keeps its earlier explanation
// and questions, marked "before the stop". A stop after a closed warning episode refers back to it.
function takeoverSection(item) {
  if (!item.warned) return '';
  const anchors = item.anchors.map(anchor => `<li data-anchor="${escape(anchor.role)}"><p><strong>${escape(anchor.label)}</strong></p>${anchor.kind === 'inference' ? badge(t('inference'), 'model') : badge(t('observation'))}<small>${escape(date(anchor.at))} ${escape(time(anchor.at))}</small> <button type="button" data-reference="${escape(anchor.reference.url)}">${escape(t('reportN', anchor.reference.row_id))}</button></li>`).join('');
  return `<section class="stop-takeover" id="stop-takeover"><div class="section-label"><h3>${escape(item.warned.label)}</h3>${badge(t('takeoverTag'))}</div><p class="muted">${escape(t('takeoverText'))}</p><ul class="anchors">${anchors}</ul></section>`;
}
function priorWarningSection(item) {
  const prior = item.prior_warning;
  return prior ? `<section class="prior-warning" id="prior-warning" data-outcome="${escape(prior.outcome.code)}"><a href="${escape(prior.href)}" data-route>${escape(prior.label)} →</a><p class="muted">${escape(t('priorStands'))}</p></section>` : '';
}
function beforeStopSection(item) {
  const earlier = item.before_stop;
  return earlier ? explanationSection({...item, explanation: earlier.explanation, evidence_pack: earlier.evidence_pack, investigation: null}, {id: 'before-stop-explanation', mark: earlier.label}) : '';
}
// A warning episode's state mark: open is a warning (amber), closed is neutral.
const warningPill = item => item.status === 'resolved' ? pill(t('w_closed'), 'unknown') : pill(t('w_open'), 'warn');
function renderWarnings() {
  const selected = state(), query = selected.q.toLocaleLowerCase();
  const items = (workflowData?.warnings || []).filter(item => [item.title,item.source,item.asset_name,item.location || ''].some(value => value.toLocaleLowerCase().includes(query)));
  const current = selected.event ? items.find(item => item.id === selected.event) : items[0];
  if (current && !selected.event) history.replaceState({}, '', url({event:current.id}));
  $('result-count').textContent = t('nWarnings', items.length);
  $('event-list').innerHTML = items.map(item => `<a class="event warning-item" href="${escape(url({view:'warnings',event:item.id}))}" data-event="${escape(item.id)}" data-forecast="${escape(item.forecast?.state || '')}" aria-current="${item === current}"><div class="event-top">${warningPill(item)}<time>${escape(time(item.recorded_at))}</time></div><h3>${escape(item.title)}</h3><small>${escape(item.asset_name)} · ${escape(item.forecast?.label || t('forecastUnavailable'))}</small></a>`).join('') || `<div class="empty">${escape(t('noWarningsListed'))}</div>`;
  $('event-list').onkeydown = event => inboxKey(event, items);
  if (current || selected.event && !selected.q) renderWarningDetail(current?.id || selected.event);
  else $('detail').innerHTML = `<div class="empty"><h2>${escape(t('noWarnings'))}</h2><p>${escape(t('noWarningsText'))}</p></div>`;
}
async function renderWarningDetail(identifier) {
  // A warning episode whose station stopped is now that incident episode (ADR 0008): its old links open it there.
  if (workflowData?.incidents?.some(item => item.id === identifier)) { navigate({view:'incidents', event:identifier}, true); return; }
  $('detail').innerHTML = `<div class="empty" role="status">${escape(t('loadingWarning'))}</div>`;
  try {
    const item = await readJSON(warningPath(identifier));
    if (state().view !== 'warnings' || state().event !== identifier) return;
    const view = item.warning, closed = item.status === 'resolved';
    const forecast = view ? `<section class="deviations early-warning-section warning-forecast warn" data-state="${escape(view.state)}"><div class="section-label"><h3>${escape(view.state_label)}</h3>${badge(t('inference'), 'model')}</div><div class="eyebrow">${escape(t('whenOpened'))}</div>${earlyWarningLines(view.opened)}${view.current ? `<div class="eyebrow">${escape(t('now'))}</div>${earlyWarningLines(view.current)}` : ''}<p class="muted">${escape(view.opened.inference)}.</p></section>` : `<p class="notice">${escape(t('forecastNoRead'))}</p>`;
    const outcome = closed && item.outcome ? `<section id="warning-outcome" data-outcome="${escape(item.outcome.code)}"><div class="eyebrow">${escape(t('closedBy', item.outcome.by))}</div><h3>${escape(item.outcome.label)}</h3>${item.outcome.note ? `<p>${escape(item.outcome.note)}</p>` : ''}<small>${escape(date(item.outcome.at))} ${escape(time(item.outcome.at))}</small></section>` : '';
    const form = closed ? '' : `<form id="close-warning-form"><div class="eyebrow">${escape(t('closeTitle'))}</div><fieldset><legend>${escape(t('outcome'))}</legend>${item.outcomes.map(({code, label}) => `<label class="check"><input type="radio" name="outcome" value="${escape(code)}"${code === 'false_warning' ? ' checked' : ''}>${escape(label)}</label>`).join('')}</fieldset><label>${escape(t('note'))}<textarea name="note" aria-label="Outcome note" maxlength="2000" rows="3" placeholder="${escape(t('requiredOther'))}"></textarea></label><fieldset class="confirmed-fields" data-when-fixed hidden><legend>${escape(t('confirmedRequired'))}</legend>${causeFields(item)}</fieldset><button type="submit">${escape(t('closeButton'))}</button><small>${escape(t('closeUses'))}</small></form>`;
    // A likely cause on a warning episode from the warning-time model when its gate is on, else from its
    // nearest-match rule, labelled with which one ran and its own numbers (#85, owner 2026-11-28); without a model
    // file none, and the API says why.
    const gate = item.likely_causes_gate;
    const warned = item.likely_causes;
    const noLikelyCause = warned ? `<section class="deviations likely-causes warning-time"><div class="section-label"><h3>${escape(warned.label)}</h3>${badge(t('inference'), 'model')}</div><p class="measured-confidence muted">${escape(warned.measured_text)}</p><ul>${warned.causes.map(c => `<li><p>${escape(c.name)}</p><small>${escape(t('pValue', n(c.p_value)))}</small></li>`).join('')}</ul><p class="muted">${escape(t('namedAtOpen'))}</p>${warned.note ? `<small class="muted warning-time-note">${escape(warned.note)}</small>` : ''}</section>` : `<section class="deviations likely-causes-off"><h3>${escape(t('likelyNotNamed'))}</h3><p>${escape(item.likely_causes_note)}</p>${gate ? `<small class="muted warning-time-gate">${escape(gate.text)}</small>` : ''}</section>`;
    $('detail').innerHTML = `<div class="detail-heading"><div class="eyebrow">${escape(t('warningEyebrow'))} · ${escape(item.origin === 'live' ? t('newEpisode') : t('recordedHistory'))} · ${escape(date(item.recorded_at))}</div><h2>${escape(item.title)}</h2><div class="identity"><span class="avatar" aria-hidden="true">◬</span><strong>${escape(item.asset_name)}</strong><span class="muted">${escape(item.location || t('locationNone'))}</span>${warningPill(item)}${view ? badge(view.state_label) : ''}${item.demo_metadata ? badge(t('demoMetadata')) : ''}</div></div>` +
      `<div class="detail-grid"><div class="story"><div><div class="eyebrow">${escape(t('forecastNotState'))}</div><p class="summary">${escape(item.summary)}</p></div>${forecast}${explanationSection(item)}${followUpSection(item)}${deviationSection(item)}${noLikelyCause}${caseMemorySection(item)}<section><h3>${escape(t('supporting'))}</h3><div class="evidence-links">${item.references.map(ref => `<button type="button" data-reference="${escape(ref.url)}">${escape(t('reportN', ref.row_id))}</button>`).join('')}</div></section>${eventLog(item)}</div><aside class="action-panel" aria-label="${escape(t('closeTitle'))}">${outcome}${form}${item.confirmed_cause ? confirmedPanel(item) : ''}<section id="investigation-panel"></section></aside></div>`;
    renderInvestigation(item, false);
    const closing = $('close-warning-form');
    if (closing) {
      const fields = closing.querySelector('[data-when-fixed]');
      closing.addEventListener('change', () => { fields.hidden = closing.elements.outcome.value !== 'fixed'; });
      closing.addEventListener('submit', async event => {
        event.preventDefault();
        const form = new FormData(event.target), body = {version:item.version, actor:actor(), outcome:form.get('outcome')};
        const note = String(form.get('note') || '').trim();
        if (note) body.note = note;
        if (body.outcome === 'fixed') {
          const confirmed = readCauses(event.target);
          if (!confirmed) { showError(t('tickOneFixed')); return; }
          body.confirmed_cause = confirmed;
        }
        await action('/api/warnings/' + identifier + '/close', body);
      });
    }
    $('correction-form')?.addEventListener('submit', async event => {
      event.preventDefault();
      const confirmed = readCauses(event.target);
      if (!confirmed) { showError(t('tickOneCorrection')); return; }
      await action('/api/warnings/' + identifier + '/confirmed-cause', {version:item.version,actor:actor(),
        corrects:item.confirmed_cause.id,reason:new FormData(event.target).get('reason'),confirmed_cause:confirmed});
    });
  } catch (error) { if ($('detail')) $('detail').innerHTML = errorLine(error.message); }
}
// Confirmed cause: a human record (known causes from the incident's list, or Other text, plus the fix and time taken).
function causeFields(item) {
  return `<div class="cause-choices">${item.known_causes.map(cause => `<label class="check"><input type="checkbox" name="cause" value="${escape(cause.id)}">${escape(cause.name)}</label>`).join('')}<label class="check"><input type="checkbox" name="other">${escape(t('other'))}</label><label>${escape(t('otherCause'))}<input name="other_text" maxlength="200" aria-label="Other cause" placeholder="${escape(t('otherHint'))}"></label></div><label>${escape(t('fix'))}<textarea name="fix" aria-label="Fix" maxlength="2000" rows="2" placeholder="${escape(t('fixHint'))}"></textarea></label><label>${escape(t('minutes'))}<input name="minutes" type="number" min="1" max="10080" step="1" aria-label="Time taken (minutes)"></label>`;
}
function readCauses(form) {
  const data = new FormData(form);
  const causes = data.getAll('cause').map(id => ({known_cause:id}));
  if (data.get('other')) causes.push({other:String(data.get('other_text') || '')});
  if (!causes.length) return null;
  return {causes, fix:String(data.get('fix') || ''), time_taken_minutes:Number(data.get('minutes') || 0)};
}
function causeRecord(record) {
  return `<li data-confirmed-record="${record.id}"><div>${record.current ? badge(t('current'), 'strong') : badge(t('correctedBy', record.corrected_by))} <small>${escape(t('record', record.id))}${record.corrects ? escape(t('corrects', record.corrects)) : ''}</small></div><ul>${record.causes.map(cause => `<li>${escape(cause.name)}</li>`).join('')}</ul><p>${escape(t('fixLine', record.fix, n(record.time_taken_minutes)))}</p>${record.reason ? `<p>${escape(t('reason', record.reason))}</p>` : ''}<small>${escape(record.recorded_by)} · ${escape(date(record.recorded_at))} ${escape(time(record.recorded_at))}</small></li>`;
}
function confirmedPanel(item) {
  const current = item.confirmed_cause;
  if (!current) return item.status === 'resolved' ? `<section id="confirmed-cause"><div class="eyebrow">${escape(t('confirmedCause'))}</div><p>${escape(t('confirmedNone'))}</p></section>` : '';
  const earlier = item.confirmed_cause_history.filter(record => !record.current).reverse();
  return `<section id="confirmed-cause" aria-label="${escape(t('confirmedCause'))}"><div class="eyebrow">${escape(t('confirmedHuman'))}</div><ol class="confirmed-records">${causeRecord(current)}</ol>${earlier.length ? `<details><summary>${escape(t('earlierRecords', earlier.length))}</summary><ol class="confirmed-records">${earlier.map(causeRecord).join('')}</ol></details>` : ''}<details><summary>${escape(t('correctCause'))}</summary><form id="correction-form"><small>${escape(t('correctionKeeps'))}</small>${causeFields(item)}<label>${escape(t('correctionReason'))}<textarea name="reason" aria-label="Correction reason" maxlength="500" rows="2" placeholder="${escape(t('correctionHint'))}"></textarea></label><button type="submit">${escape(t('saveCorrection'))}</button></form></details></section>`;
}
function deviationSection(item) {
  const list = item.deviations || [];
  const score = item.health_score;
  if (!list.length && !score) return '';
  const range = e => t('reportsRange', e.first_observation_id, e.last_observation_id);
  const items = list.length ? `<ul>${list.map(d => `<li><p>${escape(d.label)}</p><small>${escape(d.inference)} · ${escape(range(d.evidence))}</small></li>`).join('')}</ul>` : `<p>${escape(t('noDeviation'))}</p>`;
  const health = score ? `<p class="health-score">${escape(score.label)}</p><small>${escape(score.inference)} · ${escape(range(score.evidence))}</small>` : '';
  return `<section class="deviations"><div class="section-label"><h3>${escape(t('deviationsTitle'))}</h3>${badge(t('inference'), 'model')}</div>${items}${health}<p class="muted">${escape(t('deviationsNote'))}</p></section>`;
}
function forecastAvailability(forecast) {
  if (!forecast || forecast === 'unavailable') return escape(t('availabilityNone'));
  return escape(t('availabilityRuns', forecast.label));
}
function earlyWarningLines(warning) {
  return `<p class="early-warning">${escape(warning.label)}</p>${warning.detail ? `<small>${escape(warning.detail)}</small>` : ''}${warning.cause ? `<small>${escape(warning.cause)}</small>` : ''}`;
}
function earlyWarningSection(item) {
  const view = item.early_warning;
  if (!view) return '';
  const warned = view.warnings.length ? `<ul>${view.warnings.map(w => `<li><p>${escape(w.label)}</p><small>${escape(w.method)} · ${escape(t('hAhead', n(w.lead_hours)))} · ${escape(w.detail)}</small></li>`).join('')}</ul>` : '';
  const detail = view.detail && !view.warnings.length ? `<p>${escape(view.detail)}</p>` : '';
  // A warning before this incident is amber; "no early warning before this incident" is not a warning.
  return `<section class="deviations early-warning-section${view.warnings.length ? ' warn' : ' quiet'}"><div class="section-label"><h3>${escape(view.label)}</h3>${badge(t('inference'), 'model')}</div>${warned}${detail}<p class="muted">${escape(t('warningNote'))}</p></section>`;
}
// The incident explanation (#53): a fixed template's wording of the evidence pack. Each statement cites the evidence
// it rests on; each citation opens the signature-checked original report. SOP steps are shown verbatim, in the SOP's
// own language, safety steps marked. In the viewer's language (#55): a non-safety step the local model phrased in
// another language than the SOP's is marked with its language. Safety steps are only ever the SOP's approved
// wording (spec story 33); when the viewer reads another language, a code-owned label says so.
function explanationSection(item, {id = 'incident-explanation', mark = null} = {}) {
  const explained = item.explanation, pack = item.evidence_pack;
  if (!explained || !pack) return '';
  const language = explained.language || 'en', words = EXPLANATION_WORDS[language] || EXPLANATION_WORDS.en;
  const byId = new Map(pack.evidence.map(e => [e.id, e]));
  const cite = ids => ids.length ? `<span class="citations">${ids.map(id => `<button type="button" data-reference="${escape(byId.get(id)?.url || '/api/references/' + id)}" aria-label="${escape(words.open(id))}">#${id}</button>`).join('')}</span>` : '';
  const sop = pack.procedure?.language;
  const safety = sop && sop !== language ? words.approved(sop) : words.safety;
  const steps = list => list.length ? `<ol class="sop-steps"${sop ? ` lang="${escape(sop)}"` : ''}>${list.map(s => `<li${safetyClass(s)} data-step="${escape(s.id)}">${safetyMark(s, safety, language)}<p class="step-words"${s.language ? ` lang="${escape(s.language)}"` : ''}>${escape(s.instruction)}</p><small>${escape(s.section)}</small></li>`).join('')}</ol>` : '';
  const sections = explained.sections.map(section => `<section data-section="${escape(section.id)}"><h4>${escape(section.heading)}</h4><ul>${section.lines.map(line => `<li><p>${escape(line.text)}</p>${cite(line.evidence)}</li>`).join('')}</ul>${steps(section.steps || [])}</section>`).join('');
  // Which path wrote it is always shown by its exact name (#54, owner decision J8): "Model text", "Template (model
  // text rejected: <reason>)", "Template (model did not answer: <reason>)", "Template (model not asked: <reason>)",
  // or "Template" while the model has not worded this language. Model text is model output: blue.
  const writing = (item.investigation?.runs || []).some(run => ['queued','running'].includes(run.status));
  const label = shownPath(explained.path, explained.writer === 'model' ? 'model' : '');
  const reason = writing && explained.writer === 'template' && !explained.fallback ? `<p class="muted writer-state">${escape(words.writing)}</p>` : '';
  // A run words only the site's language live (#59); another language is worded when the viewer asks for it.
  const askable = explained.writer === 'template' && !explained.fallback && !writing && item.investigation?.availability === 'configured';
  const ask = askable ? `<p class="word-request"><span class="muted">${escape(words.notYet)}</span><button type="button" data-word-language="${escape(language)}" data-incident="${escape(item.id)}" data-base="${routeBase(item)}" data-version="${item.version}">${escape(words.ask)}</button></p>` : '';
  // `mark`: the earlier explanation of a record that became the incident episode, shown "before the stop" (ADR 0008).
  return `<section class="explanation${mark ? ' before-stop' : ''}" id="${escape(id)}" lang="${escape(language)}" aria-label="${escape(explained.title || t('explanationTitle'))}" data-writer="${escape(explained.writer)}" data-path="${escape(explained.path?.code || '')}"><div class="section-label"><h3>${escape(explained.title || t('explanationTitle'))}</h3>${mark ? badge(mark) : ''}</div>${label}${reason}${ask}${sections}<p class="muted">${escape(explained.notice)} ${escape(words.pack)} ${escape(explained.pack_id)}.</p></section>`;
}
// The exact name of the path that shows an explanation or an answer (owner decision J8), on its own line.
const shownPath = (path, tone) => path ? `<p class="shown-path ${tone}" role="status" data-path="${escape(path.code)}">${escape(path.label)}</p>` : '';
// Follow-up questions (#56): three suggested from the evidence pack, or the person's own. The local model answers from
// the pack alone; code checks the answer. A rejected or missing model answer shows the retrieval baseline (the pack's
// own lines matching the question), named "Evidence lines (...: <reason>)"; no support shows "Not in the evidence".
function followUpAnswer(answer, pack) {
  const byId = new Map(pack.evidence.map(e => [e.id, e]));
  const cite = ids => ids.length ? `<span class="citations">${ids.map(id => `<button type="button" data-reference="${escape(byId.get(id)?.url || '/api/references/' + id)}" aria-label="${escape(t('openEvidence', id))}">#${id}</button>`).join('')}</span>` : '';
  const lang = pack.procedure?.language;
  const label = shownPath(answer.path, answer.path?.code === 'model_answer' ? 'model' : '');
  const body = answer.status === 'not_in_evidence' ? `<p class="not-in-evidence">${escape(answer.refusal)}</p>`
    : `<ul>${answer.lines.map(line => `<li><p>${escape(line.text)}</p>${cite(line.evidence)}</li>`).join('')}</ul>${answer.steps.length ? `<ol class="sop-steps"${lang ? ` lang="${escape(lang)}"` : ''}>${answer.steps.map(s => `<li${safetyClass(s)} data-step="${escape(s.id)}">${safetyMark(s)}<p class="step-words">${escape(s.instruction)}</p><small>${escape(s.id)} · ${escape(s.section)}</small></li>`).join('')}</ol>` : ''}`;
  // An answer from before the stop (ADR 0008) stays in the thread, marked; it rests on the warning's evidence pack.
  const mark = answer.mark ? `<p class="asked-before-stop">${badge(answer.mark)}</p>` : '';
  return `<li class="follow-up-answer" data-answerer="${escape(answer.answerer)}" data-path="${escape(answer.path?.code || '')}" data-status="${escape(answer.status)}" data-before-stop="${answer.asked_before_stop ? 'true' : 'false'}"><div class="section-label"><h4>${escape(answer.question)}</h4></div>${mark}${label}${body}<small>${escape(answer.notice)}</small></li>`;
}
function followUpSection(item) {
  const view = item.follow_up, pack = item.evidence_pack;
  if (!view || !pack) return '';
  const episode = item.kind === 'warning' ? t('warningEpisode') : t('incidentEpisode');
  return `<section class="explanation follow-up" id="follow-up-questions" aria-label="${escape(t('followUps'))}" data-incident="${escape(item.id)}" data-base="${routeBase(item)}"><div class="section-label"><h3>${escape(t('followUps'))}</h3>${badge(t('packOnly'))}</div><div class="suggested">${view.suggested.map(q => `<button type="button" data-question="${escape(q)}">${escape(q)}</button>`).join('')}</div><form id="follow-up-form"><label for="follow-up-text">${escape(t('yourQuestion'))}</label><div class="ask-row"><input id="follow-up-text" name="question" maxlength="300" required autocomplete="off" placeholder="${escape(t('askAbout', episode))}"><button type="submit">${escape(t('ask'))}</button></div></form><p class="muted follow-up-status" role="status" aria-live="polite"></p><ol class="follow-up-answers">${view.answers.map(a => followUpAnswer(a, pack)).join('')}</ol><p class="muted">${escape(t('followUpNote', episode))}</p></section>`;
}
async function askFollowUp(question) {
  const panel = $('follow-up-questions');
  if (!panel || !question.trim()) return;
  const status = panel.querySelector('.follow-up-status'), controls = panel.querySelectorAll('button,input');
  for (const control of controls) control.disabled = true;
  status.textContent = t('answering');
  $('error').hidden = true;
  try {
    // A local model answer can take a minute on a laptop; the server bounds it.
    const base = panel.dataset.base || '/api/incidents/', identifier = encodeURIComponent(panel.dataset.incident);
    // Asked and answered in the viewer's language (#96); the thread is read back in it.
    const result = await readJSON(`${base}${identifier}/questions?lang=${encodeURIComponent(E.language())}`, {method:'POST', signal:AbortSignal.timeout(150000), headers:{'Content-Type':'application/json','X-Embodiq-Token':workflowData.write_token}, body:JSON.stringify({question, language:E.language()})});
    const item = await readJSON(base === '/api/warnings/' ? warningPath(identifier) : detailPath(identifier));
    const current = $('follow-up-questions');
    if (current && current.dataset.incident === item.id) { item.follow_up = item.follow_up || result.follow_up; current.outerHTML = followUpSection(item); }
  } catch (error) {
    status.textContent = '';
    showError(t('notAnswered') + error.message);
  } finally {
    for (const control of controls) if (control.isConnected) control.disabled = false;
  }
}
document.addEventListener('click', event => {
  const asked = event.target.closest('[data-question]');
  if (asked) askFollowUp(asked.dataset.question);
});
document.addEventListener('submit', event => {
  if (event.target.id !== 'follow-up-form') return;
  event.preventDefault();
  askFollowUp(event.target.elements.question.value);
});
function caseMemorySection(item) {
  const view = item.case_memory;
  if (!view) return '';
  const opened = value => `${escape(date(value))} ${escape(time(value))}`;
  const link = (id, text) => `<a href="${escape(url({event:id}))}" data-route>${text}</a>`;
  const cases = view.cases.map(c => `<li class="case-match"><p><strong>${escape(t('matchesCase', c.case))}</strong> · ${c.causes.map(escape).join(' + ')}</p><small>${escape(t('fixLine', c.fix, n(c.time_taken_minutes)))} · ${link(c.incident_id, escape(t('episodeOpened', '')) + opened(c.opened_at))} · ${escape(t('distance', n(c.distance)))}</small></li>`).join('');
  const counts = view.disagree ? `<p class="case-counts">${escape(t('casesDisagree'))}${view.counts.map(c => `${escape(c.name)} × ${escape(c.count)}`).join(' · ')}</p>` : '';
  const similar = view.similar_episodes.map(s => `<li class="similar-episode"><p>${escape(t('similarEpisode'))}</p><small>${link(s.incident_id, escape(t('episodeOpened', '')) + opened(s.opened_at))}${s.resolution_note ? ' · ' + escape(s.resolution_note) : ''} · ${escape(t('distance', n(s.distance)))}</small></li>`).join('');
  const recurrence = view.recurrence ? `<p class="recurrence">${escape(view.recurrence.text)}</p>` : '';
  const none = !view.cases.length && !view.similar_episodes.length ? `<p>${escape(view.fingerprint ? t('noClose') : t('noFingerprint'))}</p>` : '';
  const backend = `<small class="case-backend">${escape(view.backend.title)}${view.fallback ? escape(t('fallbackTo', view.fallback_reason || t('tspulseNotLoaded'))) : ''}</small>`;
  const below = view.below_level ? `<p class="below-level notice">${escape(view.below_level)}</p>` : '';
  const warned = view.warning_note ? `<p class="case-warning-note notice">${escape(view.warning_note)}</p>` : '';
  return `<section class="deviations case-memory"><div class="section-label"><h3>${escape(t('caseMemory'))}</h3>${badge(t('inference'), 'model')}</div>${warned}${below}${recurrence}${cases ? `<ul>${cases}</ul>` : ''}${counts}${similar ? `<ul>${similar}</ul>` : ''}${none}${backend}<p class="muted">${escape(view.label)}</p>${view.measured ? `<p class="measured-confidence muted">${escape(view.measured)}</p>` : ''}<p class="muted">${escape(t('caseNote'))}</p></section>`;
}
function likelyCausesSection(item) {
  const named = item.likely_causes;
  if (!named) return '';
  const check = named.unfamiliar;
  const range = t('reportsRange', named.evidence.first_observation_id, named.evidence.last_observation_id);
  if (check && check.flag) {
    const sop = check.first_checks;
    const steps = sop ? `<div class="first-checks"><h4>${escape(t('firstChecks', sop.title))}</h4><small>${escape(t('approvedSop', sop.id, sop.version))} · ${escape(sop.source.title)}, ${escape(sop.source.section)}</small><ol${sop.language ? ` lang="${escape(sop.language)}"` : ''}>${sop.steps.map(step => `<li${safetyClass(step)}>${safetyMark(step)}<p class="step-words">${escape(step.instruction)}</p></li>`).join('')}</ol></div>` : `<p>${escape(t('noFirstChecks'))}</p>`;
    return `<section class="deviations likely-causes unfamiliar"><div class="section-label"><h3>${escape(check.label)}</h3>${badge(t('inference'), 'model')}</div><p>${escape(check.text)}</p>${steps}<p class="muted">${escape(check.inference)} · ${escape(range)}. ${escape(t('inferredNotConfirmed'))}</p></section>`;
  }
  const causes = named.causes.length ? `<ul>${named.causes.map(c => `<li><p>${escape(c.name)}</p><small title="${escape(t('pValueTitle'))}">${escape(t('pValue', n(c.p_value)))}${c.below_level ? escape(t('belowLevel')) : ''}${c.shared ? escape(t('sharedCause', c.stations.join(t('and')))) : ''}</small></li>`).join('')}</ul>` : `<p>${escape(t('noKnownCause'))}</p>`;
  const missing = named.missing_sensors.length ? `<p class="muted">${escape(t('notReported', named.missing_sensors.join(', ')))}</p>` : '';
  const separating = (named.separating_sensors || []).map(s => `<p class="separating-sensor">${escape(s.text)}</p>`).join('');
  const measured = named.measured ? `<p class="measured-confidence muted">${escape(named.measured.text)}</p>` : '';
  return `<section class="deviations likely-causes"><div class="section-label"><h3>${escape(named.label)}</h3>${badge(t('inference'), 'model')}</div>${measured}${causes}${separating}${missing}<p class="muted">${escape(named.inference)} · ${escape(range)}. ${escape(t('inferredNotConfirmed'))}</p></section>`;
}
function renderInvestigation(item, full) {
  const target = $('investigation-panel');
  if (!target) return;
  const info = item.investigation, run = info.runs[0], active = info.runs.some(value => ['queued','running'].includes(value.status));
  const configured = info.availability === 'configured';
  const label = run ? runStatus(run.status) : configured ? t('ready') : t('notConfigured');
  target.innerHTML = `<div class="section-label"><h3>${escape(t('investigation'))}</h3>${badge(label)}</div>
    ${!configured ? `<p>${escape(info.setup || '')}</p>` : ''}
    <button type="button" data-investigate="${escape(item.id)}" data-base="${routeBase(item)}" data-version="${item.version}"${!configured || active ? ' disabled' : ''}>${escape(active ? t('inProgress') : run ? t('runNew') : t('run'))}</button>
    ${run ? `<p role="status">${escape(t('runFacts', runStatus(run.status), run.rounds, run.tool_calls))}</p>${run.error ? errorLine(run.error) : ''}<small>${escape(run.model)} · ${escape(date(run.created_at))} ${escape(time(run.created_at))}</small>` : `<p>${escape(t('noRun'))}</p>`}
    ${full ? run ? investigationReport(run) : `<p>${escape(t('readOnlyRun'))}</p>` : item.kind === 'warning' ? (run ? investigationReport(run) : '') : `<a href="${escape(url({view:'agents',event:item.id}))}" data-route>${escape(t('reportActivity'))}</a>`}`;
}
// A run's frozen context and report, read in the viewer's language (#104 words its step log).
const runContext = id => '/api/investigations/' + encodeURIComponent(id) + '?' + lang();
function investigationReport(run) {
  const result = run.result;
  if (result?.kind === 'explanation') {
    const shown = result.writer === 'model' ? t('modelPassed') : t('templateShown') + (result.fallback ? ' ' + result.fallback.reason : '');
    return `<article class="agent-report explanation-run"><div class="section-label"><h3>${escape(t('explanationWritten'))}</h3>${badge(result.path?.label || t(result.writer === 'model' ? 'modelText' : 'template'), result.writer === 'model' ? 'model' : '')}</div><p>${escape(shown)}</p><small>${escape(t('explanationFacts', result.pack_id, result.model_score || '–', result.template_score, n(result.seconds)))}</small></article>`;
  }
  const entries = values => values.map(entry => `<li><p>${escape(entry.text)}</p><div class="evidence-links">${entry.evidence_ids.map(id => `<button type="button" data-reference="/api/references/${id}">${escape(t('scopedEvidence', id))}</button>`).join('')}</div></li>`).join('');
  // Proposed steps are the approved source's own words and safety marks (agent.py), awaiting a person.
  const proposed = step => `<li${safetyClass(step)}>${safetyMark(step)}<p class="step-words">${escape(step.instruction)}</p><small>${escape(step.source.title)} · ${escape(step.procedure_id)} v${escape(step.procedure_version)} · §${escape(step.section)} · ${escape(step.step_id)}${step.fictional ? ' · ' + escape(t('fictionalOnly')) : ''}</small></li>`;
  const earlier = (agentData?.runs || []).filter(value => value.incident_id === run.incident_id).slice(1);
  return `<p class="source-warning"><strong>${escape(t('causeUnresolved'))}</strong> ${escape(t('unverified'))}</p>
    ${result ? `<article class="agent-report"><div class="section-label"><h3>${escape(t('modelReport'))}</h3>${badge(t('interpretation'), 'model')}</div><p class="summary">${escape(result.summary)}</p>
      <details><summary>${escape(t('findings', result.findings.length))}</summary><ul>${entries(result.findings)}</ul></details>
      <details><summary>${escape(t('hypotheses', result.likely_explanations.length))}</summary><ul>${entries(result.likely_explanations)}</ul></details>
      <details open><summary>${escape(t('unresolvedMissing'))}</summary><ul>${[...result.unresolved_causes,...result.missing_evidence].map(value => `<li>${escape(value)}</li>`).join('')}</ul></details>
      <details><summary>${escape(t('suggestedSteps', result.proposed_steps.length))}</summary>${result.proposed_steps.length ? `<ol class="proposed-steps">${result.proposed_steps.map(proposed).join('')}</ol><p>${escape(t('awaitingReview'))}</p>` : `<p>${escape(t('noProposed'))}</p>`}<a href="${escape(url({view:'plans',event:run.incident_id}))}" data-route>${escape(t('reviewPlan'))}</a></details></article>` : ''}
    <details class="agent-activity"><summary>${escape(t('readActivity', run.activity.length))}</summary><ol>${run.activity.map(receipt => `<li>${escape(time(receipt.at))} · ${escape(receipt.tool)} · ${escape(receipt.outcome)}</li>`).join('') || `<li>${escape(t('noReads'))}</li>`}</ol></details>
    <details><summary>${escape(t('constraintsHistory'))}</summary><ul>${run.constraints.map(value => `<li>${escape(value)}</li>`).join('')}</ul><button type="button" data-run-context="${escape(runContext(run.id))}">${escape(t('inspectContext'))}</button><p>${escape(t('frozenNote'))}</p>${earlier.map(value => `<p>${escape(runStatus(value.status))} · ${escape(time(value.created_at))}<button type="button" data-run-context="${escape(runContext(value.id))}">${escape(t('inspectPrevious'))}</button></p>`).join('')}</details>`;
}
let investigationPolling = false;
setInterval(async () => {
  if (investigationPolling || !agentData?.runs.some(run => ['queued','running'].includes(run.status))) return;
  investigationPolling = true;
  try {
    agentData = await readJSON('/api/agents?' + lang());
    for (const label of document.querySelectorAll('[data-agent-status]')) label.textContent = agentStatus(label.dataset.agentStatus);
    const selected = state();
    if (['incidents','agents','warnings'].includes(selected.view) && selected.event) {
      const item = await readJSON((selected.view === 'warnings' ? warningPath : detailPath)(selected.event));
      if (state().event === selected.event && state().view === selected.view) {
        renderInvestigation(item, selected.view === 'agents');
        const panel = $('incident-explanation'), fresh = explanationSection(item);
        if (panel && fresh) panel.outerHTML = fresh;  // the run may have written the incident explanation
      }
    }
  } catch (error) { showError(t('progressUnavailable') + error.message); }
  finally { investigationPolling = false; }
}, 800);
function listProgress(identifier) {
  const saved = workflowData?.checklists?.find(item => item.incident_id === identifier);
  return saved ? `${escape(t('stepsComplete', saved.progress.complete, saved.progress.total))} · v${escape(saved.procedure_version)}` : escape(t('noChecklistReview'));
}
function planBadge(plan) {
  const checklist = plan.checklist;
  return checklist ? badge(t('stepsComplete', checklist.progress.complete, checklist.progress.total)) : badge(t(plan.state === 'ready' ? 'sourceReady' : 'procedureNeeded'));
}
function sourceDescription(procedure) {
  return `${escape(procedure.source.title)} · ${escape(procedure.source.id)} · ${escape(procedure.source.section)}<small>${escape(t('procedureVersion', procedure.id, procedure.version))}</small>`;
}
// An approved source's steps, word for word, safety steps marked.
function sourceSteps(procedure) {
  return `<ol class="source-steps">${procedure.steps.map(step => `<li${safetyClass(step)}>${safetyMark(step)}<strong>${escape(step.section)} · ${escape(step.id)}</strong><p class="step-words">${escape(step.instruction)}</p></li>`).join('')}</ol>`;
}
const STEP_STATES = ['pending', 'in-progress', 'complete'];
const stepState = state => STEP_STATES.includes(state) ? t('st_' + state) : state;
// A shared checklist step: the source's words (safety marked), who acted last, and its shared state.
function checklistStep(step) {
  const when = date(step.updated_at) + ' ' + time(step.updated_at);
  return `<li${safetyClass(step)}><div>${safetyMark(step)}<small>${escape(t('stepSource', step.section, step.id))}</small><p class="step-words">${escape(step.instruction)}</p><small>${escape(t('lastAction', step.updated_by, when))}</small></div><form data-step="${escape(step.id)}"><label>${escape(t('sharedState'))}<select aria-label="${escape(t('stateFor', step.id))}" name="state">${STEP_STATES.map(value => `<option value="${value}"${value === step.state ? ' selected' : ''}>${escape(stepState(value))}</option>`).join('')}</select></label><button type="submit">${escape(t('saveStep'))}</button></form></li>`;
}
function renderPlanDetail(item) {
  const plan = item.response_plan, checklist = plan.checklist, route = '/api/incidents/' + item.id;
  const sources = plan.applicable_procedures, plans = state().view === 'plans';
  const kinds = procedure => procedure.applicability.incident_kinds.map(kind => escape(KINDS.includes(kind) ? t('k_' + kind) : kind)).join(', ');
  const history = event => event.step_id ? escape(event.step_id) + ': ' + escape(stepState(event.from_state)) + ' → ' + escape(stepState(event.state)) : escape(t('createdFromSource'));
  const catalog = state => t('catalogState', ['changed', 'unavailable'].includes(state) ? t('cat_' + state) : state);
  $('detail').innerHTML = `<div class="detail-heading"><div class="eyebrow">${escape(t('incidentResponse', item.response_team))}</div><h2>${escape(item.title)}</h2><div class="identity"><strong>${escape(item.asset_name)}</strong><span class="muted">${escape(item.location || t('locationNone'))}</span>${planBadge(plan)}${badge(t('teamStatus', t('s_' + item.status)))}</div><div class="plan-links"><a href="${escape(url({view:'incidents',event:item.id}))}" data-route>${escape(t('incidentLog'))}</a><a href="${escape(url({view:plans ? 'checklists' : 'plans',event:item.id}))}" data-route>${escape(t(plans ? 'sharedChecklistLink' : 'responsePlanLink'))}</a></div></div>
    <div class="plan-body"><p class="summary">${escape(item.summary)}</p><section class="plan-context"><h3>${escape(t('sharedTeam'))}</h3><p>${escape(item.response_team)} · ${item.stakeholders.length ? item.stakeholders.map(escape).join(' · ') : escape(t('stakeholdersNone'))}</p><small>${escape(t('recoveryLine', t(item.recovery === 'reported' ? 'recoveryReported' : 'unconfirmed')))}</small><div class="evidence-links">${item.references.map(ref => `<button type="button" data-reference="${escape(ref.url)}">${escape(ref.kind === 'diagnostic' ? t('collectionRecord') : t('report'))} #${ref.row_id}</button>`).join('')}</div></section>
    ${plan.catalog_error ? `<div class="catalog-notice">${errorLine(plan.catalog_error + (checklist ? t('catalogRetained') : ''))}</div>` : ''}
    ${checklist ? `<section class="procedure-card"><div class="section-label"><h3>${escape(t('appliedSnapshot'))}</h3>${badge(checklist.procedure.fictional ? t('fictionalOnly') : t('declaredApproved'), checklist.procedure.fictional ? 'strong' : '')}</div><p>${escape(t('titleVersion', checklist.procedure.source.title, checklist.procedure.version))}</p><button type="button" data-source="${escape(checklist.source_url)}">${escape(t('inspectRetained'))}</button><details><summary>${escape(t('provenance'))}</summary><p>${sourceDescription(checklist.procedure)}</p><small>${escape(t('createdBy', checklist.created_by, date(checklist.created_at) + ' ' + time(checklist.created_at), checklist.version))}</small>${checklist.catalog_state === 'unchanged' ? `<small>${escape(t('catalogMatches'))}</small>` : ''}</details>${checklist.catalog_state !== 'unchanged' ? `<p class="source-warning">${escape(catalog(checklist.catalog_state))}</p>` : ''}</section>
      <div class="section-label"><h3>${escape(t('sharedChecklist'))}</h3><span>${escape(t('ofComplete', checklist.progress.complete, checklist.progress.total))}</span></div><ol class="checklist-steps">${checklist.steps.map(checklistStep).join('')}</ol>
      <details class="checklist-history"><summary>${escape(t('teamActivity', checklist.history.length, checklist.history_truncated))}</summary><ol class="event-log">${checklist.history.slice().reverse().map(event => `<li><time>${escape(date(event.at))} · ${escape(time(event.at))} · ${escape(event.actor)}</time><p>${history(event)}</p></li>`).join('')}</ol></details>` : sources.length ? `<div class="section-label"><h3>${escape(t('reviewSources'))}</h3>${badge(t('noChecklistYet'))}</div>${sources.map((procedure,index) => `<article class="procedure-card">${badge(procedure.fictional ? t('fictionalNoApproval') : t('declaredApproved'), 'strong')}<h3>${escape(procedure.title)}</h3><p>${sourceDescription(procedure)}</p><details><summary>${escape(t('readSource'))}</summary><p>${escape(procedure.applicability.source)} · ${escape(procedure.applicability.endpoint)} · ${kinds(procedure)}</p>${sourceSteps(procedure)}</details><button type="button" data-create="${index}">${escape(t('createChecklist'))}</button></article>`).join('')}` : `<article class="procedure-card">${badge(t('procedureNeeded'), 'strong')}<h3>${escape(t('reviewTask'))}</h3><p>${escape(plan.review_task)}</p><small>${escape(t('fictionalMatching'))}</small></article>`}</div>`;
  for (const button of document.querySelectorAll('[data-create]')) button.addEventListener('click', async () => {
    const procedure = sources[Number(button.dataset.create)];
    button.disabled = true;
    await action(route + '/checklist', {version:item.version,actor:actor(),procedure_id:procedure.id,procedure_version:procedure.version,source_signature:procedure.source_signature});
    button.disabled = false;
  });
  for (const form of document.querySelectorAll('form[data-step]')) form.addEventListener('submit', async event => {
    event.preventDefault(); const submit = form.querySelector('button'); submit.disabled = true;
    await action(route + '/checklist/steps/' + encodeURIComponent(form.dataset.step), {version:checklist.version,actor:actor(),state:new FormData(form).get('state')});
    submit.disabled = false;
  });
}
function actor() { return $('actor').value.trim(); }
async function readJSON(route, options = {}) {
  const response = await fetch(route, {cache:'no-store',signal:AbortSignal.timeout(10000),...options});
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || t('requestFailed'));
  return body;
}
// The page's error box: neutral, an icon and the word "Error" before the message (owner, 2026-11-28).
function showError(message) { $('error').innerHTML = errorMark() + escape(message); $('error').hidden = false; }
async function action(route, body) {
  $('error').hidden = true;
  try {
    if (body.actor !== undefined && !body.actor) throw new Error(t('actorFirst'));
    // `?lang=`: a refused action says why in the viewer's language (the action itself takes no language).
    await readJSON(route + '?lang=' + encodeURIComponent(E.language()),{method:'POST',headers:{'Content-Type':'application/json','X-Embodiq-Token':workflowData.write_token},body:JSON.stringify(body)});
    await refresh();
  } catch (error) { showError(error.message); }
}
function renderLive() {
  renderOverviewAssets();
  const target = $('current-assessment');
  if (!target) return;
  const previous = target.querySelector('details')?.open;
  const stale = !live || (performance.now() - liveReceived) / 1000 > (live.expiry_seconds || 6);
  const sources = live?.sources || [];
  const unknown = stale || !sources.length || sources.every(source => source.machine.state === 'unknown');
  target.innerHTML = `<details class="live-box"${previous ? ' open' : ''}><summary>${escape(t('currentAssessment'))} ${badge(unknown ? t('machineUnknown') : t('separate'))}</summary>${!sources.length ? `<p>${escape(t('noLiveStatus'))}</p>` : sources.map(source => {
    const age = source.collection.last_heartbeat_at ? (Date.parse(live.checked_at) - Date.parse(source.collection.last_heartbeat_at)) / 1000 + (performance.now() - liveReceived) / 1000 : Infinity;
    const expired = stale || source.collection.state === 'connected' && age > live.expiry_seconds;
    const fault = !expired && source.machine.state === 'fault';
    return `<article><strong>${escape(source.source)}</strong><p>${escape(source.endpoint)}</p><div class="live-states">${badge(t('collection', expired ? t('outOfDate') : source.collection.label))}${badge(t('machine', expired ? t('unknown') : source.machine.label), fault ? 'fault' : '')}</div></article>`;
  }).join('')}<p>${escape(t('liveExpires'))}</p></details>`;
}
async function refresh() {
  if (pending) { again = true; return; }  // a language switch while a fetch runs: fetch again in that language
  pending = true; again = false; $('refresh').disabled = true; $('error').hidden = true;
  try {
    const params = new URLSearchParams(location.search), query = new URLSearchParams();
    for (const key of ['start', 'end', 'limit']) if (params.has(key)) query.set(key, params.get(key));
    query.set('lang', E.language());
    const results = await Promise.allSettled([readJSON('/api/workspace?' + query),readJSON('/api/incidents?' + lang()),readJSON('/api/agents?' + lang()),readJSON('/api/overview?' + lang())]);
    if (results[0].status === 'fulfilled') {
      data = results[0].value; live = data.live; liveReceived = performance.now();
    } else {
      data = data || {events:[],sources:[],available:false,window:{start:null,end:null,limit:500},live:null};
      live = null; showError(t('evidenceUnavailable'));
    }
    if (results[1].status === 'fulfilled') workflowData = results[1].value;
    else showError(t('workflowUnavailable') + results[1].reason.message);
    if (results[2].status === 'fulfilled') agentData = results[2].value;
    else showError(t('investigatorUnavailable') + results[2].reason.message);
    overviewData = results[3].status === 'fulfilled' ? results[3].value : null;
    currentOverview = overviewData;
    if (currentOverview) overviewReceived = performance.now();
    $('background-status').textContent = '';
    if (data.live?.checked_at) $('updated').textContent = t('updated', time(data.live.checked_at));
    $('loading').hidden = true; $('workspace').hidden = false; render();
  } catch (error) {
    $('loading').hidden = true;
    showError(t('evidenceFailed') + (data ? t('notRefreshed') : ''));
    live = null; renderLive();
  } finally {
    pending = false; $('refresh').disabled = false;
    if (again) refresh();
  }
}
document.addEventListener('click', event => {
  const link = event.target.closest('[data-view],[data-route],[data-event]');
  if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault(); history.pushState({}, '', link.href); render();
});
$('refresh').addEventListener('click', refresh);
$('sync').addEventListener('click', async () => {
  $('sync').disabled = true;
  await action('/api/incidents/sync', {limit:500});
  $('sync').disabled = false;
});
try { $('actor').value = localStorage.getItem('embodiq-actor') || ''; } catch {}
$('actor').addEventListener('input', () => { try { localStorage.setItem('embodiq-actor', $('actor').value); } catch {} });
document.addEventListener('click', async event => {
  const read = event.target.closest('[data-read]'), ref = event.target.closest('[data-reference],[data-source],[data-run-context]');
  const start = event.target.closest('[data-investigate]'), word = event.target.closest('[data-word-language]');
  if (word) {
    word.disabled = true;
    await action((word.dataset.base || '/api/incidents/') + word.dataset.incident + '/investigations', {version:Number(word.dataset.version), language:word.dataset.wordLanguage});
    if (word.isConnected) word.disabled = false;
  }
  if (start) {
    start.disabled = true;
    await action((start.dataset.base || '/api/incidents/') + start.dataset.investigate + '/investigations', {version:Number(start.dataset.version)});
    if (start.isConnected) start.disabled = false;
  }
  if (event.target.closest('[data-attach]')) await action('/api/incidents/sync',{limit:500,new_dataset:true});
  if (read) {
    const item = workflowData.notifications.find(item => item.id === Number(read.dataset.read));
    await action('/api/notifications/' + item.id + '/read',{version:item.version,actor:actor()});
  }
  if (ref) {
    $('inspection-title').textContent = ref.dataset.runContext ? t('frozenContext') : ref.dataset.source ? t('retainedSource') : t('verified');
    $('evidence-json').textContent = t('readingSource'); $('evidence-dialog').showModal();
    try { $('evidence-json').textContent = JSON.stringify(await readJSON(ref.dataset.reference || ref.dataset.source || ref.dataset.runContext),null,2); }
    catch (error) { $('evidence-json').textContent = t('error') + ': ' + error.message; }
  }
});
window.addEventListener('popstate', render);
let backgroundPending = false;
setInterval(async () => {
  if (backgroundPending || pending) return;
  backgroundPending = true;
  try {
    const [evidence, workflow, agents, overview] = await Promise.all([
      readJSON('/api/evidence?' + lang()),readJSON('/api/incidents?' + lang()),readJSON('/api/agents?' + lang()),readJSON('/api/overview?' + lang())]);
    if (pending) return;  // a language switch started a full fetch meanwhile: keep its answer
    live = evidence.live; liveReceived = performance.now();
    if (live?.checked_at) $('updated').textContent = t('updated', time(live.checked_at));
    const changed = JSON.stringify(workflowData) !== JSON.stringify(workflow) ||
      agentFingerprint(agentData) !== agentFingerprint(agents) || JSON.stringify(overviewData?.counts) !== JSON.stringify(overview.counts);
    // Current asset assessments have their own receipt time. Workflow edits may defer
    // the form/inbox render, but must never retain an older machine snapshot as current.
    currentOverview = overview; overviewReceived = performance.now();
    const editing = document.activeElement?.matches('input,textarea,select') || $('evidence-dialog').open;
    if (changed && editing) $('background-status').textContent = t('newUpdates');
    else {
      workflowData = workflow; agentData = agents; overviewData = overview;
      if (changed) { $('background-status').textContent = ''; render(); }
    }
  } catch { live = null; }
  finally { backgroundPending = false; renderLive(); }
}, 2000);
setInterval(renderLive, 1000);
// The first fetch waits for the viewer's language (their pick, or the site's default); then each EN/DE switch in the
// header fetches every word again, the server's too.
E.ready.then(() => { E.onLanguage(() => refresh()); refresh(); });

function renderOverviewAssets() {
  const target = $('overview-assets');
  if (!target) return;
  const stale = !currentOverview || (performance.now() - overviewReceived) / 1000 > 6;
  const expanded = new Set([...target.querySelectorAll('[data-source-identity][open]')].map(item => item.dataset.sourceIdentity));
  target.innerHTML = (currentOverview?.assets || []).map(asset => {
    const fault = !stale && asset.machine.state === 'fault', warned = !stale && asset.early_warning;
    return `<article class="source-card"><div class="eyebrow">${escape(asset.configured ? t('configuredAsset') : t('unconfiguredSource'))}${asset.demo ? escape(t('fictionalDemo')) : ''}</div><h3>${escape(asset.name)}</h3><p>${escape(asset.location || t('locationNone'))}</p><div class="live-states">${badge(t('machine', stale ? t('unknown') : asset.machine.label), fault ? 'fault' : '')}${badge(t('collection', stale ? t('statusUnavailable') : asset.collection.label))}</div><p>${escape(stale ? t('awaiting') : asset.machine.detail)}</p>${warned ? `<div class="asset-warning warn" title="${escape(t('inference'))}: ${escape(asset.early_warning.inference)}">${earlyWarningLines(asset.early_warning)}</div>` : ''}<details data-source-identity="${escape(asset.source + '\n' + asset.endpoint)}"${expanded.has(asset.source + '\n' + asset.endpoint) ? ' open' : ''}><summary>${escape(t('sourceIdentity'))}</summary><small>${escape(asset.source)}</small><p>${escape(asset.endpoint)}</p></details><a href="${escape(url({view:'incidents',q:asset.name,event:null}))}" data-route>${escape(t('teamIncidents'))}</a></article>`;
  }).join('') || `<div class="empty"><h2>${escape(t('noAssets'))}</h2><p>${escape(t('noAssetsText'))}</p></div>`;
}
function watchControls() {
  const watch = agentData?.watch;
  if (!watch) return `<p class="notice">${escape(t('watchUnavailable'))}</p>`;
  const attempt = item => `<p><a href="${escape(url({view:'agents',event:item.incident_id}))}" data-route>${escape(t('attemptLink'))}</a> · ${escape(time(item.at))} · ${item.error ? errorMark() + escape(item.error) : escape(t(item.run_id ? 'attemptDispatched' : 'attemptClaimed'))}</p>`;
  return `<section class="watch-controls"><div class="section-label"><h2>${escape(t('watchTitle'))}</h2>${badge(watchLabel(watch.status))}</div><p>${escape(t('watchReads', watch.sync_limit, n(watch.interval_seconds)))}</p><form id="watch-form"><label><input type="checkbox" name="enabled"${watch.enabled ? ' checked' : ''}> ${escape(t('watchEnabled'))}</label><label><input type="checkbox" name="automatic"${watch.automatic ? ' checked' : ''}${agentData.availability !== 'configured' ? ' disabled' : ''}> ${escape(t('watchAutomatic'))}</label><label>${escape(t('watchLimit'))} <input type="number" name="limit" min="1" max="100" value="${watch.limit}" required></label><button type="submit">${escape(t('watchSave'))}</button></form><p role="status">${escape(t('watchUsed', watch.used, watch.remaining, watch.limit))}</p><small>${escape(t('watchNote'))} ${escape(watch.last_sync ? t('lastSync', time(watch.last_sync)) : t('noSync'))}</small>${watch.error ? errorLine(watch.error + t('watchReplaced')) : ''}<details><summary>${escape(t('attempts', watch.attempts.length))}</summary>${watch.attempts.map(attempt).join('') || `<p>${escape(t('noAttempts'))}</p>`}</details></section>`;
}
// Each model layer's server thread (/api/agents model_workers): running, stopped, or in error with its message.
function modelWorkers() {
  const workers = agentData?.model_workers || [];
  const worker = item => `<li data-worker="${escape(item.worker)}"><strong>${escape(item.worker)}</strong>${badge(['running', 'error', 'stopped'].includes(item.state) ? t('ws_' + item.state) : item.state)}<small>${escape(t('errorsSeen', item.errors, item.since ? date(item.since) + ' ' + time(item.since) : ''))}</small>${item.state === 'error' && item.error ? errorLine(item.error) : ''}</li>`;
  return `<section class="model-workers" id="model-workers"><h2>${escape(t('workersTitle'))}</h2><p class="muted">${escape(t('workersIntro'))}</p>${workers.length ? `<ul class="workers">${workers.map(worker).join('')}</ul>` : `<p>${escape(t('noWorkers'))}</p>`}</section>`;
}
function renderWatchForm() {
  $('watch-form')?.addEventListener('submit', async event => {
    event.preventDefault();
    const form = new FormData(event.target);
    await action('/api/watch', {enabled:form.has('enabled'),automatic:form.has('automatic'),limit:Number(form.get('limit'))});
  });
}

function agentFingerprint(info) {
  if (!info) return '';
  const watch = {...info.watch}; delete watch.last_sync;
  return JSON.stringify({availability:info.availability,watch,runs:info.runs.map(run => [run.id,run.status,run.rounds,run.tool_calls])});
}

function watchLabel(status) { return t('watch_' + (['off','detection_only','automatic','automatic_unavailable'].includes(status) ? status : 'unavailable')); }
