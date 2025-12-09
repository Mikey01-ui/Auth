/**
 * GP DIRECT - TRIAGE SYSTEM
 * Client-side JavaScript Logic
 * Handles API calls, DOM manipulation, and user interactions
 */

// ========== GLOBAL STATE ==========
let userLocation = null; // {lat, lng}
let deliverySimulation = null; // Active delivery tracking
let lastCalendarURL = null; // Stored Google Calendar URL for latest appointment
// lastCalendarURL defined earlier; ensure we don't redeclare

// ========== DOM ELEMENTS ==========
const triageForm = document.getElementById('triage-form');
const symptomsInput = document.getElementById('symptoms');
const loadingSection = document.getElementById('loading-section');
const resultsSection = document.getElementById('results-section');
const resultCard = document.getElementById('result-card');
const actionArea = document.getElementById('action-area');
const extraInfo = document.getElementById('extra-info');
const newTriageBtn = document.getElementById('new-triage');
// ======= Voice Input (English Only) =======
const recordBtn = document.getElementById('record-btn');
const stopBtn = document.getElementById('stop-btn');
const recordStatus = document.getElementById('record-status');
const recordBtnText = document.getElementById('record-btn-text');
const clearTranscriptBtn = document.getElementById('clear-transcript');

let recognition = null;
let isRecording = false;
let userStopped = false; // prevents auto-restart when user intentionally stops
let accumulatedTranscript = '';
const SPEECH_LANG = 'en-US'; // enforce English only
// Emergency voice trigger phrases (case-insensitive). If any appear in final transcript,
// we fast-path to an URGENT state and auto-dispatch an ambulance.
const EMERGENCY_VOICE_PHRASES = [
    "can't breathe","cannot breathe","difficulty breathing","severe chest pain","chest pain",
    "stroke","stroke symptoms","uncontrolled bleeding","bleeding a lot","can't move",
    "can't feel","loss of consciousness","fainting","passed out","seizure","severe allergic reaction",
    "anaphylaxis","no pulse","not responsive","can't see","vision loss"
];
let emergencyTriggered = false; // guard to prevent multiple triggers

// Waveform variables
let audioContext = null;
let analyser = null;
let micSource = null;
let waveAnimId = null;
const waveCanvas = document.getElementById('wave-canvas');
const waveCtx = waveCanvas ? waveCanvas.getContext('2d') : null;
const waveformWrapper = document.getElementById('waveform-wrapper');
// Geolocation UI elements
const geoStatusEl = document.getElementById('geo-status');
const requestGeoBtn = document.getElementById('request-geo');

// --- Geolocation Permission & Acquisition ---
async function initGeolocationStatus() {
    if (!navigator.geolocation) {
        geoStatusEl.style.display = 'block';
        geoStatusEl.style.background = '#ffebee';
        geoStatusEl.style.color = '#b71c1c';
        geoStatusEl.innerHTML = '❌ Geolocation not supported in this browser.';
        return;
    }
    try {
        if (navigator.permissions && navigator.permissions.query) {
            const perm = await navigator.permissions.query({ name: 'geolocation' });
            updateGeoBanner(perm.state);
            perm.onchange = () => updateGeoBanner(perm.state);
        } else {
            // Fallback: show prompt button
            updateGeoBanner('prompt');
        }
    } catch (e) {
        console.warn('Permissions API error:', e);
        updateGeoBanner('prompt');
    }
}

function updateGeoBanner(state) {
    if (!geoStatusEl) return;
    geoStatusEl.style.display = 'block';
    switch (state) {
        case 'granted':
            geoStatusEl.style.background = '#e8f5e9';
            geoStatusEl.style.color = '#1b5e20';
            geoStatusEl.innerHTML = '✅ Location access granted.';
            requestGeoBtn.style.display = 'none';
            // If we have not yet stored userLocation, attempt to fetch silently
            if (!userLocation) navigator.geolocation.getCurrentPosition(p => {
                userLocation = { lat: p.coords.latitude, lng: p.coords.longitude };
                console.log('[Geo] Cached userLocation', userLocation);
            });
            break;
        case 'denied':
            geoStatusEl.style.background = '#ffebee';
            geoStatusEl.style.color = '#b71c1c';
            geoStatusEl.innerHTML = '🚫 Location denied. Click “Enable Location” after adjusting browser permissions.';
            requestGeoBtn.style.display = 'inline-flex';
            break;
        default:
            geoStatusEl.style.background = '#e3f2fd';
            geoStatusEl.style.color = '#0d47a1';
            geoStatusEl.innerHTML = '📍 Location permission not yet granted. Click “Enable Location” to allow precise delivery tracking.';
            requestGeoBtn.style.display = 'inline-flex';
    }
}

function ensureLocationPermission(onSuccess) {
    if (userLocation) {
        onSuccess();
        return;
    }
    if (!navigator.geolocation) {
        alert('Geolocation not supported. Using fallback (Amsterdam).');
        userLocation = { lat: 52.3676, lng: 4.9041 };
        onSuccess();
        return;
    }
    navigator.geolocation.getCurrentPosition(
        pos => {
            userLocation = { lat: pos.coords.latitude, lng: pos.coords.longitude };
            updateGeoBanner('granted');
            onSuccess();
        },
        err => {
            console.warn('[Geo] Error acquiring position', err);
            if (err.code === err.PERMISSION_DENIED) {
                updateGeoBanner('denied');
                alert('Location permission denied. Enable it in browser settings to track delivery accurately.');
            }
            // Fallback anyway
            userLocation = { lat: 52.3676, lng: 4.9041 };
            onSuccess();
        },
        { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
    );
}

requestGeoBtn && requestGeoBtn.addEventListener('click', () => {
    ensureLocationPermission(() => {
        console.log('[Geo] Permission flow completed. userLocation=', userLocation);
    });
});

// Initialize geolocation banner early
initGeolocationStatus();

function initWaveformStream() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        console.warn('getUserMedia not supported');
        return;
    }
    if (audioContext) return; // already initialized
    audioContext = new (window.AudioContext || window.webkitAudioContext)();
    navigator.mediaDevices.getUserMedia({ audio: true }).then(stream => {
        micSource = audioContext.createMediaStreamSource(stream);
        analyser = audioContext.createAnalyser();
        analyser.fftSize = 2048;
        micSource.connect(analyser);
        waveformWrapper.style.display = 'block';
        drawWaveform();
    }).catch(err => {
        console.warn('Microphone access denied for waveform:', err);
    });
}

