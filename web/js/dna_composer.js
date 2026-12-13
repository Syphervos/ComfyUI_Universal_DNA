import { app } from "../../../scripts/app.js";
import { api } from "../../../scripts/api.js";

function parseDnaString(dnaStr) {
    const map = {};
    if (!dnaStr) return map;
    const segments = dnaStr.split(/\|(?=(?:[^"]*"[^"]*")*[^"]*$)/);
    for (const seg of segments) {
        const idx = seg.indexOf(":");
        if (idx === -1) continue;
        const locus = seg.slice(0, idx).trim();
        let raw = seg.slice(idx + 1).trim();
        let locked = false;
        if (raw.endsWith("!")) {
            locked = true;
            raw = raw.slice(0, -1).trim();
        }
        let override = null;
        if (raw.startsWith("~")) {
            let txt = raw.slice(1).trim();
            if (txt.startsWith('"') && txt.endsWith('"') && txt.length >= 2) {
                txt = txt.slice(1, -1);
            }
            override = txt;
            raw = "";
        }
        map[locus] = { value: raw, locked: locked, override: override };
    }
    return map;
}

function serializeDnaState(schema, stateMap) {
    const parts = [];
    const loci = (schema && schema.loci) ? schema.loci : {};
    for (const [locus, cfg] of Object.entries(loci)) {
        const defStr = String(cfg.default !== undefined ? cfg.default : "");
        const st = stateMap[locus] || { value: defStr, locked: false, override: null };
        const baseVal = st.value || defStr;
        let valPart = (st.override !== null && st.override !== undefined)
            ? '~"' + st.override.replace(/"/g, "'") + '"'
            : baseVal;
        if (st.locked) valPart += "!";
        parts.push(locus + ":" + valPart);
    }
    const rules = (schema && schema.epistasis_rules) ? schema.epistasis_rules : [];
    for (const rule of rules) {
        const trig = rule.trigger_locus;
        if (!trig || loci[trig]) continue;
        const trigGeno = rule.trigger_genotype || "zz";
        const dom = trigGeno[0] === trigGeno[0].toLowerCase() ? trigGeno[0].toUpperCase() : trigGeno[0].toLowerCase();
        const defVal = dom + dom.toLowerCase();
        const st = stateMap[trig] || { value: defVal, locked: false, override: null };
        let valPart = st.value || defVal;
        if (st.locked) valPart += "!";
        parts.push(trig + ":" + valPart);
    }
    return parts.join("|");
}

function getChoiceList(locus, cfg) {
    const t = cfg.type || "mendelian";
    if (t === "codominant") {
        return Object.entries(cfg.alleles || {}).map(function(entry) {
            const k = entry[0], desc = entry[1];
            return {
                value: k,
                label: k + " — " + desc,
                title: k + " — " + desc
            };
        });
    }
    if (t === "lookup") {
        return Object.entries(cfg.options || {}).map(function(entry) {
            const k = entry[0], desc = entry[1];
            return {
                value: k,
                label: k + " — " + desc,
                title: k + " — " + desc
            };
        });
    }
    if (t === "mendelian") {
        const dom = cfg.dominant_allele || "A";
        const rec = dom === dom.toUpperCase() ? dom.toLowerCase() : dom.toUpperCase();
        const domDesc = (cfg.dominant_label || "Dominant") + (cfg.dominant_prompt ? ": " + cfg.dominant_prompt : "");
        const recDesc = (cfg.recessive_label || "Recessive") + (cfg.recessive_prompt ? ": " + cfg.recessive_prompt : "");
        return [
            { value: dom + dom, label: dom + dom + " — " + domDesc, title: dom + dom + " — " + domDesc },
            { value: dom + rec, label: dom + rec + " — " + domDesc + " (Carrier)", title: dom + rec + " — " + domDesc + " (Carrier)" },
            { value: rec + rec, label: rec + rec + " — " + recDesc, title: rec + rec + " — " + recDesc }
        ];
    }
    return [];
}

app.registerExtension({
    name: "ComfyUI.UniversalDNAComposer",
    nodeCreated: function(node) {
        if (node.comfyClass === "UniversalDNADecoder") {
            const modeWidget = node.widgets ? node.widgets.find(function(w) { return w.name === "render_mode"; }) : null;
            const noteDiv = document.createElement("div");
            noteDiv.style.cssText = "padding:5px 8px; background:#3b1d22; border:1px solid #bf616a; border-radius:4px; color:#f4b8be; font-family:sans-serif; font-size:10.5px; line-height:1.35; box-sizing:border-box;";

            const updateNote = function(modeVal) {
                if (modeVal === "TCG / RPG Card Art") {
                    noteDiv.innerHTML = "⚠️ <b>Card Art Ratio:</b> Set Empty Latent to <b>5:4</b> (1152×896) or <b>4:3</b> (1152×864) so horns &amp; boots don't crop.";
                } else if (modeVal === "3D Asset (TRELLIS)") {
                    noteDiv.innerHTML = "⚠️ <b>3D Asset Ratio:</b> Set Empty Latent to <b>1:1</b> (1024×1024) for clean TRELLIS 3D reconstruction.";
                } else {
                    noteDiv.innerHTML = "⚠️ <b>Scene Mode Ratio:</b> Set Empty Latent to <b>16:9</b> (1344×768) or <b>4:3</b> (1152×864) for wide full-body framing.";
                }
            };

            updateNote(modeWidget ? modeWidget.value : "3D Asset (TRELLIS)");
            node.addDOMWidget("decoder_res_note", "custom", noteDiv, {
                serialize: false,
                hideOnZoom: false,
                getHeight: function() { return 42; },
                getMinHeight: function() { return 42; }
            });

            if (modeWidget) {
                const origModeCb = modeWidget.callback;
                modeWidget.callback = function(val) {
                    if (origModeCb) origModeCb.apply(this, arguments);
                    updateNote(val);
                };
            }
            return;
        }

        if (node.comfyClass !== "UniversalDNAComposer") return;

        const schemaWidget = node.widgets ? node.widgets.find(function(w) { return w.name === "schema_file"; }) : null;
        const dnaWidget = node.widgets ? node.widgets.find(function(w) { return w.name === "dna_sequence"; }) : null;
        if (!schemaWidget || !dnaWidget) return;

        let currentSchema = null;
        let stateMap = parseDnaString(dnaWidget.value);
        let isSyncingFromUI = false;

        const container = document.createElement("div");
        container.style.cssText = "display:flex; flex-direction:column; gap:6px; padding:8px; width:100%; height:440px; background:#1a1d24; border:1px solid #2e3440; border-radius:6px; font-family:sans-serif; font-size:11px; color:#e5e9f0; overflow-y:auto; box-sizing:border-box;";

        node.addDOMWidget("dna_composer_ui", "custom", container, {
            serialize: false,
            hideOnZoom: false,
            getHeight: function() { return 450; },
            getMinHeight: function() { return 450; }
        });

        const syncToDnaWidget = function() {
            if (!currentSchema) return;
            isSyncingFromUI = true;
            try {
                dnaWidget.value = serializeDnaState(currentSchema, stateMap);
                if (dnaWidget.callback) dnaWidget.callback(dnaWidget.value);
                node.setDirtyCanvas(true, true);
            } finally {
                isSyncingFromUI = false;
            }
        };

        const renderComposerUI = function() {
            container.innerHTML = "";
            if (!currentSchema) {
                container.textContent = "Loading schema...";
                return;
            }

            const resNote = document.createElement("div");
            resNote.innerHTML = "⚠️ <b>Recommended Latent Ratio:</b> <b>5:4</b> (1152×896) or <b>4:3</b> (1152×864) for Card Art &nbsp;|&nbsp; <b>1:1</b> (1024×1024) for 3D / TRELLIS";
            resNote.style.cssText = "padding:5px 7px; background:#3b1d22; border:1px solid #bf616a; border-radius:4px; color:#f4b8be; font-size:10.5px; line-height:1.35; margin-bottom:2px;";
            container.appendChild(resNote);

            const toolbar = document.createElement("div");
            toolbar.style.cssText = "display:flex; gap:5px; flex-wrap:wrap; margin-bottom:4px;";

            const makeBtn = function(text, bg, title, onClick) {
                const b = document.createElement("button");
                b.type = "button";
                b.textContent = text;
                b.title = title;
                b.style.cssText = "flex:1; min-width:90px; padding:5px 7px; background:" + bg + "; color:#fff; border:none; border-radius:4px; font-size:11px; font-weight:600; cursor:pointer;";
                b.onclick = function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    onClick();
                };
                return b;
            };

            toolbar.appendChild(makeBtn("🎲 Randomize", "#3b4252", "Randomize all unlocked traits", function() {
                for (const [locus, cfg] of Object.entries(currentSchema.loci || {})) {
                    if (stateMap[locus] && stateMap[locus].locked) continue;
                    if (stateMap[locus] && stateMap[locus].override !== null && stateMap[locus].override !== undefined) continue;

                    if (cfg.type === "polygenic") {
                        const minV = Number(cfg.min !== undefined ? cfg.min : 0);
                        const maxV = Number(cfg.max !== undefined ? cfg.max : 100);
                        const dec = Number(cfg.decimals !== undefined ? cfg.decimals : 2);
                        const rnd = minV + Math.random() * (maxV - minV);
                        stateMap[locus] = {
                            value: dec > 0 ? rnd.toFixed(dec) : String(Math.round(rnd)),
                            locked: false,
                            override: null
                        };
                    } else {
                        const choices = getChoiceList(locus, cfg);
                        if (choices.length) {
                            const pick = choices[Math.floor(Math.random() * choices.length)].value;
                            stateMap[locus] = { value: pick, locked: false, override: null };
                        }
                    }
                }
                syncToDnaWidget();
                renderComposerUI();
            }));

            toolbar.appendChild(makeBtn("⚡ Evolve (+1 Tier)", "#5e81ac", "Step unlocked polygenic traits +25% toward max & upgrade recessive traits", function() {
                for (const [locus, cfg] of Object.entries(currentSchema.loci || {})) {
                    if (stateMap[locus] && stateMap[locus].locked) continue;
                    if (stateMap[locus] && stateMap[locus].override !== null && stateMap[locus].override !== undefined) continue;
                    const cur = (stateMap[locus] && stateMap[locus].value) ? stateMap[locus].value : String(cfg.default !== undefined ? cfg.default : "");

                    if (cfg.type === "polygenic") {
                        const minV = Number(cfg.min !== undefined ? cfg.min : 0);
                        const maxV = Number(cfg.max !== undefined ? cfg.max : 100);
                        const dec = Number(cfg.decimals !== undefined ? cfg.decimals : 2);
                        const num = parseFloat(cur);
                        const nextVal = Math.min(maxV, (isNaN(num) ? minV : num) + (maxV - minV) * 0.25);
                        stateMap[locus] = {
                            value: dec > 0 ? nextVal.toFixed(dec) : String(Math.round(nextVal)),
                            locked: false,
                            override: null
                        };
                    } else if (cfg.type === "mendelian") {
                        const dom = cfg.dominant_allele || "A";
                        stateMap[locus] = { value: dom + dom, locked: false, override: null };
                    } else if (cfg.type === "lookup") {
                        const keys = Object.keys(cfg.options || {});
                        if (keys.length > 1) {
                            const idx = keys.indexOf(cur);
                            const nextKey = (idx === -1 || idx === 0) ? keys[1] : keys[Math.min(keys.length - 1, idx + 1)];
                            stateMap[locus] = { value: nextKey, locked: false, override: null };
                        }
                    }
                }
                syncToDnaWidget();
                renderComposerUI();
            }));

            toolbar.appendChild(makeBtn("↺ Reset", "#4c566a", "Reset all traits to schema defaults", function() {
                stateMap = {};
                syncToDnaWidget();
                renderComposerUI();
            }));

            container.appendChild(toolbar);

            for (const [locus, cfg] of Object.entries(currentSchema.loci || {})) {
                const defStr = String(cfg.default !== undefined ? cfg.default : "");
                if (!stateMap[locus]) {
                    stateMap[locus] = { value: defStr, locked: false, override: null };
                } else if (!stateMap[locus].value) {
                    stateMap[locus].value = defStr;
                }
                const st = stateMap[locus];
                const hasOverride = (st.override !== null && st.override !== undefined);

                const row = document.createElement("div");
                row.style.cssText = "display:flex; flex-direction:column; gap:4px; padding:6px; background:" + (st.locked ? "#242936" : "#21252e") + "; border:1px solid " + (st.locked ? "#88c0d0" : "#2e3440") + "; border-radius:5px;";

                const topLine = document.createElement("div");
                topLine.style.cssText = "display:flex; align-items:center; gap:5px;";

                const label = document.createElement("span");
                label.textContent = locus;
                label.title = cfg.linkage_group ? ("Linkage Group: " + cfg.linkage_group) : (cfg.type || "locus");
                label.style.cssText = "min-width:74px; font-weight:700; color:#88c0d0; font-size:11px;";
                topLine.appendChild(label);

                if (cfg.type === "polygenic") {
                    const minV = Number(cfg.min !== undefined ? cfg.min : 0);
                    const maxV = Number(cfg.max !== undefined ? cfg.max : 100);
                    const dec = Number(cfg.decimals !== undefined ? cfg.decimals : 2);
                    const step = dec > 0 ? Math.pow(10, -dec) : 1;

                    const slider = document.createElement("input");
                    slider.type = "range";
                    slider.min = minV;
                    slider.max = maxV;
                    slider.step = step;
                    slider.value = parseFloat(st.value) || minV;
                    slider.disabled = hasOverride;
                    slider.style.cssText = "flex:1; accent-color:#88c0d0; cursor:pointer;";

                    const valBadge = document.createElement("span");
                    valBadge.textContent = st.value;
                    valBadge.style.cssText = "min-width:38px; text-align:right; font-family:monospace; color:#eceff4;";

                    slider.oninput = function() {
                        const formatted = dec > 0
                            ? parseFloat(slider.value).toFixed(dec)
                            : String(Math.round(parseFloat(slider.value)));
                        st.value = formatted;
                        valBadge.textContent = formatted;
                        syncToDnaWidget();
                    };

                    topLine.appendChild(slider);
                    topLine.appendChild(valBadge);
                } else {
                    const select = document.createElement("select");
                    select.disabled = hasOverride;
                    select.style.cssText = "flex:1; min-width:0; background:#2e3440; color:#eceff4; border:1px solid #434c5e; border-radius:4px; padding:3px 4px; font-size:11px;";
                    const choices = getChoiceList(locus, cfg);
                    let activeDescText = "";
                    for (const ch of choices) {
                        const opt = document.createElement("option");
                        opt.value = ch.value;
                        opt.textContent = ch.label;
                        opt.title = ch.title || ch.label;
                        if (ch.value === st.value) {
                            opt.selected = true;
                            activeDescText = ch.title || ch.label;
                        }
                        select.appendChild(opt);
                    }
                    select.title = activeDescText;
                    select.onchange = function() {
                        st.value = select.value;
                        syncToDnaWidget();
                        renderComposerUI();
                    };
                    topLine.appendChild(select);
                }

                const lockBtn = document.createElement("button");
                lockBtn.type = "button";
                lockBtn.textContent = st.locked ? "🔒" : "🔓";
                lockBtn.title = st.locked ? "Locked (preserved during Randomize & Evolve)" : "Unlocked (click to freeze trait)";
                lockBtn.style.cssText = "padding:2px 5px; background:" + (st.locked ? "#5e81ac" : "#2e3440") + "; color:#fff; border:1px solid #4c566a; border-radius:4px; cursor:pointer;";
                lockBtn.onclick = function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    st.locked = !st.locked;
                    syncToDnaWidget();
                    renderComposerUI();
                };
                topLine.appendChild(lockBtn);

                const ovBtn = document.createElement("button");
                ovBtn.type = "button";
                ovBtn.textContent = "✏️";
                ovBtn.title = hasOverride ? "Click to disable custom override & restore dropdown/slider" : "Custom description override (replaces schema prompt for this trait)";
                ovBtn.style.cssText = "padding:2px 5px; background:" + (hasOverride ? "#bf616a" : "#2e3440") + "; color:#fff; border:1px solid #4c566a; border-radius:4px; cursor:pointer;";
                ovBtn.onclick = function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    st.override = hasOverride ? null : "";
                    syncToDnaWidget();
                    renderComposerUI();
                };
                topLine.appendChild(ovBtn);

                row.appendChild(topLine);

                if (hasOverride) {
                    const ovInput = document.createElement("input");
                    ovInput.type = "text";
                    ovInput.placeholder = "Custom " + locus + " prompt (e.g. red wood with a dark crimson grain)...";
                    ovInput.value = st.override;
                    ovInput.style.cssText = "width:100%; box-sizing:border-box; background:#14171d; color:#ebcb8b; border:1px solid #bf616a; border-radius:4px; padding:4px 6px; font-size:11px;";
                    ovInput.onkeydown = function(e) { e.stopPropagation(); };
                    ovInput.oninput = function(e) {
                        e.stopPropagation();
                        st.override = ovInput.value;
                        syncToDnaWidget();
                    };
                    row.appendChild(ovInput);
                } else {
                    let fullPrompt = "";
                    if (cfg.type === "polygenic") {
                        const num = parseFloat(st.value);
                        const tiers = (cfg.tiers || []).slice().sort(function(a, b) { return Number(a.max_val) - Number(b.max_val); });
                        const match = tiers.find(function(t) { return num <= Number(t.max_val); }) || tiers[tiers.length - 1];
                        if (match) fullPrompt = (match.label ? match.label + ": " : "") + (match.prompt || "");
                    } else if (cfg.type === "codominant" && cfg.alleles) {
                        fullPrompt = cfg.alleles[st.value] || "";
                    } else if (cfg.type === "lookup" && cfg.options) {
                        fullPrompt = cfg.options[st.value] || "";
                    } else if (cfg.type === "mendelian") {
                        const dom = cfg.dominant_allele || "A";
                        fullPrompt = (st.value && st.value.indexOf(dom) !== -1) ? (cfg.dominant_prompt || "") : (cfg.recessive_prompt || "");
                    }
                    if (fullPrompt) {
                        const descLine = document.createElement("div");
                        descLine.textContent = fullPrompt;
                        descLine.style.cssText = "color:#a3be8c; font-size:10px; line-height:1.3; padding-left:79px; white-space:normal; word-break:break-word;";
                        row.appendChild(descLine);
                    }
                }

                container.appendChild(row);
            }

            const rules = currentSchema.epistasis_rules || [];
            for (const rule of rules) {
                const trig = rule.trigger_locus;
                if (!trig || (currentSchema.loci && currentSchema.loci[trig])) continue;
                const trigGeno = rule.trigger_genotype || "zz";
                const dom = trigGeno[0] === trigGeno[0].toLowerCase() ? trigGeno[0].toUpperCase() : trigGeno[0].toLowerCase();
                const normalVal = dom + dom.toLowerCase();

                if (!stateMap[trig]) {
                    stateMap[trig] = { value: normalVal, locked: false, override: null };
                }
                const st = stateMap[trig];
                const isTriggered = st.value === trigGeno;

                const epiRow = document.createElement("div");
                epiRow.style.cssText = "display:flex; align-items:center; gap:6px; padding:6px; background:" + (isTriggered ? "#3b232a" : "#21252e") + "; border:1px solid " + (isTriggered ? "#bf616a" : "#2e3440") + "; border-radius:5px;";

                const lbl = document.createElement("span");
                lbl.textContent = trig + " (Epistasis)";
                lbl.style.cssText = "font-weight:700; color:#ebcb8b; flex:1;";
                epiRow.appendChild(lbl);

                const toggleBtn = document.createElement("button");
                toggleBtn.type = "button";
                toggleBtn.textContent = isTriggered ? ("ACTIVE (" + trigGeno + ")") : ("Normal (" + normalVal + ")");
                toggleBtn.style.cssText = "padding:3px 8px; background:" + (isTriggered ? "#bf616a" : "#3b4252") + "; color:#fff; border:none; border-radius:4px; font-size:11px; cursor:pointer;";
                toggleBtn.onclick = function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    st.value = isTriggered ? normalVal : trigGeno;
                    syncToDnaWidget();
                    renderComposerUI();
                };
                epiRow.appendChild(toggleBtn);
                container.appendChild(epiRow);
            }

            if (!node._dnaInitialSized) {
                node._dnaInitialSized = true;
                const curW = Array.isArray(node.size) ? node.size[0] : 520;
                const curH = Array.isArray(node.size) ? node.size[1] : 640;
                node.setSize([Math.max(curW, 520), Math.max(curH, 640)]);
            }
        };

        const loadSchema = async function(filename, resetState) {
            try {
                const resp = await api.fetchApi("/universal_dna/schema/" + encodeURIComponent(filename));
                if (!resp.ok) {
                    container.textContent = "Schema API HTTP " + resp.status + " for " + filename;
                    return;
                }
                currentSchema = await resp.json();
                if (resetState || !dnaWidget.value || !dnaWidget.value.trim()) {
                    stateMap = {};
                    syncToDnaWidget();
                } else {
                    stateMap = parseDnaString(dnaWidget.value);
                }
                renderComposerUI();
            } catch (err) {
                container.textContent = "Error loading schema: " + err;
            }
        };

        const origSchemaCb = schemaWidget.callback;
        schemaWidget.callback = function(val) {
            if (origSchemaCb) origSchemaCb.apply(this, arguments);
            loadSchema(val, true);
        };

        const origDnaCb = dnaWidget.callback;
        dnaWidget.callback = function(val) {
            if (origDnaCb) origDnaCb.apply(this, arguments);
            if (isSyncingFromUI) return;
            stateMap = parseDnaString(val);
            renderComposerUI();
        };

        setTimeout(function() { loadSchema(schemaWidget.value, false); }, 100);
    }
});
