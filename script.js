document.addEventListener('DOMContentLoaded', () => {
    const $ = (id) => document.getElementById(id);
    const SVG_NS = 'http://www.w3.org/2000/svg';
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

    const tablesContainer = $('tables-container');
    const tableTemplate = $('table-template');
    const columnTemplate = $('column-template');
    const addTableBtn = $('add-table-btn');
    const numRowsInput = $('num-rows');
    const aiContextInput = $('ai-context');
    const suggestSchemaBtn = $('suggest-schema-btn');
    const aiStatus = $('ai-status');
    const aiPill = $('ai-pill');
    const generateBtn = $('generate-btn');
    const fkDatalist = $('fk-ref-options');
    const relationMap = $('relation-map');
    const mapCaption = $('map-caption');
    const mapIssues = $('map-issues');
    const resultsSection = $('results');
    const resultSummary = $('result-summary');
    const resultMessages = $('result-messages');
    const downloadAll = $('download-all');
    const previewContainer = $('preview-container');

    $('current-year').textContent = new Date().getFullYear();

    // ------------------------------------------------------------------
    // Tipe kolom
    // ------------------------------------------------------------------
    const COLUMN_TYPES = Array.from(columnTemplate.content.querySelectorAll('.column-type option')).map(o => o.value);
    const TYPE_ALIASES = {
        serial: 'auto_increment', identity: 'auto_increment', int: 'integer', number: 'integer',
        double: 'float', decimal: 'float', bool: 'boolean', varchar: 'string', str: 'string',
        datetime: 'date', timestamp: 'date', custom: 'custom_list', enum: 'custom_list', list: 'custom_list',
        fk: 'foreign_key', relation: 'foreign_key', reference: 'foreign_key', longtext: 'text',
    };
    const SHORT_LABELS = {
        auto_increment: 'ID otomatis', uuid: 'UUID', foreign_key: 'relasi', string: 'teks acak',
        ai_text: 'teks dari AI', fullname: 'nama lengkap', email: 'email', address: 'alamat',
        text: 'paragraf', integer: 'bilangan bulat', float: 'desimal', date: 'tanggal',
        boolean: 'ya/tidak', custom_list: 'pilihan dari daftar',
    };
    const OPTION_PLACEHOLDERS = {
        auto_increment: 'start=1 (opsional)',
        string: 'min_len=5,max_len=20',
        integer: 'min=0,max=1000',
        float: 'min=0,max=100,precision=2',
        date: 'start=2020-01-01,end=today',
        custom_list: 'aktif,nonaktif,pending',
        ai_text: 'Petunjuk untuk AI (opsional)',
        foreign_key: 'NamaTabel.kolom',
    };
    const ROLE_ICONS = { key: '#i-key', relation: '#i-link', ai: '#i-spark' };
    const ROLE_TITLES = { key: 'Kunci utama', relation: 'Relasi ke tabel lain', ai: 'Diisi AI' };

    // "FullName", "Custom_List", "FK" -> nilai <option> yang valid.
    function normalizeType(type) {
        const key = String(type || '').trim().toLowerCase().replace(/[\s_-]+/g, '');
        return COLUMN_TYPES.find(v => v.replace(/_/g, '') === key) || TYPE_ALIASES[key] || 'string';
    }

    function roleOf(type, unique) {
        if (type === 'auto_increment' || (type === 'uuid' && unique)) return 'key';
        if (type === 'foreign_key') return 'relation';
        if (type === 'ai_text') return 'ai';
        return '';
    }

    function parseRef(text) {
        const match = String(text || '').trim().match(/^(?:ref\s*=\s*)?([^.=,]+?)\s*\.\s*([^.=,]+?)$/i);
        return match ? { table: match[1].trim(), column: match[2].trim() } : null;
    }

    function makeEl(tag, className, text) {
        const el = document.createElement(tag);
        if (className) el.className = className;
        if (text !== undefined) el.textContent = text;
        return el;
    }

    function iconEl(id) {
        const svg = document.createElementNS(SVG_NS, 'svg');
        svg.setAttribute('class', 'icon');
        svg.setAttribute('aria-hidden', 'true');
        const use = document.createElementNS(SVG_NS, 'use');
        use.setAttribute('href', id);
        svg.appendChild(use);
        return svg;
    }

    function defaultRows() {
        return parseInt(numRowsInput.value, 10) || 10;
    }

    // ------------------------------------------------------------------
    // Builder: tabel & kolom
    // ------------------------------------------------------------------
    function updateColumnUI(colEl) {
        const type = colEl.querySelector('.column-type').value;
        const unique = colEl.querySelector('.column-unique').checked;
        const nullable = colEl.querySelector('.column-nullable').checked;
        const optionsInput = colEl.querySelector('.column-options');
        const role = roleOf(type, unique);
        const isAuto = type === 'auto_increment';

        colEl.dataset.role = role;
        const roleEl = colEl.querySelector('.col-role');
        roleEl.dataset.role = role;
        roleEl.title = ROLE_TITLES[role] || '';
        roleEl.querySelector('use').setAttribute('href', ROLE_ICONS[role] || '');

        const placeholder = OPTION_PLACEHOLDERS[type];
        optionsInput.classList.toggle('is-hidden', !placeholder);
        optionsInput.placeholder = placeholder || '';
        if (type === 'foreign_key') optionsInput.setAttribute('list', 'fk-ref-options');
        else optionsInput.removeAttribute('list');

        // ID otomatis selalu unik dan tidak pernah kosong.
        colEl.querySelector('.unique-label').classList.toggle('is-hidden', isAuto);
        colEl.querySelector('.nullable-label').classList.toggle('is-hidden', isAuto);
        colEl.querySelector('.chance-field').classList.toggle('is-hidden', isAuto || !nullable);
    }

    function addColumnToTableUI(columnsContainer, data = {}) {
        const colEl = columnTemplate.content.firstElementChild.cloneNode(true);
        colEl.querySelector('.column-name').value = data.name || '';
        colEl.querySelector('.column-type').value = data.type ? normalizeType(data.type) : 'string';
        colEl.querySelector('.column-options').value = data.options || '';
        colEl.querySelector('.column-unique').checked = Boolean(data.unique);
        colEl.querySelector('.column-nullable').checked = Boolean(data.nullable);
        colEl.querySelector('.column-nullable-chance').value = data.nullable_chance || 10;
        updateColumnUI(colEl);
        columnsContainer.appendChild(colEl);
        return colEl;
    }

    function addTableToUI(name = '', columns = [], numRows = null) {
        const tableEl = tableTemplate.content.firstElementChild.cloneNode(true);
        const columnsContainer = tableEl.querySelector('.columns-container');
        tableEl.querySelector('.table-name').value = name;
        const rowsInput = tableEl.querySelector('.table-rows');
        rowsInput.placeholder = defaultRows();
        if (numRows) rowsInput.value = numRows;
        if (columns.length > 0) columns.forEach(col => addColumnToTableUI(columnsContainer, col));
        else addColumnToTableUI(columnsContainer, { type: 'auto_increment', name: 'id' });
        tablesContainer.appendChild(tableEl);
        return tableEl;
    }

    // Satu set listener untuk semua tabel (termasuk yang ditambahkan belakangan).
    tablesContainer.addEventListener('click', (event) => {
        const button = event.target.closest('button');
        if (!button) return;
        const tableEl = button.closest('.entity');
        if (button.classList.contains('add-column-btn')) {
            const colEl = addColumnToTableUI(tableEl.querySelector('.columns-container'));
            colEl.querySelector('.column-name').focus();
        } else if (button.classList.contains('remove-column-btn')) {
            button.closest('.column-definition').remove();
        } else if (button.classList.contains('remove-table-btn')) {
            tableEl.remove();
            if (tablesContainer.children.length === 0) addTableToUI();
        } else {
            return;
        }
        scheduleMapUpdate();
    });

    tablesContainer.addEventListener('change', (event) => {
        const colEl = event.target.closest('.column-definition');
        if (colEl) updateColumnUI(colEl);
        scheduleMapUpdate();
    });

    tablesContainer.addEventListener('input', () => scheduleMapUpdate());

    tablesContainer.addEventListener('focusin', (event) => {
        if (event.target.matches('.column-options[list]')) refreshFkOptions();
    });

    addTableBtn.addEventListener('click', () => {
        const tableEl = addTableToUI();
        tableEl.querySelector('.table-name').focus();
        scheduleMapUpdate();
    });

    numRowsInput.addEventListener('input', () => {
        document.querySelectorAll('.table-rows').forEach(input => { input.placeholder = defaultRows(); });
        scheduleMapUpdate();
    });

    // Saran "Tabel.kolom" untuk kolom relasi; kolom kunci ditaruh paling atas.
    function refreshFkOptions() {
        const entries = [];
        readSchema().tables.forEach(table => {
            if (!table.name) return;
            table.columns.forEach(col => {
                if (!col.name || col.type === 'foreign_key') return;
                const isKey = roleOf(col.type, col.unique) === 'key' || col.unique;
                entries.push({ value: `${table.name}.${col.name}`, label: isKey ? `${SHORT_LABELS[col.type]}, disarankan` : SHORT_LABELS[col.type], isKey });
            });
        });
        entries.sort((a, b) => Number(b.isKey) - Number(a.isKey));
        fkDatalist.replaceChildren(...entries.map(entry => {
            const option = document.createElement('option');
            option.value = entry.value;
            option.label = entry.label;
            return option;
        }));
    }

    function readSchema() {
        const tables = Array.from(tablesContainer.querySelectorAll('.entity')).map(tableEl => {
            const rowsValue = tableEl.querySelector('.table-rows').value.trim();
            return {
                el: tableEl,
                name: tableEl.querySelector('.table-name').value.trim(),
                num_rows: rowsValue ? parseInt(rowsValue, 10) : null,
                columns: Array.from(tableEl.querySelectorAll('.column-definition')).map(colEl => {
                    const nullable = colEl.querySelector('.column-nullable').checked;
                    return {
                        name: colEl.querySelector('.column-name').value.trim(),
                        type: colEl.querySelector('.column-type').value,
                        options: colEl.querySelector('.column-options').value.trim(),
                        unique: colEl.querySelector('.column-unique').checked,
                        nullable,
                        nullable_chance: nullable ? (parseInt(colEl.querySelector('.column-nullable-chance').value, 10) || 0) : 0,
                    };
                }),
            };
        });
        return { tables };
    }

    // ------------------------------------------------------------------
    // Peta relasi
    // ------------------------------------------------------------------
    let mapTimer = null;
    let mapState = null;

    function scheduleMapUpdate() {
        clearTimeout(mapTimer);
        mapTimer = setTimeout(renderRelationMap, 120);
    }

    function analyzeSchema() {
        const { tables } = readSchema();
        const issues = [];
        const problem = new Set();
        const byName = new Map();
        tables.forEach((table, index) => {
            if (!table.name) return;
            const key = table.name.toLowerCase();
            if (byName.has(key)) {
                issues.push(`Nama tabel ${table.name} dipakai lebih dari sekali.`);
                problem.add(index);
            } else {
                byName.set(key, index);
            }
        });

        const edges = [];
        tables.forEach((table, index) => {
            table.columns.forEach(col => {
                if (col.type !== 'foreign_key' || !col.name) return;
                const label = `${table.name || 'Tabel tanpa nama'}.${col.name}`;
                const ref = parseRef(col.options);
                if (!ref) {
                    issues.push(`${label}: isi tabel rujukan, misalnya Pelanggan.id.`);
                    problem.add(index);
                    return;
                }
                const target = byName.get(ref.table.toLowerCase());
                if (target === undefined) {
                    issues.push(`${label}: tabel ${ref.table} tidak ada.`);
                    problem.add(index);
                    return;
                }
                const hasColumn = tables[target].columns.some(c => c.name.toLowerCase() === ref.column.toLowerCase());
                if (!hasColumn) {
                    issues.push(`${label}: kolom ${ref.column} tidak ada di tabel ${tables[target].name}.`);
                    problem.add(index);
                    return;
                }
                edges.push({ from: target, to: index });
            });
        });

        // Kedalaman = jarak dari tabel induk paling atas; sekaligus mendeteksi relasi melingkar.
        const parents = tables.map(() => new Set());
        edges.forEach(edge => { if (edge.from !== edge.to) parents[edge.to].add(edge.from); });
        const depth = new Array(tables.length).fill(null);
        const visiting = new Set();
        let cycle = null;
        function visit(index, path) {
            if (depth[index] !== null) return depth[index];
            if (visiting.has(index)) {
                if (!cycle) cycle = path.slice(path.indexOf(index)).concat(index);
                return 0;
            }
            visiting.add(index);
            let d = 0;
            parents[index].forEach(parent => { d = Math.max(d, visit(parent, path.concat(index)) + 1); });
            visiting.delete(index);
            depth[index] = d;
            return d;
        }
        tables.forEach((_, index) => visit(index, []));
        if (cycle) {
            const names = cycle.map(i => tables[i].name || 'Tabel tanpa nama');
            issues.push(`Relasi melingkar: ${names.join(' → ')}. Hapus salah satu relasi.`);
            cycle.forEach(i => problem.add(i));
        }
        return { tables, edges, depth, issues, problem, hasCycle: Boolean(cycle) };
    }

    function renderRelationMap() {
        const analysis = analyzeSchema();
        const { tables, edges, depth, issues, problem } = analysis;
        relationMap.replaceChildren();

        const svg = document.createElementNS(SVG_NS, 'svg');
        svg.setAttribute('class', 'map-edges');
        svg.setAttribute('aria-hidden', 'true');
        relationMap.appendChild(svg);

        const nodes = [];
        const levels = new Map();
        tables.forEach((table, index) => {
            const level = depth[index] || 0;
            if (!levels.has(level)) levels.set(level, []);
            levels.get(level).push(index);
        });
        [...levels.keys()].sort((a, b) => a - b).forEach(level => {
            const row = makeEl('div', 'map-level');
            levels.get(level).forEach(index => {
                const table = tables[index];
                const node = makeEl('button', 'map-node');
                node.type = 'button';
                node.dataset.index = index;
                node.appendChild(makeEl('strong', '', table.name || 'Tabel tanpa nama'));
                node.appendChild(makeEl('span', '', `${(table.num_rows || defaultRows()).toLocaleString('id-ID')} baris`));
                node.setAttribute('aria-label', `Ke tabel ${table.name || 'tanpa nama'}`);
                if (problem.has(index)) node.classList.add('is-problem');
                nodes[index] = node;
                row.appendChild(node);
            });
            relationMap.appendChild(row);
        });

        mapIssues.replaceChildren(...issues.map(text => makeEl('li', '', text)));
        if (edges.length > 0) {
            mapCaption.textContent = 'Panah menunjuk dari tabel induk ke tabel yang merujuknya. Tabel induk dibuat lebih dulu.';
        } else if (tables.length > 1) {
            mapCaption.textContent = 'Tabel belum saling terhubung. Tambahkan kolom bertipe Relasi untuk menghubungkannya.';
        } else {
            mapCaption.textContent = 'Tambahkan tabel kedua dengan kolom Relasi untuk melihat hubungannya di sini.';
        }

        mapState = { analysis, nodes, svg };
        drawEdges();
    }

    function drawEdges() {
        if (!mapState) return;
        const { analysis, nodes, svg } = mapState;
        const box = relationMap.getBoundingClientRect();
        svg.setAttribute('viewBox', `0 0 ${box.width} ${box.height}`);
        svg.replaceChildren();

        const defs = document.createElementNS(SVG_NS, 'defs');
        const marker = document.createElementNS(SVG_NS, 'marker');
        marker.setAttribute('id', 'map-arrow');
        marker.setAttribute('viewBox', '0 0 10 10');
        marker.setAttribute('refX', '9');
        marker.setAttribute('refY', '5');
        marker.setAttribute('markerWidth', '7');
        marker.setAttribute('markerHeight', '7');
        marker.setAttribute('orient', 'auto-start-reverse');
        const tip = document.createElementNS(SVG_NS, 'path');
        tip.setAttribute('d', 'M0 0L10 5L0 10z');
        tip.setAttribute('fill', '#6e48c7');
        marker.appendChild(tip);
        defs.appendChild(marker);
        svg.appendChild(defs);

        analysis.edges.forEach(edge => {
            const a = nodes[edge.from].getBoundingClientRect();
            const b = nodes[edge.to].getBoundingClientRect();
            const ax = a.left - box.left, ay = a.top - box.top;
            const bx = b.left - box.left, by = b.top - box.top;
            let d;
            if (edge.from === edge.to) {
                // Relasi ke tabel sendiri: lengkung kecil di sisi kanan simpul.
                const x = ax + a.width, y1 = ay + a.height * 0.3, y2 = ay + a.height * 0.7;
                d = `M${x} ${y1} C${x + 26} ${y1 - 10}, ${x + 26} ${y2 + 10}, ${x + 3} ${y2}`;
            } else if (by > ay + a.height) {
                const x1 = ax + a.width / 2, y1 = ay + a.height;
                const x2 = bx + b.width / 2, y2 = by - 2;
                const mid = (y1 + y2) / 2;
                d = `M${x1} ${y1} C${x1} ${mid}, ${x2} ${mid}, ${x2} ${y2}`;
            } else if (by + b.height < ay) {
                // Panah ke atas (terjadi pada relasi melingkar): lewat sisi kanan.
                const x1 = ax + a.width, y1 = ay + a.height / 2;
                const x2 = bx + b.width + 2, y2 = by + b.height / 2;
                const cx = Math.min(box.width - 6, Math.max(x1, x2) + 44);
                d = `M${x1} ${y1} C${cx} ${y1}, ${cx} ${y2}, ${x2} ${y2}`;
            } else {
                // Simpul sejajar: lengkung pendek di atas simpul.
                const x1 = ax + a.width / 2, x2 = bx + b.width / 2, y = Math.min(ay, by);
                const top = Math.max(4, y - 22);
                d = `M${x1} ${y} C${x1} ${top}, ${x2} ${top}, ${x2} ${y - 2}`;
            }
            const path = document.createElementNS(SVG_NS, 'path');
            path.setAttribute('d', d);
            path.setAttribute('marker-end', 'url(#map-arrow)');
            path.dataset.from = edge.from;
            path.dataset.to = edge.to;
            svg.appendChild(path);
        });
    }

    function setMapFocus(index) {
        if (!mapState) return;
        const { analysis, nodes, svg } = mapState;
        analysis.tables.forEach((table, i) => table.el.classList.toggle('is-highlight', i === index));
        nodes.forEach((node, i) => node && node.classList.toggle('is-active', i === index));
        svg.querySelectorAll('path[data-from]').forEach(path => {
            const linked = Number(path.dataset.from) === index || Number(path.dataset.to) === index;
            path.classList.toggle('is-active', index !== null && linked);
            path.classList.toggle('is-dim', index !== null && !linked);
        });
    }

    relationMap.addEventListener('mouseover', (event) => {
        const node = event.target.closest('.map-node');
        setMapFocus(node ? Number(node.dataset.index) : null);
    });
    relationMap.addEventListener('mouseleave', () => setMapFocus(null));
    relationMap.addEventListener('focusin', (event) => {
        const node = event.target.closest('.map-node');
        if (node) setMapFocus(Number(node.dataset.index));
    });
    relationMap.addEventListener('focusout', () => setMapFocus(null));
    relationMap.addEventListener('click', (event) => {
        const node = event.target.closest('.map-node');
        if (!node || !mapState) return;
        const table = mapState.analysis.tables[Number(node.dataset.index)];
        table.el.scrollIntoView({ behavior: reducedMotion.matches ? 'auto' : 'smooth', block: 'center' });
        table.el.querySelector('.table-name').focus({ preventScroll: true });
    });

    tablesContainer.addEventListener('mouseover', (event) => {
        const tableEl = event.target.closest('.entity');
        if (!mapState || !tableEl) return;
        const index = mapState.analysis.tables.findIndex(t => t.el === tableEl);
        mapState.nodes.forEach((node, i) => node && node.classList.toggle('is-active', i === index));
    });
    tablesContainer.addEventListener('mouseleave', () => {
        if (mapState) mapState.nodes.forEach(node => node && node.classList.remove('is-active'));
    });

    let resizeTimer = null;
    window.addEventListener('resize', () => {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(drawEdges, 100);
    });
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(drawEdges);

    // ------------------------------------------------------------------
    // Komunikasi dengan server
    // ------------------------------------------------------------------
    async function postJSON(url, body) {
        const response = await fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        let data = null;
        try { data = await response.json(); } catch (_) { /* respons bukan JSON */ }
        if (!response.ok) {
            const error = new Error((data && data.error) || `Server membalas dengan status ${response.status}.`);
            error.problems = (data && data.problems) || [];
            throw error;
        }
        return data;
    }

    function setBusy(button, busy, busyText) {
        const label = button.querySelector('span') || button;
        if (busy) {
            button.dataset.label = label.textContent;
            label.textContent = busyText;
            button.setAttribute('aria-busy', 'true');
            button.disabled = true;
        } else {
            label.textContent = button.dataset.label || label.textContent;
            button.removeAttribute('aria-busy');
            button.disabled = button.dataset.locked === 'true';
        }
    }

    fetch('/config').then(r => r.json()).then(config => {
        aiPill.hidden = false;
        if (config.ai_enabled) {
            aiPill.textContent = 'AI aktif';
            aiPill.classList.add('is-on');
            aiPill.title = `Model: ${config.ai_model}`;
        } else {
            aiPill.textContent = 'AI belum aktif';
            aiPill.title = 'Isi GEMINI_API_KEY di file .env lalu jalankan ulang server.';
            suggestSchemaBtn.disabled = true;
            suggestSchemaBtn.dataset.locked = 'true';
            aiStatus.textContent = 'AI belum aktif. Isi GEMINI_API_KEY di file .env lalu jalankan ulang server. Kolom Teks dari AI akan diisi teks acak.';
        }
        if (config.max_rows_per_table) {
            numRowsInput.max = config.max_rows_per_table;
            $('rows-note').textContent = `Dipakai untuk tabel yang jumlah barisnya dikosongkan. Maksimal ${config.max_rows_per_table.toLocaleString('id-ID')} per tabel.`;
        }
    }).catch(() => { /* /config tidak tersedia: biarkan tampilan bawaan */ });

    // ------------------------------------------------------------------
    // Saran skema dari AI
    // ------------------------------------------------------------------
    function schemaHasContent() {
        return readSchema().tables.some(t => t.name || t.columns.some(c => c.name && c.name !== 'id'));
    }

    suggestSchemaBtn.addEventListener('click', async () => {
        const context = aiContextInput.value.trim();
        aiStatus.classList.remove('is-error');
        if (!context) {
            aiStatus.textContent = 'Tulis dulu konteks database-nya, misalnya "toko kopi online".';
            aiContextInput.focus();
            return;
        }
        if (schemaHasContent() && !window.confirm('Skema dari AI akan menggantikan tabel yang sudah ada. Lanjutkan?')) return;

        setBusy(suggestSchemaBtn, true, 'Menyusun skema…');
        aiStatus.textContent = 'AI sedang menyusun tabel dan relasinya…';
        try {
            const suggested = await postJSON('/suggest-schema-ai', { context });
            if (suggested.tables && suggested.tables.length > 0) {
                tablesContainer.replaceChildren();
                suggested.tables.forEach(table => addTableToUI(table.name, table.columns, table.num_rows));
                aiStatus.textContent = `${suggested.tables.length} tabel dari AI dimuat. Periksa dan sesuaikan sebelum membuat data.`;
            } else {
                aiStatus.textContent = 'AI tidak memberikan tabel yang bisa dipakai. Coba perjelas konteksnya.';
            }
        } catch (error) {
            console.error('Saran skema gagal:', error);
            aiStatus.textContent = error.message;
            aiStatus.classList.add('is-error');
        } finally {
            setBusy(suggestSchemaBtn, false);
            if (tablesContainer.children.length === 0) addTableToUI();
            renderRelationMap();
        }
    });

    // ------------------------------------------------------------------
    // Buat data + preview
    // ------------------------------------------------------------------
    function messageBox(kind, title, items) {
        const box = makeEl('div', `message-box ${kind}`);
        box.appendChild(makeEl('strong', '', title));
        if (items && items.length) {
            const list = makeEl('ul');
            items.forEach(item => list.appendChild(makeEl('li', '', item)));
            box.appendChild(list);
        }
        return box;
    }

    function cellContent(value) {
        if (value === null || value === undefined) return makeEl('span', 'cell-null', 'NULL');
        if (typeof value === 'boolean') return document.createTextNode(value ? 'true' : 'false');
        return document.createTextNode(String(value));
    }

    function buildSheet(result) {
        const sheet = makeEl('div', 'sheet');
        const tabs = makeEl('div', 'sheet-tabs');
        tabs.setAttribute('role', 'tablist');
        tabs.setAttribute('aria-label', 'Tabel hasil');
        sheet.appendChild(tabs);

        const tabButtons = [];
        const panels = [];
        result.tables.forEach((table, index) => {
            const tabId = `sheet-tab-${index}`;
            const panelId = `sheet-panel-${index}`;

            const tab = makeEl('button', 'sheet-tab', table.name);
            tab.type = 'button';
            tab.id = tabId;
            tab.setAttribute('role', 'tab');
            tab.setAttribute('aria-controls', panelId);
            tab.appendChild(makeEl('span', '', table.total_rows.toLocaleString('id-ID')));
            tabs.appendChild(tab);
            tabButtons.push(tab);

            const panel = makeEl('div', 'sheet-panel');
            panel.id = panelId;
            panel.setAttribute('role', 'tabpanel');
            panel.setAttribute('aria-labelledby', tabId);

            const scroller = makeEl('div', 'sheet-scroll');
            scroller.tabIndex = 0;
            const grid = makeEl('table', 'sheet-table');
            const headRow = makeEl('tr');
            headRow.appendChild(makeEl('th', 'row-no', '#'));
            table.columns.forEach(col => {
                const th = makeEl('th');
                th.scope = 'col';
                th.appendChild(makeEl('span', 'th-name', col.name));
                const role = roleOf(col.type, true);
                const caption = col.ref ? `→ ${col.ref}` : SHORT_LABELS[col.type] || col.type;
                const roleClass = { key: 'is-key', relation: 'is-relation', ai: 'is-ai' }[role] || '';
                th.appendChild(makeEl('span', `th-type ${roleClass}`.trim(), caption));
                headRow.appendChild(th);
            });
            const thead = makeEl('thead');
            thead.appendChild(headRow);
            const tbody = makeEl('tbody');
            table.preview_rows.forEach((row, rowIndex) => {
                const tr = makeEl('tr');
                tr.appendChild(makeEl('td', 'row-no', String(rowIndex + 1)));
                row.forEach(value => {
                    const td = makeEl('td');
                    td.appendChild(cellContent(value));
                    if (value !== null && value !== undefined) td.title = String(value);
                    tr.appendChild(td);
                });
                tbody.appendChild(tr);
            });
            grid.append(thead, tbody);
            scroller.appendChild(grid);

            const foot = makeEl('div', 'sheet-foot');
            foot.appendChild(makeEl('span', '', `Menampilkan ${table.preview_rows.length} dari ${table.total_rows.toLocaleString('id-ID')} baris.`));
            const link = makeEl('a', 'btn btn-secondary');
            link.href = table.download.url;
            link.download = table.download.filename;
            link.append(iconEl('#i-download'), makeEl('span', '', `Unduh ${table.download.filename}`));
            foot.appendChild(link);

            panel.append(scroller, foot);
            sheet.appendChild(panel);
            panels.push(panel);
        });

        function select(index, focus) {
            tabButtons.forEach((tab, i) => {
                const active = i === index;
                tab.setAttribute('aria-selected', String(active));
                tab.tabIndex = active ? 0 : -1;
                panels[i].hidden = !active;
            });
            if (focus) tabButtons[index].focus();
        }
        tabButtons.forEach((tab, index) => {
            tab.addEventListener('click', () => select(index, false));
            tab.addEventListener('keydown', (event) => {
                const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
                if (step === undefined) return;
                event.preventDefault();
                select((index + step + tabButtons.length) % tabButtons.length, true);
            });
        });
        select(0, false);
        return sheet;
    }

    function showResults() {
        resultsSection.hidden = false;
        resultsSection.scrollIntoView({ behavior: reducedMotion.matches ? 'auto' : 'smooth', block: 'start' });
    }

    function renderResult(result) {
        const totalRows = result.tables.reduce((sum, t) => sum + t.total_rows, 0);
        const format = result.format === 'excel' ? 'Excel' : 'CSV';
        resultSummary.textContent = `${result.tables.length} tabel, ${totalRows.toLocaleString('id-ID')} baris dibuat sebagai ${format}. Periksa preview, lalu unduh.`;

        downloadAll.replaceChildren();
        if (result.zip) {
            const link = makeEl('a', 'btn btn-primary');
            link.href = result.zip.url;
            link.download = result.zip.filename;
            link.append(iconEl('#i-download'), makeEl('span', '', 'Unduh semua (ZIP)'));
            downloadAll.appendChild(link);
        }
        resultMessages.replaceChildren();
        if (result.warnings && result.warnings.length) {
            resultMessages.appendChild(messageBox('is-warning', 'Perlu diperhatikan', result.warnings));
        }
        previewContainer.replaceChildren(buildSheet(result));
        showResults();
    }

    generateBtn.addEventListener('click', async () => {
        const { tables } = readSchema();
        const payload = {
            tables: tables.map(({ el, ...table }) => table),
            num_rows: defaultRows(),
            database_context: aiContextInput.value.trim() || 'data umum',
            requested_format: document.querySelector('input[name="outputFormat"]:checked')?.value || 'csv',
        };

        setBusy(generateBtn, true, 'Membuat data…');
        try {
            renderResult(await postJSON('/generate-data', payload));
        } catch (error) {
            console.error('Pembuatan data gagal:', error);
            resultSummary.textContent = 'Data belum dibuat.';
            downloadAll.replaceChildren();
            previewContainer.replaceChildren();
            resultMessages.replaceChildren(messageBox('is-error', error.message, error.problems));
            showResults();
        } finally {
            setBusy(generateBtn, false);
        }
    });

    // Mulai dengan satu tabel berisi kolom ID.
    addTableToUI();
    renderRelationMap();
});