function drawWaveform() {
    if (!analyser || !waveCtx) return;
    const bufferLength = analyser.fftSize;
    const dataArray = new Uint8Array(bufferLength);
    waveCtx.clearRect(0, 0, waveCanvas.width, waveCanvas.height);

    const draw = () => {
        waveAnimId = requestAnimationFrame(draw);
        analyser.getByteTimeDomainData(dataArray);
        waveCtx.fillStyle = '#0d47a1';
        waveCtx.fillRect(0, 0, waveCanvas.width, waveCanvas.height);
        waveCtx.lineWidth = 2;
        waveCtx.strokeStyle = '#fff';
        waveCtx.beginPath();
        const sliceWidth = waveCanvas.width * 1.0 / bufferLength;
        let x = 0;
        for (let i = 0; i < bufferLength; i++) {
            const v = dataArray[i] / 128.0; // center around 1
            const y = (v * waveCanvas.height) / 2;
            if (i === 0) {
                waveCtx.moveTo(x, y);
            } else {
                waveCtx.lineTo(x, y);
            }
            x += sliceWidth;
        }
        waveCtx.lineTo(waveCanvas.width, waveCanvas.height / 2);
        waveCtx.stroke();
    };
    draw();
}

function stopWaveform() {
    if (waveAnimId) cancelAnimationFrame(waveAnimId);
    waveAnimId = null;
    if (waveCtx && waveCanvas) {
        waveCtx.clearRect(0, 0, waveCanvas.width, waveCanvas.height);
    }
}

function initSpeech() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
        recordStatus.innerHTML = '<span style="color:#b71c1c">⚠️ Voice input not supported in this browser.</span>';
        recordBtn.disabled = true;
        return;
    }
    recognition = new SpeechRecognition();
    recognition.lang = SPEECH_LANG;
    recognition.interimResults = true;
    recognition.continuous = true;

    recognition.onstart = () => {
        isRecording = true;
        userStopped = false;
        recordBtn.style.display = 'none';
        stopBtn.style.display = 'inline-flex';
        clearTranscriptBtn.style.display = 'inline-flex';
        recordStatus.innerHTML = '<span style="color:#00695c">🎙️ Listening (English)…</span>';
    };

    recognition.onresult = (event) => {
        let interim = '';
        for (let i = event.resultIndex; i < event.results.length; i++) {
            const res = event.results[i];
            const transcript = res[0].transcript;
            if (res.isFinal) {
                accumulatedTranscript += transcript.trim() + ' ';
                checkEmergencyTranscript(transcript.trim());
            } else {
                interim += transcript;
            }
        }
        const combined = (accumulatedTranscript + ' ' + interim).trim();
        symptomsInput.value = combined;
    };

    recognition.onerror = (e) => {
        console.error('Speech recognition error:', e);
        if (e.error === 'not-allowed') {
            recordStatus.innerHTML = '<span style="color:#b71c1c">Microphone permission denied. Enable mic to use voice input.</span>';
            stopVoice();
            return;
        }
        recordStatus.innerHTML = '<span style="color:#e65100">⚠️ ' + (e.error || 'Speech error') + '</span>';
    };

    recognition.onend = () => {
        isRecording = false;
        stopBtn.style.display = 'none';
        recordBtn.style.display = 'inline-flex';
        recordBtnText.textContent = 'Resume Voice Input';
        if (!userStopped) {
            // Auto-restart to improve reliability (Chrome sometimes ends unexpectedly)
            recordStatus.innerHTML = '<span style="color:#607d8b">Reconnecting…</span>';
            setTimeout(() => {
                if (!userStopped) {
                    try { recognition.start(); } catch (err) { console.warn('Auto-restart failed:', err); }
                }
            }, 500);
        } else {
            recordStatus.innerHTML = '<span style="color:#455a64">⏸️ Recording stopped.</span>';
        }
    };
}

function startVoice() {
    if (!recognition) return;
    if (isRecording) {
        console.warn('Recognition already running');
        return;
    }
    accumulatedTranscript = symptomsInput.value.trim() + ' ';
    try { recognition.start(); } catch (e) { console.warn('Start attempt failed:', e); }
    // Resume audio context if suspended (Chrome on first interaction)
    if (audioContext && audioContext.state === 'suspended') {
        audioContext.resume().catch(err => console.warn('AudioContext resume failed:', err));
    }
    initWaveformStream();
}

function stopVoice() {
    userStopped = true;
    if (recognition && isRecording) {
        try { recognition.stop(); } catch (e) { console.warn('Stop attempt failed:', e); }
    }
    stopWaveform();
}

recordBtn && recordBtn.addEventListener('click', startVoice);
stopBtn && stopBtn.addEventListener('click', stopVoice);
clearTranscriptBtn && clearTranscriptBtn.addEventListener('click', () => {
    accumulatedTranscript = '';
    symptomsInput.value = '';
    recordStatus.innerHTML = '<span style="color:#455a64">Transcript cleared. Ready to record again.</span>';
});

initSpeech();

function checkEmergencyTranscript(text) {
    if (emergencyTriggered) return;
    const lower = text.toLowerCase();
    const matched = EMERGENCY_VOICE_PHRASES.find(p => lower.includes(p));
    if (matched) {
        emergencyTriggered = true;
        showEmergencyOverride(matched, text);
    }
}

function showEmergencyOverride(triggerPhrase, fullText) {
    // Provide immediate UI feedback
    loadingSection.classList.add('hidden');
    resultsSection.classList.remove('hidden');
    resultCard.className = 'status-card urgent';
    const explanation = `Detected emergency phrase: "${triggerPhrase}" in voice input.`;
    resultCard.innerHTML = `
        <div class="status-badge">🚨 EMERGENCY</div>
        <h3>Immediate Action Required</h3>
        <p>Automatic escalation based on your spoken symptoms.</p>
        <div class="ai-explanation"><strong>Reason:</strong> ${explanation}</div>
        <div style="margin-top:1rem; padding:0.75rem; background:#fff3cd; border-left:4px solid #ff9800; border-radius:8px; font-size:0.9rem;">
            An ambulance is being dispatched now. Stay calm and remain in a safe location.
        </div>
    `;
    actionArea.innerHTML = '';
    extraInfo.innerHTML = `
        <div style="text-align:center; padding:2rem; background:#ffebee; border-radius:12px;">
            <div style="font-size:3rem; margin-bottom:1rem;">🚑</div>
            <p style="font-size:1.1rem; color:#c62828;">Ambulance is being dispatched (voice trigger).</p>
        </div>
    `;
    // Attempt geolocation then dispatch ambulance + notify emergency contact
    ensureLocationPermission(() => {
        dispatchAmbulance();
        if (userLocation) {
            fetch('/api/notify-ambulance', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ lat: userLocation.lat, lng: userLocation.lng, rationale: explanation })
            }).catch(err => console.warn('[Emergency Notify Voice] Error', err));
        } else {
            fetch('/api/notify-ambulance', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ rationale: explanation })
            }).catch(err => console.warn('[Emergency Notify Voice] Error (no location)', err));
        }
    });
}

