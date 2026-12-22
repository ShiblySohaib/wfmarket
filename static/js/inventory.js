(function () {
    'use strict';

    const { esc, num, icon, api, toast, matcher, prefs, sortable } = WFM;
    const data = WFM.readJson('inventory-data');
    const $ = (id) => document.getElementById(id);
    let items = data.items;
    const sources = new Map(data.sources.map((s) => [s.id, s]));
    const body = $('items-body');

    // ── Table ────────────────────────────────────────────────

    const canAfford = (item) => !item.price || !item.sources.length
        || item.sources.some((id) => sources.get(id)?.balance >= item.price);

    const sort = { key: 'name', dir: 1 };
    const compare = sortable($('items'), sort, {
        name: (i) => i.name,
        category: (i) => i.category,
        quantity: (i) => i.quantity,
        price: (i) => i.price,
    }, render);

    function itemRow(item) {
        const list = item.sources.map((id) => sources.get(id)).filter(Boolean).map((source) => {
            const covers = source.balance >= (item.price || 0);
            return `<span class="pill source ${covers ? 'ok' : 'short'}" title="Balance ${num(source.balance)}">${esc(source.name)}</span>`;
        }).join('');
        return `<tr data-id="${item.id}">
            <td><button class="name link" data-action="edit">${esc(item.name)}</button></td>
            <td class="wide"><span class="pill capital">${esc(item.category)}</span></td>
            <td class="num"><div class="stepper">
                <button data-action="less" aria-label="One less ${esc(item.name)}" ${item.quantity ? '' : 'disabled'}>−</button>
                <span>${num(item.quantity)}</span>
                <button data-action="more" aria-label="One more ${esc(item.name)}">+</button></div></td>
            <td class="num">${item.price == null ? '<span class="faint">–</span>' : `<span class="pill ${canAfford(item) ? 'ok' : 'short'}">${num(item.price)}</span>`}</td>
            <td class="wide"><div class="sources">${list || '<span class="faint">None</span>'}</div></td>
            <td class="end"><button class="icon-button" data-action="edit" title="Edit" aria-label="Edit ${esc(item.name)}">${icon('edit')}</button><button
                class="icon-button danger" data-action="delete" title="Delete" aria-label="Delete ${esc(item.name)}">${icon('trash')}</button></td>
        </tr>`;
    }

    function render() {
        const matches = matcher($('search').value);
        const category = $('category').value;
        const shown = items.filter((item) => (!category || item.category === category)
            && (!$('affordable').checked || canAfford(item))
            && matches(`${item.name} ${item.category} ${item.sources.map((id) => sources.get(id)?.name).join(' ')}`))
            .sort((a, b) => compare(a, b) || a.name.localeCompare(b.name));
        const none = items.length
            ? '<b>No items match these filters</b>'
            : '<b>Your inventory is empty</b>Add the items you can sell, and the Market page will find buyers.';
        body.innerHTML = shown.length ? shown.map(itemRow).join('') : `<tr><td colspan="6" class="empty">${none}</td></tr>`;
        $('summary').textContent = shown.length === items.length
            ? `${num(items.length)} ${items.length === 1 ? 'item' : 'items'}`
            : `${num(shown.length)} of ${num(items.length)} items`;
    }

    ['search', 'category', 'affordable'].forEach((id) => $(id).addEventListener('input', render));

    const replace = (item) => {
        items = items.filter((other) => other.id !== item.id).concat(item);
        render();
    };

    // Steps on one item are sent one after another so quick clicks can't race.
    const pending = new Map();
    function step(item, change) {
        const quantity = Math.max(0, item.quantity + change);
        replace({ ...item, quantity });
        const send = async () => {
            try {
                await api(`/quantity/${item.id}/`, { quantity });
            } catch (error) {
                toast(`${item.name}: ${error.message}`, 'error');
            }
        };
        pending.set(item.id, (pending.get(item.id) || Promise.resolve()).then(send));
    }

    body.addEventListener('click', async (event) => {
        const action = event.target.closest('[data-action]')?.dataset.action;
        if (!action) return;
        const item = items.find((i) => i.id === Number(event.target.closest('tr').dataset.id));
        if (action === 'edit') openForm(item);
        if (action === 'less') step(item, -1);
        if (action === 'more') step(item, 1);
        if (action === 'delete' && window.confirm(`Delete ${item.name} from your inventory?`)) {
            try {
                await api(`/delete/${item.id}/`, {});
                items = items.filter((other) => other.id !== item.id);
                render();
                toast(`${item.name} deleted`);
            } catch (error) {
                toast(error.message, 'error');
            }
        }
    });

    // ── Add and edit form ────────────────────────────────────

    const dialog = $('item-dialog');
    const form = $('item-form');
    const field = form.elements;
    let editing = null;

    function openForm(item) {
        editing = item || null;
        const values = item || { name: '', quantity: 1, ...prefs.get('last-item', { category: 'mod', price: null, sources: [] }) };
        $('form-title').textContent = item ? 'Edit item' : 'Add item';
        $('save-next').hidden = Boolean(item);
        field.name.value = values.name;
        if (![...field.category.options].some((o) => o.value === values.category)) {
            field.category.add(new Option(values.category, values.category));
        }
        field.category.value = values.category;
        field.quantity.value = values.quantity;
        field.price.value = values.price ?? '';
        form.querySelectorAll('[name="source"]').forEach((box) => { box.checked = values.sources.includes(Number(box.value)); });
        $('form-error').textContent = '';
        closeSuggestions();
        if (!dialog.open) dialog.showModal();
        field.name.focus();
    }

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const another = event.submitter?.id === 'save-next';
        const buttons = form.querySelectorAll('button[type="submit"]');
        const payload = {
            name: field.name.value,
            category: field.category.value,
            quantity: field.quantity.value,
            price: field.price.value,
            source_ids: [...form.querySelectorAll('[name="source"]:checked')].map((box) => Number(box.value)),
        };
        buttons.forEach((b) => { b.disabled = true; });
        try {
            const { item } = await api(editing ? `/edit/${editing.id}/` : '/add/', payload);
            toast(editing ? `${item.name} saved` : `${item.name} added`);
            if (!editing) prefs.set('last-item', { category: item.category, price: item.price, sources: item.sources });
            replace(item);
            if (another) openForm();
            else dialog.close();
        } catch (error) {
            $('form-error').textContent = error.message;
        } finally {
            buttons.forEach((b) => { b.disabled = false; });
        }
    });

    $('add-item').addEventListener('click', () => openForm());
    $('cancel').addEventListener('click', () => dialog.close());
    let pressedBackdrop = false;
    dialog.addEventListener('mousedown', (event) => { pressedBackdrop = event.target === dialog; });
    dialog.addEventListener('click', (event) => { if (event.target === dialog && pressedBackdrop) dialog.close(); });

    // ── Name suggestions from warframe.market ────────────────

    const list = $('suggestions');
    let catalog = [];
    let options = [];
    let active = -1;
    api('/api/catalog').then((result) => { catalog = result.items; }).catch(() => {});

    function closeSuggestions() {
        list.hidden = true;
        active = -1;
        field.name.setAttribute('aria-expanded', 'false');
        field.name.removeAttribute('aria-activedescendant');
    }

    function suggest() {
        const query = field.name.value.trim().toLowerCase();
        const words = query.split(/\s+/);
        options = query.length < 2 ? [] : catalog
            .filter((entry) => words.every((word) => entry.name.toLowerCase().includes(word)))
            .sort((a, b) => b.name.toLowerCase().startsWith(query) - a.name.toLowerCase().startsWith(query))
            .slice(0, 8);
        if (!options.length || options[0].name.toLowerCase() === query) return closeSuggestions();
        active = -1;
        list.innerHTML = options.map((o, i) => `<li role="option" id="option-${i}" data-index="${i}">${esc(o.name)}<span class="faint capital">${o.category}</span></li>`).join('');
        list.hidden = false;
        field.name.setAttribute('aria-expanded', 'true');
        field.name.removeAttribute('aria-activedescendant');
    }

    function choose(index) {
        field.name.value = options[index].name;
        field.category.value = options[index].category;
        closeSuggestions();
    }

    field.name.addEventListener('input', suggest);
    field.name.addEventListener('blur', closeSuggestions);
    list.addEventListener('mousedown', (event) => {
        event.preventDefault();
        const option = event.target.closest('li');
        if (option) choose(Number(option.dataset.index));
    });
    field.name.addEventListener('keydown', (event) => {
        if (list.hidden) return;
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            const move = event.key === 'ArrowDown' ? 1 : -1;
            active = active < 0 && move < 0 ? options.length - 1 : (active + move + options.length) % options.length;
            [...list.children].forEach((li, i) => li.setAttribute('aria-selected', i === active));
            field.name.setAttribute('aria-activedescendant', `option-${active}`);
        } else if (event.key === 'Enter' && active >= 0) {
            event.preventDefault();
            choose(active);
        } else if (event.key === 'Escape') {
            event.preventDefault();
            closeSuggestions();
        }
    });

    // ── Match names ──────────────────────────────────────────

    $('match-names').addEventListener('click', async ({ currentTarget: button }) => {
        button.disabled = true;
        try {
            const result = await api('/match-names/', {});
            items = result.items;
            render();
            const count = result.updated.length;
            toast(count ? `${count} ${count === 1 ? 'item' : 'items'} corrected` : 'Every name already matches');
            if (result.unknown.length) toast(`Not matched on warframe.market: ${result.unknown.join(', ')}`, 'error');
        } catch (error) {
            toast(error.message, 'error');
        } finally {
            button.disabled = false;
        }
    });

    render();
})();
