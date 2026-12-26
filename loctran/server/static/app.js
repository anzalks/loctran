/* Loctran Instrument UI — Strict CSP ('self'), Zero-XSS & macOS Appearance Controller */
'use strict';

(function () {
    const SVG_NS = 'http://www.w3.org/2000/svg';

    // --- Safe DOM & Vector SVG Icon Builders (DOM element APIs only, zero emojis) ---
    function clearChildren(el) {
        if (!el) return;
        while (el.firstChild) {
            el.removeChild(el.firstChild);
        }
    }

    function createSvgIcon(kind) {
        const svg = document.createElementNS(SVG_NS, 'svg');
        svg.setAttribute('width', '14');
        svg.setAttribute('height', '14');
        svg.setAttribute('viewBox', '0 0 16 16');
        svg.setAttribute('fill', 'none');
        svg.setAttribute('stroke', 'currentColor');
        svg.setAttribute('stroke-width', '1.6');
        svg.setAttribute('stroke-linecap', 'round');
        svg.setAttribute('stroke-linejoin', 'round');
        svg.setAttribute('aria-hidden', 'true');

        if (kind === 'check') {
            const circle = document.createElementNS(SVG_NS, 'circle');
            circle.setAttribute('cx', '8');
            circle.setAttribute('cy', '8');
            circle.setAttribute('r', '6');
            const path = document.createElementNS(SVG_NS, 'path');
            path.setAttribute('d', 'm5.3 8.2 1.8 1.8 3.6-3.8');
            svg.appendChild(circle);
            svg.appendChild(path);
        } else if (kind === 'cross') {
            const circle = document.createElementNS(SVG_NS, 'circle');
            circle.setAttribute('cx', '8');
            circle.setAttribute('cy', '8');
            circle.setAttribute('r', '6');
            const path = document.createElementNS(SVG_NS, 'path');
            path.setAttribute('d', 'M5.8 5.8l4.4 4.4M10.2 5.8l-4.4 4.4');
            svg.appendChild(circle);
            svg.appendChild(path);
        } else if (kind === 'alert') {
            const path = document.createElementNS(SVG_NS, 'path');
            path.setAttribute('d', 'M8 2.2 14.2 13H1.8L8 2.2Z');
            const line = document.createElementNS(SVG_NS, 'path');
            line.setAttribute('d', 'M8 6.4v3.1M8 11.4h.01');
            svg.appendChild(path);
            svg.appendChild(line);
        } else if (kind === 'chevron-up' || kind === 'chevron-down' || kind === 'remove') {
            const path = document.createElementNS(SVG_NS, 'path');
            const shapes = {
                'chevron-up': 'M4.5 10 8 6.5l3.5 3.5',
                'chevron-down': 'M4.5 6.5 8 10l3.5-3.5',
                remove: 'M5 5l6 6M11 5l-6 6',
            };
            path.setAttribute('d', shapes[kind]);
            svg.appendChild(path);
        } else {
            const circle = document.createElementNS(SVG_NS, 'circle');
            circle.setAttribute('cx', '8');
            circle.setAttribute('cy', '8');
            circle.setAttribute('r', '5.5');
            svg.appendChild(circle);
        }
        return svg;
    }

    // --- Standard 3-Way macOS Appearance Segmented Control (Light | Dark | System) ---
    const THEME_STORAGE_KEY = 'loctran-theme';
    const THEME_OPTIONS = ['light', 'dark', 'system'];
    const appearanceControl = document.getElementById('appearance-control');
    const appearanceRadios = appearanceControl
        ? Array.from(appearanceControl.querySelectorAll('[role="radio"][data-theme-opt]'))
        : [];
    const metaThemeColor = document.getElementById('meta-theme-color');
    const darkMediaQuery = window.matchMedia
        ? window.matchMedia('(prefers-color-scheme: dark)')
        : null;

    let currentThemePref = 'system';

    function resolveAppearance(pref) {
        if (pref === 'light' || pref === 'dark') return pref;
        return darkMediaQuery && darkMediaQuery.matches ? 'dark' : 'light';
    }

    function applyAppearance(pref, persist = false) {
        const validPref = THEME_OPTIONS.includes(pref) ? pref : 'system';
        currentThemePref = validPref;
        const resolved = resolveAppearance(validPref);

        document.documentElement.dataset.theme = resolved;
        document.documentElement.dataset.themePref = validPref;

        if (persist) {
            try {
                localStorage.setItem(THEME_STORAGE_KEY, validPref);
            } catch (_err) {
                // Ignore storage failures in restricted contexts
            }
        }

        if (metaThemeColor) {
            metaThemeColor.setAttribute('content', resolved === 'dark' ? '#18151E' : '#F5F3F7');
        }

        const segIndex = THEME_OPTIONS.indexOf(validPref);
        if (appearanceControl && segIndex >= 0) {
            appearanceControl.style.setProperty('--seg-index', String(segIndex));
        }

        for (const radio of appearanceRadios) {
            const opt = radio.getAttribute('data-theme-opt');
            const isSelected = opt === validPref;
            radio.setAttribute('aria-checked', isSelected ? 'true' : 'false');
            radio.setAttribute('tabindex', isSelected ? '0' : '-1');
        }
    }

    function initAppearance() {
        let saved = 'system';
        try {
            const raw = localStorage.getItem(THEME_STORAGE_KEY);
            if (raw && THEME_OPTIONS.includes(raw)) {
                saved = raw;
            }
        } catch (_err) {
            saved = 'system';
        }
        applyAppearance(saved, false);
    }

    initAppearance();

    for (const radio of appearanceRadios) {
        radio.addEventListener('click', () => {
            const opt = radio.getAttribute('data-theme-opt') || 'system';
            applyAppearance(opt, true);
        });

        radio.addEventListener('keydown', (e) => {
            const curIdx = THEME_OPTIONS.indexOf(currentThemePref);
            let nextIdx = -1;
            if (e.key === 'ArrowRight' || e.key === 'ArrowDown') {
                nextIdx = (curIdx + 1) % THEME_OPTIONS.length;
            } else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
                nextIdx = (curIdx - 1 + THEME_OPTIONS.length) % THEME_OPTIONS.length;
            } else if (e.key === 'Home') {
                nextIdx = 0;
            } else if (e.key === 'End') {
                nextIdx = THEME_OPTIONS.length - 1;
            }
            if (nextIdx >= 0) {
                e.preventDefault();
                const nextPref = THEME_OPTIONS[nextIdx];
                applyAppearance(nextPref, true);
                const targetBtn = appearanceRadios.find(
                    (btn) => btn.getAttribute('data-theme-opt') === nextPref
                );
                if (targetBtn) targetBtn.focus();
            }
        });
    }

    if (darkMediaQuery && typeof darkMediaQuery.addEventListener === 'function') {
        darkMediaQuery.addEventListener('change', () => {
            if (currentThemePref === 'system') {
                applyAppearance('system', false);
            }
        });
    }

    // --- Resilient WebSocket Heartbeat with Gentle Backoff ---
    let heartbeatWs = null;
    let heartbeatInterval = null;
    let heartbeatReconnectTimer = null;
    let heartbeatBackoffMs = 1500;
    let isPageUnloading = false;
    const HEARTBEAT_MAX_BACKOFF_MS = 15000;

    window.addEventListener('pagehide', () => {
        isPageUnloading = true;
        if (heartbeatReconnectTimer) {
            clearTimeout(heartbeatReconnectTimer);
            heartbeatReconnectTimer = null;
        }
    });

    window.addEventListener('beforeunload', () => {
        isPageUnloading = true;
        if (heartbeatReconnectTimer) {
            clearTimeout(heartbeatReconnectTimer);
            heartbeatReconnectTimer = null;
        }
    });

    function scheduleHeartbeatReconnect() {
        if (isPageUnloading || heartbeatReconnectTimer) return;
        const delay = heartbeatBackoffMs;
        heartbeatBackoffMs = Math.min(Math.round(heartbeatBackoffMs * 1.8), HEARTBEAT_MAX_BACKOFF_MS);
        heartbeatReconnectTimer = setTimeout(() => {
            heartbeatReconnectTimer = null;
            setupWebSocket();
        }, delay);
    }

    function setupWebSocket() {
        if (isPageUnloading) return;
        const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
        try {
            heartbeatWs = new WebSocket(`${proto}://${window.location.host}/ws_heartbeat`);
        } catch (err) {
            console.warn('[heartbeat] WebSocket init failed:', err);
            scheduleHeartbeatReconnect();
            return;
        }

        heartbeatWs.addEventListener('open', () => {
            wsConnected = true;
            heartbeatBackoffMs = 1500;
            if (engineHealthy) {
                setEngineLed(activeInterval ? 'busy' : 'ready');
            }
            if (heartbeatInterval) clearInterval(heartbeatInterval);
            heartbeatInterval = setInterval(() => {
                if (heartbeatWs && heartbeatWs.readyState === WebSocket.OPEN) {
                    heartbeatWs.send('ping');
                }
            }, 30000);
        });

        heartbeatWs.addEventListener('close', () => {
            wsConnected = false;
            setEngineLed('idle');
            if (heartbeatInterval) {
                clearInterval(heartbeatInterval);
                heartbeatInterval = null;
            }
            scheduleHeartbeatReconnect();
        });

        heartbeatWs.addEventListener('error', (err) => {
            console.warn('[heartbeat] WebSocket error:', err);
        });
    }

    setupWebSocket();

    // --- Select & Formatting Helpers ---
    function setSelectPlaceholder(selectEl, label) {
        if (!selectEl) return;
        clearChildren(selectEl);
        const opt = document.createElement('option');
        opt.value = '';
        opt.textContent = label;
        selectEl.appendChild(opt);
    }

    function populateModelSelect(selectEl, models, emptyLabel) {
        if (!selectEl) return;
        clearChildren(selectEl);
        const names = [];
        for (const item of models) {
            const name = typeof item === 'string' ? item : (item && item.name ? String(item.name) : '');
            if (name) names.push(name);
        }
        if (!names.length) {
            const emptyOpt = document.createElement('option');
            emptyOpt.value = '';
            emptyOpt.textContent = emptyLabel;
            selectEl.appendChild(emptyOpt);
            return;
        }
        for (const name of names) {
            const opt = document.createElement('option');
            opt.value = name;
            opt.textContent = name;
            selectEl.appendChild(opt);
        }
    }

    function formatFileSize(bytes) {
        if (!Number.isFinite(bytes) || bytes < 0) return '';
        if (bytes < 1024) return `${bytes} B`;
        if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
        return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
    }

    // --- Core DOM References ---
    const engineLed = document.getElementById('engine-led');
    const toolbarHomeBtn = document.getElementById('toolbar-home-btn');
    const toolbarNav = document.getElementById('toolbar-nav');
    const modeSwitcher = document.getElementById('mode-switcher');
    const modeSegmentedThumb = document.getElementById('mode-segmented-thumb');

    const landingPage = document.getElementById('landing-page');
    const featureHeader = document.getElementById('feature-header');
    const featureTitle = document.getElementById('feature-title');
    const featureSubtitle = document.getElementById('feature-subtitle');
    const backBtn = document.getElementById('back-btn');
    const uploadSection = document.getElementById('upload-section');
    const dropZone = document.getElementById('drop-zone');
    const dropZonePrompt = document.getElementById('drop-zone-prompt');
    const fileSummary = document.getElementById('file-summary');
    const fileExtBadge = document.getElementById('file-ext-badge');
    const fileSizeEl = document.getElementById('file-size');
    const clearFileBtn = document.getElementById('clear-file-btn');
    const fileInput = document.getElementById('file-input');
    const fileNameDisplay = document.getElementById('file-name');
    const startBtn = document.getElementById('start-btn');
    const uploadSubtext = document.getElementById('upload-subtext');
    const addMoreFilesBtn = document.getElementById('add-more-files-btn');
    const fileQueue = document.getElementById('file-queue');
    const fileQueueCount = document.getElementById('file-queue-count');
    const fileQueueList = document.getElementById('file-queue-list');
    const queueAddBtn = document.getElementById('queue-add-btn');
    const queueClearBtn = document.getElementById('queue-clear-btn');
    const mergeRow = document.getElementById('merge-files-row');
    const mergeCheckbox = document.getElementById('merge-files-checkbox');
    const mergeTitle = document.getElementById('merge-files-title');
    const mergeSubtitle = document.getElementById('merge-files-subtitle');
    const outputNameRow = document.getElementById('output-name-row');
    const outputNameInput = document.getElementById('output-name-input');
    const outputNameExt = document.getElementById('output-name-ext');

    const errorPanel = document.getElementById('error-panel');
    const errorMessage = document.getElementById('error-message');
    const errorRetryBtn = document.getElementById('error-retry-btn');
    const errorDefaultBtn = document.getElementById('error-default-btn');
    const errorDismissBtn = document.getElementById('error-dismiss-btn');

    const translatorControls = document.getElementById('translator-controls');
    const converterControls = document.getElementById('converter-controls');
    const ollamaStatusEl = document.getElementById('ollama-status');
    const startupWarningBanner = document.getElementById('startup-warning-banner');
    const dismissStartupWarningBtn = document.getElementById('dismiss-startup-warning');
    const translateModelSel = document.getElementById('translate-model');
    const sourceLangSel = document.getElementById('source-lang-select');
    const targetLangSel = document.getElementById('lang-select');
    const aiOcrCheckbox = document.getElementById('ai-ocr-checkbox');
    const visionRow = document.getElementById('vision-row');
    const visionModelSel = document.getElementById('vision-model');

    const sizeInput = document.getElementById('size-input');
    const sizeUnitSel = document.getElementById('size-unit');
    const formatSel = document.getElementById('format-select');

    const progressSection = document.getElementById('progress-section');
    const pipelineStagesEl = document.getElementById('pipeline-stages');
    const progressTrack = document.getElementById('progress-track');
    const progressFill = document.getElementById('progress-fill');
    const progressPercent = document.getElementById('progress-percent');
    const statusText = document.getElementById('status-text');
    const ocrFallbackNotice = document.getElementById('ocr-fallback-notice');
    const cancelBtn = document.getElementById('cancel-btn');

    const resultSection = document.getElementById('result-section');
    const resultDesc = document.getElementById('result-desc');
    const resultLink = document.getElementById('result-link');
    const finderBtn = document.getElementById('finder-btn');
    const startOverBtn = document.getElementById('start-over-btn');

    // --- Application State ---
    const startupInfoPromise = fetch('/api/startup-info')
        .then(async (res) => {
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            return res.json();
        })
        .catch((err) => {
            console.warn('[startup-info] failed:', err);
            return null;
        });

    let selectedFile = null;
    let selectedFiles = [];
    let lastRun = { count: 1, merged: false };
    let uploadAbortController = null;
    let mergeSavedFormat = null;
    let jobId = null;
    let currentMode = null;
    let startupWarningDismissed = false;
    let activeInterval = null;
    let ollamaStatusInterval = null;
    let _pendingFolderResolve = null;
    let engineHealthy = false;
    let wsConnected = false;

    function setEngineLed(state) {
        if (engineLed) {
            engineLed.setAttribute('data-led', state);
        }
    }

    // --- Glass-Box 4-Stage Pipeline Telemetry Strip ---
    const TRANSLATOR_STAGES = [
        { label: '1. PDF / Raster', min: 0, max: 19 },
        { label: '2. OCR', min: 20, max: 49 },
        { label: '3. Ollama LLM', min: 50, max: 89 },
        { label: '4. Layout HTML', min: 90, max: 100 },
    ];

    const CONVERTER_STAGES = [
        { label: '1. Inspect', min: 0, max: 24 },
        { label: '2. Optimize', min: 25, max: 84 },
        { label: '3. Package', min: 85, max: 100 },
    ];

    function renderPipelineStages(pct) {
        if (!pipelineStagesEl) return;
        clearChildren(pipelineStagesEl);
        const stages = currentMode === 'converter' ? CONVERTER_STAGES : TRANSLATOR_STAGES;
        const clamped = Math.max(0, Math.min(100, Math.round(Number(pct) || 0)));

        stages.forEach((stage, idx) => {
            if (idx > 0) {
                const sep = document.createElement('li');
                sep.className = 'pipeline-sep';
                sep.setAttribute('aria-hidden', 'true');
                sep.textContent = '->';
                pipelineStagesEl.appendChild(sep);
            }
            const li = document.createElement('li');
            li.className = 'pipeline-step';
            let state = 'pending';
            if (clamped >= 100 || clamped > stage.max) {
                state = 'done';
            } else if (clamped >= stage.min && clamped <= stage.max) {
                state = 'active';
            }
            li.setAttribute('data-step-state', state);
            li.textContent = stage.label;
            pipelineStagesEl.appendChild(li);
        });
    }

    // --- Section Visibility Helpers ---
    function showProgressSection() {
        setEngineLed('busy');
        progressSection.classList.add('active');
        progressSection.style.display = 'block';
    }

    function hideProgressSection() {
        progressSection.classList.remove('active');
        progressSection.style.display = 'none';
    }

    function showResultSection() {
        setEngineLed('ready');
        resultSection.classList.add('active');
        resultSection.style.display = 'block';
    }

    function hideResultSection() {
        resultSection.classList.remove('active');
        resultSection.style.display = 'none';
    }

    function setProgressValue(pct) {
        const clamped = Math.max(0, Math.min(100, Math.round(Number(pct) || 0)));
        progressFill.style.width = `${clamped}%`;
        if (progressPercent) progressPercent.textContent = `${clamped}%`;
        if (progressTrack) progressTrack.setAttribute('aria-valuenow', String(clamped));
        renderPipelineStages(clamped);
    }

    // --- Error Panel & Unfreeze Recovery ---
    function showError(msg, showRetry = false, showDefault = false) {
        errorMessage.textContent = msg;
        errorRetryBtn.style.display = showRetry ? 'inline-block' : 'none';
        errorDefaultBtn.style.display = showDefault ? 'inline-block' : 'none';
        errorPanel.style.display = 'block';
    }

    function hideError() {
        errorPanel.style.display = 'none';
    }

    function recoverToUpload(errorMsg, showRetry = false) {
        if (activeInterval) {
            clearInterval(activeInterval);
            activeInterval = null;
        }
        hideProgressSection();
        hideResultSection();
        setEngineLed('ready');
        uploadSection.style.display = 'block';
        startBtn.textContent = getBtnLabel();
        startBtn.disabled = false;
        updateStartBtn();
        if (errorMsg) {
            showError(errorMsg, showRetry, false);
        }
    }

    errorRetryBtn.addEventListener('click', () => {
        hideError();
        startBtn.textContent = getBtnLabel();
        startBtn.disabled = false;
        updateStartBtn();
    });

    errorDismissBtn.addEventListener('click', () => {
        hideError();
        if (_pendingFolderResolve) {
            const resolve = _pendingFolderResolve;
            _pendingFolderResolve = null;
            resolve('__CANCELLED__');
        }
    });

    errorDefaultBtn.addEventListener('click', () => {
        hideError();
        if (_pendingFolderResolve) {
            const resolve = _pendingFolderResolve;
            _pendingFolderResolve = null;
            resolve(null);
        }
    });

    dismissStartupWarningBtn.addEventListener('click', () => {
        startupWarningDismissed = true;
        startupWarningBanner.style.display = 'none';
    });

    startupInfoPromise.then((si) => {
        if (si && si.large_model_warning && !startupWarningDismissed) {
            startupWarningBanner.style.display = 'flex';
        }
    });

    // --- Button Labels & Validation ---
    function isMergeActive() {
        return selectedFiles.length >= 2 && Boolean(mergeCheckbox && mergeCheckbox.checked);
    }

    function getBtnLabel() {
        const count = selectedFiles.length;
        const merge = isMergeActive();
        if (currentMode === 'translator') {
            if (count < 2) return 'Start Translation';
            return merge ? `Merge & Translate ${count} Files` : `Translate ${count} Files Separately`;
        }
        if (currentMode === 'converter') {
            if (count < 2) return 'Start Conversion';
            return merge ? 'Merge & Compress to PDF' : `Convert ${count} Files Separately`;
        }
        return 'Start';
    }

    function updateStartBtn() {
        if (!selectedFiles.length) {
            startBtn.disabled = true;
            startBtn.title = '';
            return;
        }
        if (currentMode !== 'translator') {
            startBtn.disabled = false;
            startBtn.title = '';
            return;
        }
        const translateVal = translateModelSel ? translateModelSel.value.trim() : '';
        if (!translateVal) {
            startBtn.disabled = true;
            startBtn.title = 'No translation model available';
            return;
        }
        if (aiOcrCheckbox && aiOcrCheckbox.checked) {
            const visionVal = visionModelSel ? visionModelSel.value.trim() : '';
            if (!visionVal) {
                startBtn.disabled = true;
                startBtn.title = 'No OCR vision model available';
                return;
            }
        }
        startBtn.disabled = false;
        startBtn.title = '';
    }

    function toggleVisionRow() {
        visionRow.style.display = aiOcrCheckbox.checked ? 'flex' : 'none';
    }

    translateModelSel.addEventListener('change', updateStartBtn);
    visionModelSel.addEventListener('change', updateStartBtn);
    aiOcrCheckbox.addEventListener('change', () => {
        toggleVisionRow();
        updateStartBtn();
    });

    // --- File State & Navigation ---
    function clearSelectedFile() {
        selectedFiles = [];
        fileInput.value = '';
        if (mergeCheckbox) mergeCheckbox.checked = false;
        if (outputNameInput) outputNameInput.value = '';
        renderFileState();
    }

    function resetFileState() {
        if (activeInterval) {
            clearInterval(activeInterval);
            activeInterval = null;
        }
        clearSelectedFile();
        hideError();
        if (ollamaStatusInterval) {
            clearInterval(ollamaStatusInterval);
            ollamaStatusInterval = null;
        }
        if (ollamaStatusEl) {
            ollamaStatusEl.style.display = 'none';
        }
    }

    function unmountModeSwitcher() {
        if (!modeSwitcher) return;
        modeSwitcher.querySelectorAll('.segmented-btn[data-nav-mode]').forEach((btn) => {
            btn.remove();
        });
    }

    function syncModeSwitcher(mode) {
        if (!modeSwitcher) return;
        let buttons = Array.from(modeSwitcher.querySelectorAll('.segmented-btn[data-nav-mode]'));
        if (!buttons.length) {
            if (modeSegmentedThumb && !modeSwitcher.contains(modeSegmentedThumb)) {
                modeSwitcher.appendChild(modeSegmentedThumb);
            }
            const defs = [
                { id: 'translator', label: 'Translator' },
                { id: 'converter', label: 'Converter' },
            ];
            buttons = defs.map((def) => {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'segmented-btn';
                btn.setAttribute('data-nav-mode', def.id);
                btn.textContent = def.label;
                btn.addEventListener('click', () => {
                    if (def.id !== currentMode) {
                        navigateTo(def.id);
                    }
                });
                modeSwitcher.appendChild(btn);
                return btn;
            });
        }
        const idx = mode === 'converter' ? 1 : 0;
        modeSwitcher.style.setProperty('--seg-index', String(idx));
        for (const btn of buttons) {
            const active = btn.getAttribute('data-nav-mode') === mode;
            btn.setAttribute('aria-pressed', active ? 'true' : 'false');
        }
    }

    function navigateTo(mode) {
        hideResultSection();
        hideProgressSection();
        resetFileState();

        if (mode === 'landing') {
            unmountModeSwitcher();
            landingPage.style.display = 'block';
            featureHeader.style.display = 'none';
            if (toolbarNav) toolbarNav.style.display = 'none';
            uploadSection.style.display = 'none';
            currentMode = null;
            setEngineLed(engineHealthy ? 'ready' : 'idle');
            return;
        }

        landingPage.style.display = 'none';
        featureHeader.style.display = 'block';
        if (toolbarNav) toolbarNav.style.display = 'flex';
        uploadSection.style.display = 'block';
        currentMode = mode;
        syncModeSwitcher(mode);
        syncUploadForMode();

        if (mode === 'translator') {
            featureTitle.textContent = 'PDF Translator';
            if (featureSubtitle) {
                featureSubtitle.textContent = 'On-device OCR extraction and local LLM layout translation';
            }
            translatorControls.style.display = 'grid';
            converterControls.style.display = 'none';
            loadModels();
            pollOllamaStatus();
        } else {
            featureTitle.textContent = 'PDF Converter';
            if (featureSubtitle) {
                featureSubtitle.textContent = 'Deterministic byte-budget PDF compression and raster export';
            }
            translatorControls.style.display = 'none';
            converterControls.style.display = 'grid';
            setEngineLed('ready');
        }
        startBtn.textContent = getBtnLabel();
        updateStartBtn();
    }

    // Bind Landing Feature Cards & Toolbar Switcher
    document.querySelectorAll('.feature-card[data-mode]').forEach((card) => {
        const mode = card.getAttribute('data-mode');
        card.addEventListener('click', () => navigateTo(mode));
        card.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                navigateTo(mode);
            }
        });
    });

    if (backBtn) {
        backBtn.addEventListener('click', () => navigateTo('landing'));
    }

    if (toolbarHomeBtn) {
        toolbarHomeBtn.addEventListener('click', () => navigateTo('landing'));
    }

    if (startOverBtn) {
        startOverBtn.addEventListener('click', () => {
            navigateTo(currentMode || 'landing');
        });
    }

    // --- Ollama Status Banner (Vector SVGs & DOM APIs only) ---
    function createPulsingDot() {
        const dot = document.createElement('span');
        dot.className = 'status-dot pulsing';
        return dot;
    }

    function updateStatusBanner(state, detail, extra) {
        if (!ollamaStatusEl) return;
        ollamaStatusEl.style.display = 'flex';
        ollamaStatusEl.className = 'ollama-status-banner';

        const iconContainer = ollamaStatusEl.querySelector('.status-icon');
        const textContainer = ollamaStatusEl.querySelector('.status-text');
        clearChildren(iconContainer);
        clearChildren(textContainer);

        switch (state) {
            case 'checking':
            case 'ensuring_model': {
                setEngineLed('idle');
                ollamaStatusEl.classList.add('checking');
                iconContainer.appendChild(createPulsingDot());
                const fallback = state === 'checking' ? 'Connecting to Ollama...' : 'Checking models...';
                textContainer.textContent = detail || fallback;
                break;
            }
            case 'ollama_missing': {
                engineHealthy = false;
                setEngineLed('idle');
                ollamaStatusEl.classList.add('error');
                iconContainer.appendChild(createSvgIcon('cross'));
                textContainer.appendChild(document.createTextNode('Ollama is not running. '));
                const link = document.createElement('a');
                link.href = 'https://ollama.com/download';
                link.target = '_blank';
                link.rel = 'noopener noreferrer';
                link.className = 'status-link';
                link.textContent = 'Install Ollama';
                textContainer.appendChild(link);
                textContainer.appendChild(document.createTextNode(' and start it, then reload.'));
                updateStartBtn();
                break;
            }
            case 'models_missing': {
                engineHealthy = false;
                setEngineLed('idle');
                ollamaStatusEl.classList.add('warning');
                iconContainer.appendChild(createSvgIcon('alert'));
                const rawMissing = String(extra || detail || '').replace(/^Missing:\s*/i, '');
                const models = rawMissing
                    .split(',')
                    .map((m) => m.trim())
                    .filter(Boolean);

                textContainer.appendChild(document.createTextNode('Models not found: '));
                const strong = document.createElement('strong');
                strong.textContent = models.join(', ') || rawMissing || 'required model';
                textContainer.appendChild(strong);

                for (const modelName of models) {
                    const btn = document.createElement('button');
                    btn.type = 'button';
                    btn.className = 'pull-btn';
                    btn.textContent = `Pull ${modelName}`;
                    btn.addEventListener('click', () => pullModel(modelName, btn));
                    textContainer.appendChild(btn);
                }
                updateStartBtn();
                break;
            }
            case 'warning': {
                engineHealthy = false;
                setEngineLed('idle');
                ollamaStatusEl.classList.add('warning');
                iconContainer.appendChild(createSvgIcon('alert'));
                textContainer.textContent = detail || 'Model warning';
                updateStartBtn();
                break;
            }
            case 'ready': {
                engineHealthy = true;
                setEngineLed('ready');
                ollamaStatusEl.classList.add('ready');
                iconContainer.appendChild(createSvgIcon('check'));
                textContainer.textContent = 'All models ready';
                updateStartBtn();
                setTimeout(() => {
                    if (ollamaStatusEl.classList.contains('ready')) {
                        ollamaStatusEl.style.display = 'none';
                    }
                }, 3000);
                break;
            }
            default: {
                setEngineLed('idle');
                ollamaStatusEl.classList.add('checking');
                iconContainer.appendChild(createPulsingDot());
                textContainer.textContent = detail || 'Initializing...';
                break;
            }
        }
    }

    async function checkOllamaStatusOnce() {
        try {
            const res = await fetch('/api/ollama-status');
            const data = await res.json();
            updateStatusBanner(data.status, data.detail, data.missing);
            if (data.status === 'ready' || data.status === 'ollama_missing') {
                if (ollamaStatusInterval) {
                    clearInterval(ollamaStatusInterval);
                    ollamaStatusInterval = null;
                }
                return true;
            }
        } catch (err) {
            console.warn('[ollama-status] poll failed:', err);
        }
        return false;
    }

    function pollOllamaStatus() {
        if (ollamaStatusInterval) return;
        updateStatusBanner('checking', 'Connecting to Ollama...');
        checkOllamaStatusOnce().then((settled) => {
            if (!settled && !ollamaStatusInterval && currentMode === 'translator') {
                ollamaStatusInterval = setInterval(checkOllamaStatusOnce, 1500);
            }
        });
    }

    async function pullModel(modelName, btn) {
        if (btn) {
            btn.disabled = true;
            btn.textContent = 'Pulling...';
        }
        try {
            const startRes = await fetch('/api/pull-model', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ model: modelName }),
            });
            if (!startRes.ok) {
                throw new Error(`HTTP ${startRes.status}`);
            }
            const pullInterval = setInterval(async () => {
                try {
                    const res = await fetch(`/api/pull-status/${encodeURIComponent(modelName)}`);
                    const data = await res.json();
                    if (data.status === 'done') {
                        clearInterval(pullInterval);
                        if (btn) btn.textContent = 'Done';
                        await loadModels();
                        const sr = await fetch('/api/ollama-status');
                        const sd = await sr.json();
                        updateStatusBanner(sd.status, sd.detail, sd.missing);
                    } else if (data.status === 'failed') {
                        clearInterval(pullInterval);
                        if (btn) {
                            btn.disabled = false;
                            btn.textContent = `Retry ${modelName}`;
                        }
                        updateStatusBanner('warning', data.detail || `Failed to pull ${modelName}`);
                    }
                } catch (err) {
                    console.warn('[pull-status] poll error:', err);
                }
            }, 2000);
        } catch (err) {
            console.error('[pullModel] failed:', err);
            if (btn) {
                btn.disabled = false;
                btn.textContent = `Retry ${modelName}`;
            }
        }
    }

    // --- Role-Filtered Model Loading ---
    async function loadModels() {
        setSelectPlaceholder(translateModelSel, 'Loading models…');
        setSelectPlaceholder(visionModelSel, 'Loading models…');
        updateStartBtn();

        try {
            const [transRes, visionRes] = await Promise.all([
                fetch('/api/models?role=translation'),
                fetch('/api/models?role=vision'),
            ]);
            const transData = await transRes.json();
            const visionData = await visionRes.json();
            const transModels = Array.isArray(transData.models) ? transData.models : [];
            const visionModels = Array.isArray(visionData.models) ? visionData.models : [];

            populateModelSelect(translateModelSel, transModels, 'No translation models');
            populateModelSelect(visionModelSel, visionModels, 'No vision models');

            const si = await startupInfoPromise;
            const rec = (si && si.recommended_model) ? String(si.recommended_model) : '';
            if (rec && transModels.some((m) => m && m.name === rec)) {
                translateModelSel.value = rec;
            }

            const vDef = visionModels.find(
                (m) => m && m.name && String(m.name).toLowerCase().includes('glm-ocr')
            );
            if (vDef) {
                visionModelSel.value = vDef.name;
            }

            if (si && si.large_model_warning && !startupWarningDismissed) {
                startupWarningBanner.style.display = 'flex';
            }

            updateStartBtn();
        } catch (err) {
            console.error('[loadModels] failed:', err);
            setSelectPlaceholder(translateModelSel, 'Error loading models');
            setSelectPlaceholder(visionModelSel, 'Error loading models');
            updateStartBtn();
        }
    }

    // --- Multi-File Queue, Upload & Drag-and-Drop (1 to 50 files) ---
    const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;
    const MAX_QUEUE_FILES = 50;
    const ALLOWED_EXTS = ['pdf', 'jpg', 'jpeg', 'png', 'txt'];
    const CONVERTER_EXTS = ['pdf', 'jpg', 'jpeg', 'png'];

    function allowedExtsForMode() {
        return currentMode === 'converter' ? CONVERTER_EXTS : ALLOWED_EXTS;
    }

    function fileExt(file) {
        const parts = String(file.name || '').split('.');
        return parts.length > 1 ? parts.pop().toLowerCase() : '';
    }

    function fileKey(file) {
        return `${file.name}|${file.size}|${file.lastModified}`;
    }

    function listNames(names) {
        const shown = names.slice(0, 3).join(', ');
        return names.length > 3 ? `${shown} and ${names.length - 3} more` : shown;
    }

    function syncUploadForMode() {
        const isConverter = currentMode === 'converter';
        fileInput.setAttribute('accept', isConverter ? '.pdf,.jpg,.jpeg,.png' : '.pdf,.jpg,.jpeg,.png,.txt');
        if (uploadSubtext) {
            uploadSubtext.textContent = isConverter
                ? 'PDF, JPG, PNG \u00b7 Up to 50 files \u00b7 50 MB each'
                : 'PDF, JPG, PNG, TXT \u00b7 Up to 50 files \u00b7 50 MB each';
        }
        dropZone.setAttribute(
            'aria-label',
            isConverter ? 'Upload PDF, JPG, or PNG files' : 'Upload PDF, JPG, PNG, or TXT files'
        );
        if (isConverter) {
            const txtNames = selectedFiles.filter((f) => fileExt(f) === 'txt').map((f) => f.name);
            if (txtNames.length) {
                selectedFiles = selectedFiles.filter((f) => fileExt(f) !== 'txt');
                showError(`Text (.txt) files cannot be converted and were removed: ${listNames(txtNames)}.`);
                renderFileState();
            }
        }
    }

    function addFiles(fileList) {
        const incoming = Array.from(fileList || []);
        if (!incoming.length) return;
        const allowed = allowedExtsForMode();
        const existing = new Set(selectedFiles.map(fileKey));
        const skippedTxt = [];
        const skippedType = [];
        const skippedSize = [];
        let skippedLimit = 0;

        for (const file of incoming) {
            const ext = fileExt(file);
            if (!allowed.includes(ext)) {
                if (ext === 'txt' && currentMode === 'converter') {
                    skippedTxt.push(file.name);
                } else {
                    skippedType.push(file.name);
                }
                continue;
            }
            if (file.size > MAX_UPLOAD_BYTES) {
                skippedSize.push(file.name);
                continue;
            }
            const key = fileKey(file);
            if (existing.has(key)) continue;
            if (selectedFiles.length >= MAX_QUEUE_FILES) {
                skippedLimit += 1;
                continue;
            }
            existing.add(key);
            selectedFiles.push(file);
        }

        const messages = [];
        if (skippedTxt.length) {
            messages.push(`Text (.txt) files cannot be converted: ${listNames(skippedTxt)}.`);
        }
        if (skippedType.length) {
            const kinds = currentMode === 'converter' ? 'PDF, JPG, or PNG' : 'PDF, JPG, PNG, or TXT';
            messages.push(`Unsupported format (use ${kinds}): ${listNames(skippedType)}.`);
        }
        if (skippedSize.length) {
            messages.push(`Over the 50 MB limit: ${listNames(skippedSize)}.`);
        }
        if (skippedLimit) {
            messages.push(`The queue holds up to ${MAX_QUEUE_FILES} files. ${skippedLimit} not added.`);
        }
        if (messages.length) {
            showError(messages.join(' '));
        } else {
            hideError();
        }
        renderFileState();
    }

    function applyMergeFormatLock() {
        if (!formatSel) return;
        const lock = currentMode === 'converter' && isMergeActive();
        const options = Array.from(formatSel.options);
        if (lock) {
            if (mergeSavedFormat === null) mergeSavedFormat = formatSel.value;
            formatSel.value = 'pdf';
            options.forEach((opt) => {
                opt.disabled = opt.value !== 'pdf';
            });
        } else {
            options.forEach((opt) => {
                opt.disabled = false;
            });
            if (mergeSavedFormat !== null) {
                formatSel.value = mergeSavedFormat;
                mergeSavedFormat = null;
            }
        }
    }

    // --- Output Name: smart default stem (mirrors backend suggest_output_stem) ---
    const SERIES_STEM_RE = /^(.{3,}?)[._\- ]+\d+$/;

    function sanitizeStem(stem) {
        return String(stem || '')
            .replace(/[^A-Za-z0-9._-]/g, '_')
            .replace(/^[._]+|[._]+$/g, '') || 'document';
    }

    function rawStem(file) {
        const name = String((file && file.name) || '');
        const dot = name.lastIndexOf('.');
        return dot > 0 ? name.slice(0, dot) : name;
    }

    function sharedSeriesBase(files) {
        let base = null;
        for (const file of files) {
            const match = SERIES_STEM_RE.exec(rawStem(file));
            if (!match) return null;
            const candidate = sanitizeStem(match[1]);
            if (base === null) {
                base = candidate;
            } else if (candidate.toLowerCase() !== base.toLowerCase()) {
                return null;
            }
        }
        return base;
    }

    function suggestDefaultStem() {
        const count = selectedFiles.length;
        if (!count) return { stem: 'document', ext: '' };
        const isConverter = currentMode === 'converter';
        const formatExt = formatSel && formatSel.value ? `.${formatSel.value}` : '.pdf';
        if (count === 1) {
            const stem = sanitizeStem(rawStem(selectedFiles[0]));
            return isConverter
                ? { stem: `${stem}_compressed`, ext: formatExt }
                : { stem, ext: '.html' };
        }
        const base = sharedSeriesBase(selectedFiles) || sanitizeStem(rawStem(selectedFiles[0]));
        const merge = isMergeActive();
        if (isConverter) {
            return merge
                ? { stem: `${base}_merged`, ext: '.pdf' }
                : { stem: `${base}_converted_batch`, ext: '.zip' };
        }
        return merge
            ? { stem: `${base}_merged`, ext: '.html' }
            : { stem: `${base}_batch`, ext: '/index.html' };
    }

    function syncOutputNameRow() {
        if (!outputNameRow) return;
        const show = selectedFiles.length >= 1;
        outputNameRow.style.display = show ? 'block' : 'none';
        if (!show) return;
        const suggestion = suggestDefaultStem();
        if (outputNameInput) outputNameInput.placeholder = suggestion.stem;
        if (outputNameExt) outputNameExt.textContent = suggestion.ext;
    }

    function getCustomOutputName() {
        if (!outputNameInput) return '';
        return outputNameInput.value
            .trim()
            .replace(/\/index\.html$/i, '')
            .replace(/\.(pdf|zip|jpe?g|png|html)$/i, '')
            .trim();
    }

    function syncMergeRow() {
        if (!mergeRow) return;
        mergeRow.style.display = selectedFiles.length >= 2 ? 'block' : 'none';
        if (currentMode === 'converter') {
            if (mergeTitle) mergeTitle.textContent = 'Merge files into one PDF';
            if (mergeSubtitle) {
                mergeSubtitle.textContent =
                    'Off: convert each file separately (.zip) \u00b7 On: merge in order within target size';
            }
        } else {
            if (mergeTitle) mergeTitle.textContent = 'Merge files into one document';
            if (mergeSubtitle) {
                mergeSubtitle.textContent =
                    'Off: translate each file separately \u00b7 On: combine in order into one continuous report';
            }
        }
    }

    function makeQueueButton(kind, label, disabled, onClick, extraClass) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = extraClass ? `queue-icon-btn ${extraClass}` : 'queue-icon-btn';
        btn.setAttribute('aria-label', label);
        btn.title = label;
        btn.disabled = Boolean(disabled);
        btn.setAttribute('data-queue-action', kind);
        btn.appendChild(createSvgIcon(kind));
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            onClick();
        });
        return btn;
    }

    function focusQueueControl(index, kind) {
        if (!fileQueueList) return;
        const item = fileQueueList.children[index];
        if (!item) return;
        let target = item.querySelector(`[data-queue-action="${kind}"]`);
        if (!target || target.disabled) {
            target = item.querySelector('.queue-icon-btn:not(:disabled)');
        }
        if (target) target.focus();
    }

    function moveFile(index, delta) {
        const next = index + delta;
        if (next < 0 || next >= selectedFiles.length) return;
        const moved = selectedFiles[index];
        selectedFiles[index] = selectedFiles[next];
        selectedFiles[next] = moved;
        renderFileState();
        focusQueueControl(next, delta < 0 ? 'chevron-up' : 'chevron-down');
    }

    function removeFile(index) {
        selectedFiles.splice(index, 1);
        renderFileState();
        if (selectedFiles.length >= 2) {
            focusQueueControl(Math.min(index, selectedFiles.length - 1), 'remove');
        }
    }

    function renderQueueList() {
        if (!fileQueueList) return;
        clearChildren(fileQueueList);
        const count = selectedFiles.length;
        selectedFiles.forEach((file, idx) => {
            const li = document.createElement('li');
            li.className = 'file-queue-item';

            const num = document.createElement('span');
            num.className = 'queue-index';
            num.textContent = String(idx + 1);

            const badge = document.createElement('span');
            badge.className = 'file-badge queue-badge';
            badge.textContent = (fileExt(file) || 'doc').toUpperCase();

            const name = document.createElement('span');
            name.className = 'queue-name';
            name.textContent = file.name;
            name.title = file.name;

            const size = document.createElement('span');
            size.className = 'queue-size';
            size.textContent = formatFileSize(file.size);

            const actions = document.createElement('div');
            actions.className = 'queue-item-actions';
            actions.appendChild(
                makeQueueButton('chevron-up', `Move ${file.name} up`, idx === 0, () => moveFile(idx, -1))
            );
            actions.appendChild(
                makeQueueButton('chevron-down', `Move ${file.name} down`, idx === count - 1, () => moveFile(idx, 1))
            );
            actions.appendChild(
                makeQueueButton('remove', `Remove ${file.name}`, false, () => removeFile(idx), 'queue-remove-btn')
            );

            li.appendChild(num);
            li.appendChild(badge);
            li.appendChild(name);
            li.appendChild(size);
            li.appendChild(actions);
            fileQueueList.appendChild(li);
        });
    }

    function renderFileState() {
        selectedFile = selectedFiles[0] || null;
        const count = selectedFiles.length;
        if (count < 2 && mergeCheckbox && mergeCheckbox.checked) {
            mergeCheckbox.checked = false;
        }
        applyMergeFormatLock();

        if (count === 0) {
            fileNameDisplay.textContent = '';
            fileNameDisplay.style.display = 'none';
            if (fileSizeEl) fileSizeEl.textContent = '';
            if (fileSummary) fileSummary.style.display = 'none';
            if (fileQueue) fileQueue.style.display = 'none';
            if (fileQueueList) clearChildren(fileQueueList);
            if (dropZonePrompt) dropZonePrompt.style.display = 'flex';
            dropZone.classList.remove('has-file', 'has-queue');
        } else if (count === 1) {
            const file = selectedFiles[0];
            if (fileExtBadge) fileExtBadge.textContent = (fileExt(file) || 'doc').toUpperCase();
            fileNameDisplay.textContent = file.name;
            fileNameDisplay.style.display = 'block';
            if (fileSizeEl) fileSizeEl.textContent = formatFileSize(file.size);
            if (dropZonePrompt) dropZonePrompt.style.display = 'none';
            if (fileQueue) fileQueue.style.display = 'none';
            if (fileQueueList) clearChildren(fileQueueList);
            if (fileSummary) fileSummary.style.display = 'flex';
            dropZone.classList.add('has-file');
            dropZone.classList.remove('has-queue');
        } else {
            const totalBytes = selectedFiles.reduce((sum, f) => sum + (Number(f.size) || 0), 0);
            fileNameDisplay.textContent = `${count} files`;
            if (fileQueueCount) {
                fileQueueCount.textContent = `${count} files \u00b7 ${formatFileSize(totalBytes)}`;
            }
            if (dropZonePrompt) dropZonePrompt.style.display = 'none';
            if (fileSummary) fileSummary.style.display = 'none';
            if (fileQueue) fileQueue.style.display = 'block';
            dropZone.classList.add('has-file', 'has-queue');
            renderQueueList();
        }

        syncMergeRow();
        syncOutputNameRow();
        startBtn.textContent = getBtnLabel();
        updateStartBtn();
    }

    function openFilePicker(e) {
        if (e) e.stopPropagation();
        fileInput.click();
    }

    dropZone.addEventListener('click', (e) => {
        const target = e.target;
        if (target && target.closest && (target.closest('button') || target.closest('#file-queue'))) {
            return;
        }
        fileInput.click();
    });

    dropZone.addEventListener('keydown', (e) => {
        if (e.target !== dropZone) return;
        if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            fileInput.click();
        }
    });

    dropZone.addEventListener('dragover', (e) => {
        e.preventDefault();
        dropZone.classList.add('dragover');
    });

    dropZone.addEventListener('dragleave', () => {
        dropZone.classList.remove('dragover');
    });

    dropZone.addEventListener('drop', (e) => {
        e.preventDefault();
        dropZone.classList.remove('dragover');
        if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
            addFiles(e.dataTransfer.files);
        }
    });

    fileInput.addEventListener('change', () => {
        if (fileInput.files && fileInput.files.length) {
            addFiles(fileInput.files);
        }
        fileInput.value = '';
    });

    if (addMoreFilesBtn) addMoreFilesBtn.addEventListener('click', openFilePicker);
    if (queueAddBtn) queueAddBtn.addEventListener('click', openFilePicker);

    [clearFileBtn, queueClearBtn].forEach((btn) => {
        if (!btn) return;
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            clearSelectedFile();
            hideError();
        });
    });

    if (mergeCheckbox) {
        mergeCheckbox.addEventListener('change', () => {
            applyMergeFormatLock();
            syncOutputNameRow();
            startBtn.textContent = getBtnLabel();
            updateStartBtn();
        });
    }

    if (formatSel) {
        formatSel.addEventListener('change', syncOutputNameRow);
    }

    // --- Folder Picker with Default Output Fallback ---
    async function chooseFolder() {
        try {
            const res = await fetch('/choose_folder');
            const data = await res.json();
            if (!res.ok || data.error || data.detail) {
                const msg = data.error || data.detail || 'Folder selection failed';
                if (msg === 'Selection cancelled') {
                    return await offerDefaultFolder('Folder selection was cancelled.');
                }
                return await offerDefaultFolder(`Folder picker error: ${msg}`);
            }
            return data.path;
        } catch (_err) {
            return await offerDefaultFolder('Folder picker unavailable.');
        }
    }

    function offerDefaultFolder(reason) {
        return new Promise((resolve) => {
            _pendingFolderResolve = resolve;
            showError(
                `${reason} Use the default output folder, or dismiss to cancel.`,
                false,
                true
            );
        });
    }

    // --- Cancel Job (also aborts in-flight multi-file uploads) ---
    cancelBtn.addEventListener('click', async () => {
        if (!jobId) {
            if (uploadAbortController) {
                uploadAbortController.abort();
                uploadAbortController = null;
                recoverToUpload('Upload cancelled.');
            }
            return;
        }
        try {
            await fetch(`/cancel/${jobId}`, { method: 'POST' });
        } catch (err) {
            console.error('[cancel] request failed:', err);
        }
        recoverToUpload('Job cancelled.');
    });

    // --- Open Output Folder ---
    finderBtn.addEventListener('click', () => {
        if (jobId) {
            fetch(`/open_output_folder/${jobId}`, { method: 'POST' }).catch((err) => {
                console.warn('[finder] failed:', err);
            });
        }
    });

    // --- Multi-File Batch Job (sequential uploads -> /process/batch or /convert/batch) ---
    function formatApiError(data, fallback) {
        if (!data) return fallback;
        if (typeof data.detail === 'string' && data.detail) return data.detail;
        if (Array.isArray(data.detail) && data.detail.length) {
            return data.detail
                .map((d) => (d && d.msg ? String(d.msg) : String(d)))
                .join('; ');
        }
        if (typeof data.message === 'string' && data.message) return data.message;
        return fallback;
    }

    async function startBatchJob() {
        const files = selectedFiles.slice();
        const total = files.length;
        const merge = isMergeActive() || Boolean(mergeCheckbox && mergeCheckbox.checked);
        const customName = getCustomOutputName();

        hideError();
        jobId = null;
        lastRun = { count: total, merged: merge };
        startBtn.disabled = true;
        ocrFallbackNotice.style.display = 'none';

        startBtn.textContent = 'Choose save location...';
        const outputPath = await chooseFolder();
        if (outputPath === '__CANCELLED__') {
            startBtn.textContent = getBtnLabel();
            startBtn.disabled = false;
            updateStartBtn();
            return;
        }

        const controller = new AbortController();
        uploadAbortController = controller;
        const { signal } = controller;

        setProgressValue(0);
        statusText.textContent = `Uploading file 1 of ${total}...`;
        uploadSection.style.display = 'none';
        showProgressSection();

        try {
            const uploaded = [];
            for (let i = 0; i < total; i += 1) {
                const file = files[i];
                statusText.textContent = `Uploading file ${i + 1} of ${total}...`;
                const formData = new FormData();
                formData.append('file', file);
                const uploadRes = await fetch('/upload', { method: 'POST', body: formData, signal });
                const uploadData = await uploadRes.json();
                if (!uploadRes.ok) {
                    throw new Error(`${file.name}: ${formatApiError(uploadData, 'Upload failed')}`);
                }
                uploaded.push({
                    filename: uploadData.filename || file.name,
                    saved_path: uploadData.saved_path,
                });
                setProgressValue(Math.round(((i + 1) / total) * 8));
            }
            if (signal.aborted) return;

            statusText.textContent = merge ? `Merging ${total} files...` : `Queuing ${total} files...`;

            let url;
            let body;
            if (currentMode === 'translator') {
                const useAiOcr = aiOcrCheckbox.checked;
                body = {
                    files: uploaded,
                    lang: targetLangSel.value,
                    model: translateModelSel.value.trim(),
                    output_path: outputPath || null,
                    use_ai_ocr: useAiOcr,
                    vision_model: useAiOcr ? visionModelSel.value.trim() : 'glm-ocr:latest',
                    source_lang: sourceLangSel.value,
                    merge,
                    output_name: customName || null,
                };
                url = '/process/batch';
            } else {
                body = {
                    files: uploaded,
                    target_size: `${sizeInput.value}${sizeUnitSel.value}`,
                    output_format: merge ? 'pdf' : formatSel.value,
                    output_path: outputPath || null,
                    merge,
                    output_name: customName || null,
                };
                url = '/convert/batch';
            }

            const batchRes = await fetch(url, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
                signal,
            });
            const batchData = await batchRes.json();
            if (signal.aborted) return;
            if (!batchRes.ok) {
                recoverToUpload(formatApiError(batchData, 'An error occurred.'), true);
                return;
            }

            uploadAbortController = null;
            jobId = batchData.job_id;
            statusText.textContent = 'Initializing...';
            pollStatus();
        } catch (err) {
            if (signal.aborted || (err && err.name === 'AbortError')) return;
            console.error('[batch] failed:', err);
            const message = err && err.message ? err.message : String(err);
            recoverToUpload(`Error starting batch: ${message}`, true);
        } finally {
            if (uploadAbortController === controller) {
                uploadAbortController = null;
            }
        }
    }

    // --- Start Job Execution ---
    startBtn.addEventListener('click', async () => {
        if (!selectedFiles.length) return;
        updateStartBtn();
        if (startBtn.disabled) return;

        if (selectedFiles.length >= 2 || (mergeCheckbox && mergeCheckbox.checked)) {
            await startBatchJob();
            return;
        }

        const singleFile = selectedFiles[0];
        const customName = getCustomOutputName();
        jobId = null;
        lastRun = { count: 1, merged: false };
        hideError();
        startBtn.disabled = true;
        startBtn.textContent = 'Uploading...';
        ocrFallbackNotice.style.display = 'none';

        try {
            // Step 1: Upload
            const formData = new FormData();
            formData.append('file', singleFile);
            const uploadRes = await fetch('/upload', { method: 'POST', body: formData });
            const uploadData = await uploadRes.json();
            if (!uploadRes.ok) {
                throw new Error(uploadData.detail || 'Upload failed');
            }

            // Step 2: Output folder selection
            startBtn.textContent = 'Choose save location...';
            const outputPath = await chooseFolder();
            if (outputPath === '__CANCELLED__') {
                startBtn.textContent = getBtnLabel();
                startBtn.disabled = false;
                updateStartBtn();
                return;
            }

            startBtn.textContent = 'Starting...';

            // Step 3: Start job
            let url;
            let params;
            if (currentMode === 'translator') {
                const useAiOcr = aiOcrCheckbox.checked;
                const visionModel = useAiOcr
                    ? visionModelSel.value.trim()
                    : 'glm-ocr:latest';
                const translateModel = translateModelSel.value.trim();
                const lang = targetLangSel.value;
                const sourceLang = sourceLangSel.value;
                params = new URLSearchParams({
                    filename: uploadData.filename,
                    saved_path: uploadData.saved_path,
                    lang,
                    model: translateModel,
                    vision_model: visionModel,
                    use_ai_ocr: String(useAiOcr),
                    source_lang: sourceLang,
                });
                if (outputPath) params.append('output_path', outputPath);
                if (customName) params.append('output_name', customName);
                url = `/process?${params}`;
            } else {
                const size = `${sizeInput.value}${sizeUnitSel.value}`;
                const format = formatSel.value;
                params = new URLSearchParams({
                    filename: uploadData.filename,
                    saved_path: uploadData.saved_path,
                    target_size: size,
                    output_format: format,
                });
                if (outputPath) params.append('output_path', outputPath);
                if (customName) params.append('output_name', customName);
                url = `/convert?${params}`;
            }

            const processRes = await fetch(url, { method: 'POST' });
            const processData = await processRes.json();
            if (!processRes.ok) {
                showError(processData.detail || processData.message || 'An error occurred.', true);
                startBtn.textContent = getBtnLabel();
                startBtn.disabled = false;
                updateStartBtn();
                return;
            }

            jobId = processData.job_id;
            setProgressValue(0);
            statusText.textContent = 'Initializing...';
            uploadSection.style.display = 'none';
            showProgressSection();
            pollStatus();
        } catch (err) {
            console.error('[start] failed:', err);
            const message = err && err.message ? err.message : String(err);
            showError(`Error starting process: ${message}`, true);
            startBtn.textContent = getBtnLabel();
            startBtn.disabled = false;
            updateStartBtn();
        }
    });

    // --- Poll Job Status (Unfreezes cleanly on failed / cancelled / 404 / connection loss) ---
    function pollStatus() {
        if (!jobId) return;
        if (activeInterval) {
            clearInterval(activeInterval);
            activeInterval = null;
        }
        let failureCount = 0;
        const MAX_FAILURES = 5;

        activeInterval = setInterval(async () => {
            try {
                const res = await fetch(`/status/${jobId}`);
                if (res.status === 404) {
                    recoverToUpload('Job lost — server may have restarted.', true);
                    return;
                }
                if (!res.ok) {
                    if (++failureCount >= MAX_FAILURES) {
                        recoverToUpload('Lost connection to server. Please retry.', true);
                    }
                    return;
                }

                failureCount = 0;
                const data = await res.json();

                setProgressValue(data.progress ?? 0);
                statusText.textContent = data.message || '';

                if (data.ocr_fallback_count && data.ocr_fallback_count > 0) {
                    ocrFallbackNotice.textContent = `${data.ocr_fallback_count} segment(s) used Tesseract fallback — AI OCR model may be unavailable`;
                    ocrFallbackNotice.style.display = 'block';
                }

                if (data.status === 'completed') {
                    clearInterval(activeInterval);
                    activeInterval = null;
                    showResult(data);
                } else if (data.status === 'failed') {
                    recoverToUpload(
                        `Processing failed: ${data.message || 'Unknown error'}`,
                        true
                    );
                } else if (data.status === 'cancelled') {
                    recoverToUpload('Job was cancelled.');
                }
            } catch (_err) {
                if (++failureCount >= MAX_FAILURES) {
                    recoverToUpload('Lost connection to server. Please retry.', true);
                }
            }
        }, 1000);
    }

    function showResult(data) {
        hideProgressSection();
        showResultSection();

        const stats = (data && data.stats) || {};
        const count = Number(stats.file_count) || lastRun.count || 1;
        const merged = typeof stats.merged === 'boolean' ? stats.merged : Boolean(lastRun.merged);
        const savedAs = stats.saved_as ? ` Saved as ${String(stats.saved_as)}.` : '';

        if (currentMode === 'translator') {
            if (count >= 2 && merged) {
                resultLink.textContent = 'View Merged Report';
                resultDesc.textContent =
                    `Merged ${count} files in order into one continuous report with spatial layout preserved.${savedAs}`;
            } else if (count >= 2) {
                resultLink.textContent = `View Batch Report (${count} files)`;
                resultDesc.textContent =
                    `Translated ${count} files separately. The batch report links to each document.${savedAs}`;
            } else {
                resultLink.textContent = 'View Report In Browser';
                resultDesc.textContent =
                    `Your document has been translated with spatial layout preserved.${savedAs}`;
            }
        } else {
            let desc;
            if (count >= 2 && merged) {
                resultLink.textContent = 'Download Merged PDF';
                desc = `Merged ${count} files in order into one PDF.`;
            } else if (count >= 2) {
                resultLink.textContent = `Download Converted ZIP (${count} files)`;
                desc = `Converted ${count} files separately and bundled them as a ZIP.`;
            } else {
                resultLink.textContent = 'View Converted File';
                desc = 'Conversion complete.';
            }
            if (stats.original && stats.compressed) {
                const rawReduction =
                    typeof stats.reduction === 'string' ? stats.reduction.trim() : '';
                const reductionPct = rawReduction ? parseFloat(rawReduction) : 0;
                const hasPositiveReduction =
                    rawReduction.length > 0 &&
                    !rawReduction.startsWith('-') &&
                    rawReduction !== '0%' &&
                    rawReduction !== '0.0%' &&
                    Number.isFinite(reductionPct) &&
                    reductionPct > 0;
                const reduction = hasPositiveReduction
                    ? ` (${rawReduction} reduction)`
                    : '';
                desc += ` ${stats.original} \u2192 ${stats.compressed}${reduction}.`;
            }
            resultDesc.textContent = desc + savedAs;
        }
        resultLink.href = data.result_url || '#';
    }

    // --- First-Run Setup Wizard (Vector SVGs & DOM APIs only) ---
    const setupWizard = document.getElementById('setup-wizard');
    const setupProgressArea = document.getElementById('setup-progress-area');
    const setupProgressFill = document.getElementById('setup-progress-fill');
    const setupProgressText = document.getElementById('setup-progress-text');
    const setupManual = document.getElementById('setup-manual');
    const setupManualCmd = document.getElementById('setup-manual-cmd');
    const setupInstallAllBtn = document.getElementById('setup-install-all-btn');
    const setupRecheckBtn = document.getElementById('setup-recheck-btn');
    const setupSkipBtn = document.getElementById('setup-skip-btn');
    let _setupInterval = null;

    async function setupCheck() {
        try {
            const res = await fetch('/api/system-check');
            const data = await res.json();
            if (data.all_ok) {
                engineHealthy = true;
                setupWizard.style.display = 'none';
                setEngineLed('ready');
                return;
            }
            engineHealthy = false;
            setEngineLed('idle');
            _renderSetupStatus(data);
            setupWizard.style.display = 'flex';
        } catch (err) {
            engineHealthy = false;
            setEngineLed('idle');
            console.warn('[setup] check failed:', err);
        }
    }

    function _renderSetupStatus(data) {
        const tess = data.tesseract || {};
        const oll = data.ollama || {};
        _setItem('tesseract', Boolean(tess.installed), tess.detail);
        _setItem('ollama', Boolean(oll.running), oll.detail);

        const modelsObj = data.models || {};
        const modelNames = Object.keys(modelsObj);
        const allPulled = modelNames.length > 0 && modelNames.every((m) => modelsObj[m] && modelsObj[m].pulled);
        const modelDetail = modelNames
            .map((m) => `${m}: ${modelsObj[m] && modelsObj[m].pulled ? 'ready' : 'missing'}`)
            .join(', ');
        _setItem('models', allPulled, modelDetail || 'Ollama not running');
    }

    function _setItem(comp, ok, detail) {
        const icon = document.querySelector(`.setup-icon[data-comp="${comp}"]`);
        const det = document.getElementById(`sd-${comp}`);
        const btn = document.querySelector(`.setup-action-btn[data-comp="${comp}"]`);
        if (icon) {
            clearChildren(icon);
            icon.appendChild(createSvgIcon(ok ? 'check' : 'cross'));
            icon.setAttribute('data-state', ok ? 'ok' : 'missing');
        }
        if (det) {
            det.textContent = detail || '';
        }
        if (btn) {
            btn.style.display = ok ? 'none' : '';
            btn.disabled = false;
            btn.textContent = comp === 'models' ? 'Pull' : 'Install';
        }
    }

    function _findManualCmd(result) {
        if (!result) return null;
        if (result.manual_cmd) return String(result.manual_cmd);
        if (result.results && typeof result.results === 'object') {
            for (const val of Object.values(result.results)) {
                if (val && val.manual_cmd) return String(val.manual_cmd);
            }
        }
        return null;
    }

    async function setupInstall(component, btn) {
        if (btn) {
            btn.disabled = true;
            btn.textContent = 'Working...';
        }
        if (component === 'all' && setupInstallAllBtn) {
            setupInstallAllBtn.disabled = true;
            setupInstallAllBtn.textContent = 'Installing...';
        }
        setupProgressArea.style.display = 'block';
        setupManual.style.display = 'none';

        try {
            await fetch('/api/setup/install', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ component }),
            });
        } catch (err) {
            console.warn('[setup] install request failed:', err);
            return;
        }

        if (_setupInterval) clearInterval(_setupInterval);
        _setupInterval = setInterval(async () => {
            try {
                const res = await fetch('/api/setup/progress');
                const p = await res.json();
                if (setupProgressFill) {
                    setupProgressFill.style.width = `${Number(p.percent) || 0}%`;
                }
                if (setupProgressText) {
                    setupProgressText.textContent = p.step || '';
                }

                if (p.done) {
                    clearInterval(_setupInterval);
                    _setupInterval = null;

                    const manualCmd = _findManualCmd(p.result || {});
                    if (manualCmd) {
                        setupManual.style.display = 'block';
                        setupManualCmd.textContent = manualCmd;
                    }

                    await setupCheck();
                    if (setupInstallAllBtn) {
                        setupInstallAllBtn.disabled = false;
                        setupInstallAllBtn.textContent = 'Install All';
                    }

                    const recheck = await fetch('/api/system-check');
                    const recheckData = await recheck.json();
                    if (recheckData.all_ok) {
                        setupProgressText.textContent = 'All set!';
                        setTimeout(() => {
                            setupWizard.style.display = 'none';
                        }, 1500);
                    }
                }
            } catch (err) {
                console.warn('[setup] progress poll failed:', err);
            }
        }, 1000);
    }

    // Bind Setup Wizard controls via addEventListener
    document.querySelectorAll('#setup-checklist .setup-action-btn[data-comp]').forEach((btn) => {
        const comp = btn.getAttribute('data-comp');
        btn.addEventListener('click', () => setupInstall(comp, btn));
    });

    if (setupInstallAllBtn) {
        setupInstallAllBtn.addEventListener('click', () => setupInstall('all', setupInstallAllBtn));
    }

    if (setupRecheckBtn) {
        setupRecheckBtn.addEventListener('click', async () => {
            setupManual.style.display = 'none';
            await setupCheck();
        });
    }

    if (setupSkipBtn) {
        setupSkipBtn.addEventListener('click', () => {
            setupWizard.style.display = 'none';
        });
    }

    setupCheck();
})();