// ========== EVENT LISTENERS ==========

// Form submission handler
triageForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    
    const symptoms = symptomsInput.value.trim();
    
    if (!symptoms) {
        alert('Please enter your symptoms.');
        return;
    }
    
    // Start triage process
    await performTriage(symptoms);
});

// New triage button handler
newTriageBtn.addEventListener('click', () => {
    resetTriage();
});

// ========== MAIN TRIAGE FUNCTION ==========

async function performTriage(symptoms) {
    try {
        // Show loading state
        showLoading();
        
        // Call API
        const response = await fetch('/api/triage', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ symptoms })
        });
        
        if (!response.ok) {
            throw new Error('Triage request failed');
        }
        
        const data = await response.json();
        
        // Hide loading, show results
        hideLoading();
        
        // Route to appropriate handler based on status
        switch (data.status) {
            case 'URGENT':
                handleUrgentCase(data);
                break;
            case 'APPOINTMENT':
                handleAppointmentCase(data);
                break;
            case 'SELF_CARE':
                handleSelfCareCase(data);
                break;
            default:
                throw new Error('Unknown triage status');
        }
        
        // Show results section
        showResults();
        
    } catch (error) {
        hideLoading();
        alert('An error occurred while analyzing your symptoms. Please try again or contact your GP.');
        console.error('Triage error:', error);
    }
}

// ========== CASE HANDLERS ==========

/**
 * URGENT CASE
 * Dispatch ambulance with ETA simulation
 */
function handleUrgentCase(data) {
    // Update result card with urgent styling
    resultCard.className = 'status-card urgent';

    resultCard.innerHTML = `
        <div class="status-badge">🚨 EMERGENCY</div>
        <h3>Immediate Action Required</h3>
        <p>${data.message}</p>
        ${data.explanation ? `<div class="ai-explanation"><strong>AI Analysis:</strong> ${data.explanation}</div>` : ''}
    `;

    // Inform user that an ambulance is already being dispatched
    actionArea.innerHTML = `
        <div style="margin-top: 1.5rem; padding: 1rem; background: #fff3cd; border-radius: 8px; border-left: 4px solid #ff9800;">
            <strong>⚠️ Critical:</strong> We are dispatching an ambulance to your location automatically. Stay calm and do not move if injured.
        </div>
    `;

    // Immediately dispatch ambulance (no user choice needed)
    extraInfo.innerHTML = `
        <div style="text-align: center; padding: 2rem; background: #ffebee; border-radius: 12px;">
            <div style="font-size: 3rem; margin-bottom: 1rem;">🚑</div>
            <p style="font-size: 1.1rem; color: #c62828;">
                Ambulance is being dispatched to your location now…
            </p>
        </div>
    `;
    // Try to get precise location, then start the dispatch flow
    ensureLocationPermission(() => {
        dispatchAmbulance();
        // After dispatch, notify emergency contact via backend
        if (userLocation) {
            fetch('/api/notify-ambulance', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ lat: userLocation.lat, lng: userLocation.lng, rationale: data.explanation || null })
            }).then(r => r.json()).then(res => {
                console.log('[Emergency Notify] Sent:', res);
            }).catch(err => console.warn('[Emergency Notify] Error', err));
        } else {
            // Fallback notify without precise coords
            fetch('/api/notify-ambulance', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ rationale: data.explanation || null })
            }).catch(err => console.warn('[Emergency Notify] Error (no location)', err));
        }
    });
}

/**
 * APPOINTMENT CASE
 * Automatically schedule appointment and add to calendar
 */
function handleAppointmentCase(data) {
    // Update result card with appointment styling
    resultCard.className = 'status-card appointment';
    resultCard.innerHTML = `
        <div class="status-badge">📅 APPOINTMENT</div>
        <h3>Medical Consultation Needed</h3>
        <p>${data.message}</p>
        ${data.explanation ? `<div class="ai-explanation"><strong>AI Analysis:</strong> ${data.explanation}</div>` : ''}
    `;
    
    // Show booking animation
    actionArea.innerHTML = `
        <div id="booking-status" class="text-center" style="padding: 2rem;">
            <div class="loading-spinner" style="margin: 0 auto 1rem;"></div>
            <p class="loading-text">Scheduling your appointment...</p>
        </div>
    `;
    
    // Simulate booking process
    setTimeout(() => {
        // Capture calendar URL from triage response for future use
        lastCalendarURL = data.google_calendar_url || null;

        // Show confirmation block
        actionArea.innerHTML = `
            <div style="background: #e8f5e9; padding: 1.5rem; border-radius: 12px; border-left: 4px solid #4caf50; margin-bottom: 1.5rem;">
                <h4 style="color: #2e7d32; margin-bottom: 1rem; font-size: 1.25rem;">
                    ✅ Appointment Scheduled!
                </h4>
                <div class="detail-item">
                    <span class="detail-label">Doctor:</span>
                    <span class="detail-value">${data.doctor}</span>
                </div>
                <div class="detail-item">
                    <span class="detail-label">Time:</span>
                    <span class="detail-value">${data.time}</span>
                </div>
                <div class="detail-item">
                    <span class="detail-label">Location:</span>
                    <span class="detail-value">${data.location}</span>
                </div>
            </div>
            <div class="action-buttons">
            <div id="slot-picker" style="background: #fff; padding: 1rem; border-radius: 8px; border: 2px solid #e0e0e0;">
                <h4 style="margin-bottom: 0.75rem; color:#1976d2;">Choose a time:</h4>
                <div id="slot-list" style="display:flex; gap:0.75rem; flex-wrap:wrap;"></div>
            </div>
        `;

        // Render available slots from server response
        const listEl = document.getElementById('slot-list');
        const slots = Array.isArray(data.available_slots) ? data.available_slots : [];
        if (slots.length) {
            slots.forEach((s, idx) => {
                const btn = document.createElement('button');
                btn.className = 'action-btn action-btn-appointment';
                btn.textContent = s.label;
                btn.style.flex = '1';
                btn.onclick = () => {
                    lastCalendarURL = s.google_calendar_url || null;
                    downloadCalendar();
                };
                listEl.appendChild(btn);
            });
        } else {
            // Remove the slot picker entirely if there are no slots (requested behavior)
            const picker = document.getElementById('slot-picker');
            if (picker) picker.remove();
        }

        // Build email status banner using data.email_sent directly from triage response
        const emailStatusText = data.email_sent
            ? 'Your appointment confirmation has been emailed with an attached calendar invite (ICS).'
            : 'Email sending is not configured. You can still save the event to your calendar.';

        extraInfo.innerHTML = `
            <div style="background: #e3f2fd; padding: 1.5rem; border-radius: 12px; box-shadow: 0 2px 8px rgba(0,0,0,0.1); margin-bottom: 1rem;">
                <h4 style="margin-bottom: 1rem; color: #1976d2;">📧 Email ${data.email_sent ? 'Sent' : 'Not Sent'}</h4>
                <p style="color: #666;">${emailStatusText}</p>
                <p style="color: #666; margin-top: 0.5rem;">
                    To change or cancel your appointment: reply to the email, call the clinic (1-800-MEDICAL), or update it in your calendar.
                </p>
            </div>
            <div style="background: white; padding: 1.5rem; border-radius: 12px; box-shadow: 0 2px 8px rgba(0,0,0,0.1);">
                <h4 style="margin-bottom: 1rem; color: #1976d2;">ℹ️ What to Bring:</h4>
                <ul style="line-height: 2; color: #666; padding-left: 1.5rem;">
                    <li>Your health insurance card</li>
                    <li>Valid photo ID</li>
                    <li>List of current medications</li>
                    <li>Relevant medical records</li>
                </ul>
            </div>
        `;
    }, 2500); // 2.5 second delay for booking simulation
}

