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
    function getBtnLabel() {
        if (currentMode === 'translator') return 'Start Translation';
        if (currentMode === 'converter') return 'Start Conversion';
        return 'Start';
    }

    function updateStartBtn() {
        if (!selectedFile) {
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
        selectedFile = null;
        fileInput.value = '';
        fileNameDisplay.textContent = '';
        fileNameDisplay.style.display = 'none';
        if (fileSizeEl) fileSizeEl.textContent = '';
        if (fileSummary) fileSummary.style.display = 'none';
        if (dropZonePrompt) dropZonePrompt.style.display = 'flex';
        dropZone.classList.remove('has-file');
        startBtn.disabled = true;
        startBtn.title = '';
        startBtn.textContent = getBtnLabel();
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

    // --- File Upload & Drag-and-Drop ---
    const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;
    const ALLOWED_EXTS = ['pdf', 'jpg', 'jpeg', 'png', 'txt'];
    const ALLOWED_MIMES = ['application/pdf', 'image/jpeg', 'image/png', 'text/plain'];

    dropZone.addEventListener('click', (e) => {
        if (clearFileBtn && clearFileBtn.contains(e.target)) return;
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
            handleFile(e.dataTransfer.files[0]);
        }
    });

    fileInput.addEventListener('change', () => {
        if (fileInput.files && fileInput.files.length) {
            handleFile(fileInput.files[0]);
        }
    });

    if (clearFileBtn) {
        clearFileBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            clearSelectedFile();
            hideError();
        });
    }

    function handleFile(file) {
        const parts = file.name.split('.');
        const ext = parts.length > 1 ? parts.pop().toLowerCase() : '';
        const mimeOk = file.type ? ALLOWED_MIMES.includes(file.type) : ALLOWED_EXTS.includes(ext);
        if (!mimeOk && !ALLOWED_EXTS.includes(ext)) {
            showError('Please upload a PDF, image (JPG/PNG), or TXT file.');
            return;
        }
        if (file.size > MAX_UPLOAD_BYTES) {
            showError('File too large. Maximum size is 50 MB.');
            return;
        }

        hideError();
        selectedFile = file;

        if (fileExtBadge) {
            fileExtBadge.textContent = (ext || 'DOC').toUpperCase();
        }
        fileNameDisplay.textContent = file.name;
        fileNameDisplay.style.display = 'block';
        if (fileSizeEl) {
            fileSizeEl.textContent = formatFileSize(file.size);
        }
        if (dropZonePrompt) {
            dropZonePrompt.style.display = 'none';
        }
        if (fileSummary) {
            fileSummary.style.display = 'flex';
        }
        dropZone.classList.add('has-file');

        updateStartBtn();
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

    // --- Cancel Job ---
    cancelBtn.addEventListener('click', async () => {
        if (!jobId) return;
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

    // --- Start Job Execution ---
    startBtn.addEventListener('click', async () => {
        if (!selectedFile) return;
        updateStartBtn();
        if (startBtn.disabled) return;

        hideError();
        startBtn.disabled = true;
        startBtn.textContent = 'Uploading...';
        ocrFallbackNotice.style.display = 'none';

        try {
            // Step 1: Upload
            const formData = new FormData();
            formData.append('file', selectedFile);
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

        if (currentMode === 'translator') {
            resultLink.textContent = 'View Report In Browser';
            resultDesc.textContent = 'Your document has been translated with spatial layout preserved.';
        } else {
            resultLink.textContent = 'Download / View File';
            let desc = 'Conversion complete.';
            if (data.stats) {
                desc += ` Reduced to ${data.stats.compressed} (${data.stats.reduction} saved).`;
            }
            resultDesc.textContent = desc;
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