/**
 * SELF-CARE CASE
 * Shows medication recommendation with two options: Delivery or Get Yourself
 */
function handleSelfCareCase(data) {
    // Cache current medication for downstream actions
    window.currentMedication = data.recommendation || null;
    // Update result card with self-care styling
    resultCard.className = 'status-card self-care';
    resultCard.innerHTML = `
        <div class="status-badge">💊 SELF-CARE</div>
        <h3>Treatable at Home</h3>
        <p>${data.message}</p>
        ${data.explanation ? `<div class="ai-explanation"><strong>AI Analysis:</strong> ${data.explanation}</div>` : ''}
    `;
    
    // Show medication recommendation
    actionArea.innerHTML = `
        <div style="background: #fff; padding: 1.5rem; border-radius: 12px; border: 2px solid #e0e0e0; margin-bottom: 1.5rem;">
            <h4 style="color: #388e3c; margin-bottom: 1rem;">💊 Recommended Medication</h4>
            <div class="detail-item">
                <span class="detail-label">Product:</span>
                <span class="detail-value">${data.recommendation}</span>
            </div>
            <div class="detail-item">
                <span class="detail-label">Dosage:</span>
                <span class="detail-value">${data.dosage}</span>
            </div>
            ${data.contraindications ? `
            <div class="detail-item">
                <span class="detail-label">⚠️ Warnings:</span>
                <span class="detail-value">${data.contraindications}</span>
            </div>
            ` : ''}
            ${data.medication_rationale ? `
            <div style="margin-top: 1rem; padding: 1rem; background: #e3f2fd; border-radius: 8px; font-size: 0.9rem;">
                <strong>Why this medication?</strong><br>
                ${data.medication_rationale}
            </div>
            ` : ''}
        </div>
        
        <div style="text-align: center; margin-bottom: 1.5rem;">
            <h4 style="color: #005eb8; margin-bottom: 1rem;">How would you like to get your medication?</h4>
            <div style="display: flex; gap: 1rem; justify-content: center; flex-wrap: wrap;">
                <button 
                    class="action-btn action-btn-selfcare" 
                    onclick="orderForDelivery('${data.recommendation}')"
                    style="flex: 1; min-width: 200px; max-width: 300px;">
                    🚴 Order for Delivery (5-15 min)
                </button>
                <button 
                    class="action-btn action-btn-secondary" 
                    onclick="showNearbyPharmacies(window.currentMedication)"
                    style="flex: 1; min-width: 200px; max-width: 300px; background: #1976d2;">
                    🏪 Get It Yourself
                </button>
            </div>
        </div>
    `;
    
    // Show AI chat interface for questions
    const chatContext = `Patient has ${data.condition || 'minor ailment'}. Prescribed: ${data.recommendation}, Dosage: ${data.dosage}`;
    extraInfo.innerHTML = `
        <div class="ai-chat-container" style="background: #f4f7f6; border-radius: 12px; padding: 1.5rem; margin-top: 1rem;">
            <h4 style="color: #388e3c; margin-bottom: 1rem;">💬 Have Questions? Ask the AI</h4>
            <p style="color: #666; font-size: 0.9rem; margin-bottom: 1rem;">
                Ask anything about your medication, dosage, side effects, or when to seek further care.
            </p>
            
            <div id="chat-messages" style="background: white; border-radius: 8px; padding: 1rem; margin-bottom: 1rem; min-height: 150px; max-height: 300px; overflow-y: auto;">
                <div style="color: #999; text-align: center; padding: 2rem;">
                    Start by asking a question below...
                </div>
            </div>
            
            <div style="display: flex; gap: 0.5rem;">
                <input 
                    type="text" 
                    id="chat-input" 
                    placeholder="e.g., How often should I take this medication?"
                    style="flex: 1; padding: 0.75rem; border: 2px solid #e0e0e0; border-radius: 8px; font-size: 1rem;"
                    onkeypress="if(event.key==='Enter') askQuestion('${chatContext.replace(/'/g, "\\'")}')">
                <button 
                    onclick="askQuestion('${chatContext.replace(/'/g, "\\'")}')" 
                    class="action-btn action-btn-selfcare"
                    style="padding: 0.75rem 1.5rem;">
                    Send
                </button>
            </div>
            
            <div style="margin-top: 0.5rem;">
                <small style="color: #999;">
                    Quick questions: 
                    <a href="#" onclick="quickAsk('How often should I take this medication?', '${chatContext.replace(/'/g, "\\'")}'); return false;" style="color: #388e3c;">Frequency</a> • 
                    <a href="#" onclick="quickAsk('What side effects should I watch for?', '${chatContext.replace(/'/g, "\\'")}'); return false;" style="color: #388e3c;">Side effects</a> • 
                    <a href="#" onclick="quickAsk('When should I seek further medical care?', '${chatContext.replace(/'/g, "\\'")}'); return false;" style="color: #388e3c;">When to call doctor</a>
                </small>
            </div>
        </div>
    `;
}

/**
 * Order medication for delivery
 */
function orderForDelivery(medication) {
    // Ensure permission & then start simulation
    ensureLocationPermission(() => {
        startDeliverySimulation(medication);
    });
}

/**
 * Show nearby pharmacies on map
 */
function showNearbyPharmacies(medication) {
    // Ensure we have current location (permission might be pending)
    ensureLocationPermission(() => {
        const location = userLocation || { lat: 52.3676, lng: 4.9041 }; // fallback
        extraInfo.innerHTML = `
            <div class="pharmacy-finder">
                <h4 style="color: #1976d2; margin-bottom: 1rem;">🏪 Nearby Pharmacies</h4>
                <div id="pharmacy-map" style="width: 100%; height: 400px; border-radius: 12px; overflow: hidden; box-shadow: 0 4px 12px rgba(0,0,0,0.1); margin-bottom: 1rem;"></div>
                <div id="pharmacy-status" style="padding: 1rem; background: #e3f2fd; border-radius: 8px; font-size: 0.9rem;">
                    <strong>🔍 Searching for nearby pharmacies & sending authorization...</strong>
                </div>
            </div>
        `;
        // Automatically send authorization email once user chooses Get It Yourself
        (async () => {
            try {
                const resp = await fetch('/api/send-authorization', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ medication: medication || (window.currentMedication || 'Medication') })
                });
                const data = await resp.json();
                const statusEl = document.getElementById('pharmacy-status');
                if (resp.ok && data.email_sent) {
                    statusEl.innerHTML = '<strong>✅ Authorization email sent.</strong> Now locating pharmacies nearby…';
                } else {
                    statusEl.innerHTML = '<strong style="color:#b71c1c;">❌ Failed to send authorization email.</strong> Still locating pharmacies…';
                }
            } catch (e) {
                console.error('Authorization auto-send error:', e);
            }
        })();
        if (!window.ol) return;
        
        const mapEl = document.getElementById('pharmacy-map');
        const base = new ol.layer.Tile({ source: new ol.source.OSM() });
        
        // User location marker
        const userFeature = new ol.Feature({ 
            geometry: new ol.geom.Point(ol.proj.fromLonLat([location.lng, location.lat])),
            name: 'Your Location'
        });
        userFeature.setStyle(new ol.style.Style({
            image: new ol.style.Circle({
                radius: 10,
                fill: new ol.style.Fill({ color: '#4caf50' }),
                stroke: new ol.style.Stroke({ color: '#ffffff', width: 2 })
            })
        }));
        
        const features = [userFeature];
        const vSource = new ol.source.Vector({ features });
        const vLayer = new ol.layer.Vector({ source: vSource });
        
        const map = new ol.Map({
            target: mapEl,
            layers: [base, vLayer],
            view: new ol.View({ 
                center: ol.proj.fromLonLat([location.lng, location.lat]), 
                zoom: 14 
            })
        });
        
        // Fetch nearby pharmacies from Overpass API (OpenStreetMap)
        const radius = 2000; // 2km
        const overpassQuery = `
            [out:json][timeout:25];
            (
              node["amenity"="pharmacy"](around:${radius},${location.lat},${location.lng});
              way["amenity"="pharmacy"](around:${radius},${location.lat},${location.lng});
            );
            out center;
        `;
        
        fetch('https://overpass-api.de/api/interpreter', {
            method: 'POST',
            body: overpassQuery
        })
        .then(res => res.json())
        .then(data => {
            const pharmacies = data.elements || [];
            if (pharmacies.length === 0) {
                document.getElementById('pharmacy-status').innerHTML = '<strong>No pharmacies found nearby.</strong> Try zooming out on the map.';
                return;
            }
            
            pharmacies.forEach((pharmacy, idx) => {
                const lat = pharmacy.lat || pharmacy.center?.lat;
                const lng = pharmacy.lon || pharmacy.center?.lon;
                if (!lat || !lng) return;
                
                const name = pharmacy.tags?.name || `Pharmacy ${idx + 1}`;
                const addr = pharmacy.tags?.['addr:street'] 
                    ? `${pharmacy.tags['addr:street']} ${pharmacy.tags['addr:housenumber'] || ''}` 
                    : 'Address not available';
                
                const pFeature = new ol.Feature({
                    geometry: new ol.geom.Point(ol.proj.fromLonLat([lng, lat])),
                    name,
                    address: addr
                });
                pFeature.setStyle(new ol.style.Style({
                    image: new ol.style.Circle({
                        radius: 7,
                        fill: new ol.style.Fill({ color: '#2196f3' }),
                        stroke: new ol.style.Stroke({ color: '#ffffff', width: 2 })
                    })
                }));
                vSource.addFeature(pFeature);
            });
            
            document.getElementById('pharmacy-status').innerHTML = `<strong>✅ Found ${pharmacies.length} pharmacy(ies) nearby.</strong> Click markers for details.`;
            
            // Add click interaction to show popup
            map.on('click', (evt) => {
                const feature = map.forEachFeatureAtPixel(evt.pixel, (f) => f);
                if (feature && feature.get('name')) {
                    const coords = feature.getGeometry().getCoordinates();
                    const lonlat = ol.proj.toLonLat(coords);
                    alert(`${feature.get('name')}\n${feature.get('address')}\n\nLat: ${lonlat[1].toFixed(5)}, Lng: ${lonlat[0].toFixed(5)}`);
                }
            });
        })
        .catch(err => {
            console.error('Overpass API error:', err);
            document.getElementById('pharmacy-status').innerHTML = '<strong style="color:#b71c1c;">❌ Failed to load pharmacies.</strong> Check your connection.';
        });

    });
}

/**
 * Ask AI a question about medication/condition
 */
async function askQuestion(context) {
    const input = document.getElementById('chat-input');
    const question = input.value.trim();
    
    if (!question) return;
    
    const messagesDiv = document.getElementById('chat-messages');
    
    // Clear placeholder if present
    if (messagesDiv.innerHTML.includes('Start by asking')) {
        messagesDiv.innerHTML = '';
    }
    
    // Add user question
    messagesDiv.innerHTML += `
        <div style="margin-bottom: 1rem; text-align: right;">
            <div style="display: inline-block; background: #e3f2fd; padding: 0.75rem 1rem; border-radius: 12px 12px 0 12px; max-width: 80%;">
                <strong>You:</strong> ${question}
            </div>
        </div>
    `;
    
    // Show typing indicator
    messagesDiv.innerHTML += `
        <div id="typing-indicator" style="margin-bottom: 1rem;">
            <div style="display: inline-block; background: #f0f0f0; padding: 0.75rem 1rem; border-radius: 12px 12px 12px 0;">
                <strong>AI:</strong> <span style="color: #999;">Typing...</span>
            </div>
        </div>
    `;
    
    // Clear input
    input.value = '';
    
    // Scroll to bottom
    messagesDiv.scrollTop = messagesDiv.scrollHeight;
    
    try {
        const response = await fetch('/api/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ question, context })
        });
        
        const data = await response.json();
        
        // Remove typing indicator
        document.getElementById('typing-indicator').remove();
        
        // Add AI response
        messagesDiv.innerHTML += `
            <div style="margin-bottom: 1rem;">
                <div style="display: inline-block; background: #e8f5e9; padding: 0.75rem 1rem; border-radius: 12px 12px 12px 0; max-width: 80%;">
                    <strong>AI:</strong> ${data.answer}
                </div>
            </div>
        `;
        
        // Scroll to bottom
        messagesDiv.scrollTop = messagesDiv.scrollHeight;
        
    } catch (error) {
        document.getElementById('typing-indicator').remove();
        messagesDiv.innerHTML += `
            <div style="margin-bottom: 1rem;">
                <div style="display: inline-block; background: #ffebee; padding: 0.75rem 1rem; border-radius: 12px 12px 12px 0; max-width: 80%;">
                    <strong>Error:</strong> Unable to get response. Please try again.
                </div>
            </div>
        `;
    }
}

/**
 * Quick ask - pre-filled question
 */
function quickAsk(question, context) {
    document.getElementById('chat-input').value = question;
    askQuestion(context);
}

// ========== HELPER FUNCTIONS ==========

/**
 * Show loading animation
 */
function showLoading() {
    loadingSection.classList.remove('hidden');
    resultsSection.classList.add('hidden');
}

/**
 * Hide loading animation
 */
function hideLoading() {
    loadingSection.classList.add('hidden');
}

/**
 * Show results section
 */
function showResults() {
    resultsSection.classList.remove('hidden');
    
    // Scroll to results smoothly
    setTimeout(() => {
        resultsSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 100);
}

/**
 * Reset triage form and results
 */
function resetTriage() {
    // Clear form
    symptomsInput.value = '';
    
    // Hide results
    resultsSection.classList.add('hidden');
    
    // Clear content
    resultCard.innerHTML = '';
    actionArea.innerHTML = '';
    extraInfo.innerHTML = '';
    
    // Scroll to top
    window.scrollTo({ top: 0, behavior: 'smooth' });
}

/**
 * Download referral letter
 */
function downloadReferral() {
    window.open('/api/download-referral', '_blank');
}

/**
 * Download calendar invite
 */
function downloadCalendar() {
    if (lastCalendarURL) {
        window.open(lastCalendarURL, '_blank');
    } else {
        // Fallback to server-generated ICS download
        window.open('/api/download-calendar', '_blank');
    }
}

/**
 * Order via Flink - Simulates delivery process
 */
function orderViaflink() {
    const orderBtn = document.getElementById('order-btn');
    const deliveryStatus = document.getElementById('delivery-status');
    
    // Disable button
    orderBtn.disabled = true;
    orderBtn.textContent = 'Placing order...';
    orderBtn.style.opacity = '0.6';
    
    // Simulate API call delay
    setTimeout(() => {
        // Show dispatch notification
        deliveryStatus.innerHTML = `
            <div class="notification" style="animation: slideIn 0.4s ease-out;">
                <p style="margin: 0; font-size: 1.125rem;">
                    ✅ <strong>Order Placed!</strong><br>
                    <span style="font-weight: 400; font-size: 1rem;">
                        Your delivery driver is on the way (10-15 minutes)
                    </span>
                </p>
            </div>
            <div style="background: white; margin-top: 1rem; padding: 1rem; border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,0.1);">
                <div style="display: flex; align-items: center; gap: 1rem; margin-bottom: 0.5rem;">
                    <div style="font-size: 2rem;">🚴‍♂️</div>
                    <div style="flex: 1;">
                        <strong style="color: #388e3c;">Driver: Michael R.</strong><br>
                        <span style="color: #666; font-size: 0.9rem;">On bicycle • 8 minutes away</span>
                    </div>
                </div>
                <div style="background: #e8f5e9; padding: 0.75rem; border-radius: 6px; margin-top: 1rem;">
                    <p style="margin: 0; color: #2e7d32; font-size: 0.9rem;">
                        📦 <strong>Order #EX${Math.floor(Math.random() * 10000)}</strong><br>
                        1x Acetaminophen 500mg • $12.99
                    </p>
                </div>
            </div>
        `;
        
        // Update button
        orderBtn.textContent = '✓ Ordered - Driver En Route';
        orderBtn.style.background = '#2e7d32';
    }, 1500); // 1.5 second delay
}

/**
 * Dispatch ambulance for emergency cases
 */
function dispatchAmbulance() {
    getUserLocation().then(location => {
        // Generate ambulance starting position (5km away - closer than delivery)
        const ambulanceStart = generateDriverStart(location.lat, location.lng);
        const totalDistance = calculateDistance(
            ambulanceStart.lat, ambulanceStart.lng,
            location.lat, location.lng
        );
        
        // Ambulance ETA (faster: ~3-8 minutes)
        const estimatedMinutes = Math.round(3 + (totalDistance * 1.5));
        const etaTime = new Date(Date.now() + estimatedMinutes * 60000);
        
        // Initialize ambulance tracking
        deliverySimulation = {
            driverPosition: { ...ambulanceStart },
            destination: location,
            startPosition: { ...ambulanceStart },
            eta: etaTime,
            progress: 0,
            interval: null,
            map: null,
            driverMarker: null,
            destinationMarker: null,
            isAmbulance: true
        };
        
        // Show ambulance tracking UI
        extraInfo.innerHTML = `
            <div class="ambulance-tracking">
                <h4 style="color: #d32f2f; margin-bottom: 1rem;">🚑 Ambulance Dispatched</h4>
                
                <div style="background: #ffebee; padding: 1rem; border-radius: 8px; margin-bottom: 1rem; border: 2px solid #d32f2f;">
                    <div style="display: flex; justify-content: space-between; margin-bottom: 0.5rem;">
                        <span><strong>Status:</strong> En Route</span>
                        <span><strong>ETA:</strong> <span id="delivery-eta">${estimatedMinutes} min</span></span>
                    </div>
                    <div style="background: #fff; height: 10px; border-radius: 5px; overflow: hidden;">
                        <div id="delivery-progress-bar" style="height: 100%; background: #d32f2f; width: 0%; transition: width 0.3s;"></div>
                    </div>
                </div>
                
                <div id="delivery-map" style="width: 100%; height: 400px; border-radius: 12px; overflow: hidden; box-shadow: 0 4px 12px rgba(0,0,0,0.1); margin-bottom: 1rem;"></div>
                
                <div style="padding: 1rem; background: #fff3cd; border-radius: 8px; font-size: 0.9rem;">
                    <strong>⚠️ Important Instructions:</strong><br>
                    • Stay calm and remain in a safe location<br>
                    • Do not move if you have a suspected injury<br>
                    • Keep your phone accessible<br>
                    • Paramedics will call when nearby
                </div>
            </div>
        `;
        
        // Initialize map with ambulance
        initAmbulanceMap();
        
        // Start position updates every 2 seconds (faster than delivery)
        deliverySimulation.interval = setInterval(updateDriverPosition, 2000);
    });
}

/**
 * Initialize ambulance map (red marker)
 */
function initAmbulanceMap() {
    if (!deliverySimulation || !window.ol) return;
    const sim = deliverySimulation;
    const mapElement = document.getElementById('delivery-map');

    const centerLat = (sim.driverPosition.lat + sim.destination.lat) / 2;
    const centerLng = (sim.driverPosition.lng + sim.destination.lng) / 2;

    const baseLayer = new ol.layer.Tile({ source: new ol.source.OSM() });

    sim.driverFeature = new ol.Feature({
        geometry: new ol.geom.Point(ol.proj.fromLonLat([sim.driverPosition.lng, sim.driverPosition.lat]))
    });
    sim.destinationFeature = new ol.Feature({
        geometry: new ol.geom.Point(ol.proj.fromLonLat([sim.destination.lng, sim.destination.lat]))
    });
    sim.driverFeature.setStyle(new ol.style.Style({
        image: new ol.style.Circle({
            radius: 10,
            fill: new ol.style.Fill({ color: '#d32f2f' }),
            stroke: new ol.style.Stroke({ color: '#ffffff', width: 3 })
        })
    }));
    sim.destinationFeature.setStyle(new ol.style.Style({
        image: new ol.style.Circle({
            radius: 12,
            fill: new ol.style.Fill({ color: '#ff9800' }),
            stroke: new ol.style.Stroke({ color: '#ffffff', width: 3 })
        })
    }));
    const route = new ol.Feature({
        geometry: new ol.geom.LineString([
            ol.proj.fromLonLat([sim.driverPosition.lng, sim.driverPosition.lat]),
            ol.proj.fromLonLat([sim.destination.lng, sim.destination.lat])
        ])
    });
    route.setStyle(new ol.style.Style({ stroke: new ol.style.Stroke({ color: '#d32f2f', width: 4 }) }));
    const vSource = new ol.source.Vector({ features: [sim.driverFeature, sim.destinationFeature, route] });
    const vLayer = new ol.layer.Vector({ source: vSource });
    sim.map = new ol.Map({
        target: mapElement,
        layers: [baseLayer, vLayer],
        view: new ol.View({ center: ol.proj.fromLonLat([centerLng, centerLat]), zoom: 13 })
    });
}

// ========== LOCATION DETECTION ==========

/**
 * Get user's location using browser Geolocation API
 */
function getUserLocation() {
    return new Promise((resolve, reject) => {
        if (!navigator.geolocation) {
            console.warn('Geolocation not supported');
            // Fallback to default location (Amsterdam, NL)
            resolve({ lat: 52.3676, lng: 4.9041 });
            return;
        }
        
        navigator.geolocation.getCurrentPosition(
            (position) => {
                const location = {
                    lat: position.coords.latitude,
                    lng: position.coords.longitude
                };
                console.log('User location detected:', location);
                resolve(location);
            },
            (error) => {
                console.warn('Geolocation denied or failed:', error);
                // Fallback to default location (Amsterdam, NL)
                resolve({ lat: 52.3676, lng: 4.9041 });
            }
        );
    });
}

// ========== DELIVERY SIMULATION ==========

/**
 * Generate random driver starting position within 3km radius
 */
function generateDriverStart(userLat, userLng) {
    const radiusKm = 3;
    const radiusDegrees = radiusKm / 111; // ~111km per degree
    
    // Random angle
    const angle = Math.random() * 2 * Math.PI;
    const distance = Math.random() * radiusDegrees;
    
    return {
        lat: userLat + (distance * Math.cos(angle)),
        lng: userLng + (distance * Math.sin(angle))
    };
}

/**
 * Calculate distance between two lat/lng points (in km)
 */
function calculateDistance(lat1, lng1, lat2, lng2) {
    const R = 6371; // Earth's radius in km
    const dLat = (lat2 - lat1) * Math.PI / 180;
    const dLng = (lng2 - lng1) * Math.PI / 180;
    const a = Math.sin(dLat/2) * Math.sin(dLat/2) +
              Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) *
              Math.sin(dLng/2) * Math.sin(dLng/2);
    const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1-a));
    return R * c;
}

/**
 * Start delivery simulation with real-time tracking
 */
function startDeliverySimulation(medication) {
    // Use previously resolved userLocation (from explicit permission) or fallback
    const locPromise = userLocation ? Promise.resolve(userLocation) : getUserLocation();
    locPromise.then(destination => {
        userLocation = destination;
        
        // Generate random driver start position (3km away)
        const driverStart = generateDriverStart(destination.lat, destination.lng);
        const totalDistance = calculateDistance(
            driverStart.lat, driverStart.lng,
            destination.lat, destination.lng
        );
        
        // Random ETA (5-15 minutes based on distance)
        const estimatedMinutes = Math.round(5 + (totalDistance * 2)); // ~2 min per km
        const etaTime = new Date(Date.now() + estimatedMinutes * 60000);
        
        // Initialize delivery state
        deliverySimulation = {
            driverPosition: { ...driverStart },
            destination: destination,
            startPosition: { ...driverStart },
            eta: etaTime,
            progress: 0,
            interval: null,
            map: null,
            driverMarker: null,
            destinationMarker: null
        };
        
    // Show delivery tracking UI with total distance
    showDeliveryTracking(medication, estimatedMinutes, totalDistance);
        
        // Start position updates every 3 seconds
        deliverySimulation.interval = setInterval(updateDriverPosition, 3000);
    });
}

/**
 * Update driver position towards destination
 */
function updateDriverPosition() {
    if (!deliverySimulation) return;
    
    const sim = deliverySimulation;
    sim.progress += 0.05; // Move 5% closer each update
    
    if (sim.progress >= 1) {
        // Delivery complete
        sim.progress = 1;
        clearInterval(sim.interval);
        showDeliveryComplete();
        return;
    }
    
    // Interpolate position
    sim.driverPosition.lat = sim.startPosition.lat + 
        (sim.destination.lat - sim.startPosition.lat) * sim.progress;
    sim.driverPosition.lng = sim.startPosition.lng + 
        (sim.destination.lng - sim.startPosition.lng) * sim.progress;
    
    // Update OpenLayers feature position (driver)
    if (sim.driverFeature && window.ol) {
        sim.driverFeature.getGeometry().setCoordinates(ol.proj.fromLonLat([sim.driverPosition.lng, sim.driverPosition.lat]));
    }
    
    // Update progress & distance display
    const remainingTime = Math.round((1 - sim.progress) * (sim.eta - Date.now()) / 60000);
    document.getElementById('delivery-eta').textContent = 
        `${Math.max(1, remainingTime)} min`;
    document.getElementById('delivery-progress-bar').style.width = 
        `${sim.progress * 100}%`;
    const remainingDistance = calculateDistance(
        sim.driverPosition.lat, sim.driverPosition.lng,
        sim.destination.lat, sim.destination.lng
    );
    const remEl = document.getElementById('delivery-remaining-distance');
    if (remEl) remEl.textContent = `${remainingDistance.toFixed(2)} km`;
}

/**
 * Show delivery tracking UI with Google Maps
 */
function showDeliveryTracking(medication, eta, totalDistanceKm) {
    extraInfo.innerHTML = `
        <div class="delivery-tracking">
            <h4 style="color: #388e3c; margin-bottom: 1rem;">🚴 Delivery In Progress</h4>
            
            <div style="background: #e8f5e9; padding: 1rem; border-radius: 8px; margin-bottom: 1rem;">
                <div style="display: flex; justify-content: space-between; margin-bottom: 0.5rem;">
                    <span><strong>Medication:</strong> ${medication}</span>
                    <span><strong>ETA:</strong> <span id="delivery-eta">${eta} min</span></span>
                </div>
                <div style="background: #fff; height: 8px; border-radius: 4px; overflow: hidden;">
                    <div id="delivery-progress-bar" style="height: 100%; background: #4caf50; width: 0%; transition: width 0.3s;"></div>
                </div>
                <div style="margin-top:0.5rem; font-size:0.85rem; color:#555; display:flex; justify-content:space-between;">
                    <span>Total distance: <strong id="delivery-total-distance">${totalDistanceKm.toFixed(2)} km</strong></span>
                    <span>Remaining: <strong id="delivery-remaining-distance">${totalDistanceKm.toFixed(2)} km</strong></span>
                </div>
            </div>
            
            <div id="delivery-map" style="width: 100%; height: 400px; border-radius: 12px; overflow: hidden; box-shadow: 0 4px 12px rgba(0,0,0,0.1);"></div>
            
            <div style="margin-top: 1rem; padding: 1rem; background: #fff3cd; border-radius: 8px; font-size: 0.9rem;">
                <strong>📱 Driver will call you</strong> when nearby. Please keep your phone accessible.
            </div>
        </div>
    `;
    
    // Initialize OpenLayers map immediately if library loaded
    if (window.ol) {
        initDeliveryMap();
    } else {
        const mapEl = document.getElementById('delivery-map');
        if (mapEl) mapEl.innerHTML = '<div style="display:flex;align-items:center;justify-content:center;height:100%;color:#666;">Loading map…</div>';
        // Retry after short delay (in case script loads late)
        setTimeout(() => { if (window.ol) initDeliveryMap(); }, 1500);
    }
}

/**
 * Initialize Google Maps with driver and destination markers
 */
function initDeliveryMap() {
    if (!deliverySimulation || !window.ol) {
        console.warn('[Maps] OpenLayers not ready or simulation missing.');
        return;
    }
    const sim = deliverySimulation;
    const mapElement = document.getElementById('delivery-map');
    const centerLat = (sim.driverPosition.lat + sim.destination.lat) / 2;
    const centerLng = (sim.driverPosition.lng + sim.destination.lng) / 2;

    const baseLayer = new ol.layer.Tile({ source: new ol.source.OSM() });

    // Features
    sim.driverFeature = new ol.Feature({
        geometry: new ol.geom.Point(ol.proj.fromLonLat([sim.driverPosition.lng, sim.driverPosition.lat]))
    });
    sim.destinationFeature = new ol.Feature({
        geometry: new ol.geom.Point(ol.proj.fromLonLat([sim.destination.lng, sim.destination.lat]))
    });
    sim.driverFeature.setStyle(new ol.style.Style({
        image: new ol.style.Circle({
            radius: 8,
            fill: new ol.style.Fill({ color: '#2196f3' }),
            stroke: new ol.style.Stroke({ color: '#ffffff', width: 2 })
        })
    }));
    sim.destinationFeature.setStyle(new ol.style.Style({
        image: new ol.style.Circle({
            radius: 10,
            fill: new ol.style.Fill({ color: '#4caf50' }),
            stroke: new ol.style.Stroke({ color: '#ffffff', width: 2 })
        })
    }));
    const route = new ol.Feature({
        geometry: new ol.geom.LineString([
            ol.proj.fromLonLat([sim.driverPosition.lng, sim.driverPosition.lat]),
            ol.proj.fromLonLat([sim.destination.lng, sim.destination.lat])
        ])
    });
    route.setStyle(new ol.style.Style({ stroke: new ol.style.Stroke({ color: '#2196f3', width: 3 }) }));

    const vectorSource = new ol.source.Vector({ features: [sim.driverFeature, sim.destinationFeature, route] });
    const vectorLayer = new ol.layer.Vector({ source: vectorSource });

    sim.map = new ol.Map({
        target: mapElement,
        layers: [baseLayer, vectorLayer],
        view: new ol.View({ center: ol.proj.fromLonLat([centerLng, centerLat]), zoom: 14 })
    });
}

/**
 * Show delivery complete message
 */
function showDeliveryComplete() {
    const isAmbulance = deliverySimulation && deliverySimulation.isAmbulance;
    
    if (isAmbulance) {
        // Ambulance arrived
        extraInfo.innerHTML = `
            <div style="background: #ffebee; padding: 2rem; border-radius: 12px; text-align: center; border: 3px solid #d32f2f;">
                <div style="font-size: 4rem; margin-bottom: 1rem;">🚑</div>
                <h3 style="color: #c62828; margin-bottom: 1rem;">Ambulance Arrived!</h3>
                <p style="color: #666; font-size: 1.1rem;">
                    Paramedics are at your location.<br>
                    Please follow their instructions carefully.
                </p>
                <div style="margin-top: 1.5rem; padding: 1rem; background: white; border-radius: 8px;">
                    <strong>🏥 Next Steps:</strong><br>
                    You will be transported to the nearest hospital for immediate medical care.
                </div>
            </div>
        `;
    } else {
        // Regular delivery
        extraInfo.innerHTML = `
            <div style="background: #e8f5e9; padding: 2rem; border-radius: 12px; text-align: center; border: 3px solid #4caf50;">
                <div style="font-size: 4rem; margin-bottom: 1rem;">✅</div>
                <h3 style="color: #2e7d32; margin-bottom: 1rem;">Delivery Complete!</h3>
                <p style="color: #666; font-size: 1.1rem;">
                    Your medication has been delivered.<br>
                    Please check your door or mailbox.
                </p>
                <div style="margin-top: 1.5rem; padding: 1rem; background: white; border-radius: 8px;">
                    <strong>📋 Instructions:</strong><br>
                    Follow the dosage instructions provided. If symptoms worsen, contact your GP.
                </div>
            </div>
        `;
    }
    
    deliverySimulation = null;
}

// ========== INITIALIZATION ==========

console.log('🏥 GP Direct Triage System - Initialized');
console.log('Ready to assist with medical triage.');

// Request location permission on load
getUserLocation().then(loc => {
    userLocation = loc;
    console.log('Location ready for delivery tracking');
});
