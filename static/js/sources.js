(function () {
    'use strict';

    const { esc, num, icon, api, toast } = WFM;
    const list = document.getElementById('sources-body');
    const form = document.getElementById('source-form');
    let sources = WFM.readJson('sources-data');

    function render() {
        sources.sort((a, b) => a.source_name.localeCompare(b.source_name));
        list.innerHTML = sources.length ? sources.map((s) => `<tr data-id="${s.id}">
            <td><input class="inline" name="source_name" value="${esc(s.source_name)}" maxlength="100" aria-label="Name"></td>
            <td class="num"><input class="inline num" name="balance" value="${num(s.balance)}" inputmode="numeric" aria-label="Balance of ${esc(s.source_name)}"></td>
            <td>${s.items ? `<div class="reach"><span class="meter"><i style="width:${(s.affordable / s.items) * 100}%"></i></span>${s.affordable} of ${s.items}</div>` : '<span class="faint">No items use it</span>'}</td>
            <td class="end"><button class="icon-button danger" data-delete title="Delete" aria-label="Delete ${esc(s.source_name)}">${icon('trash')}</button></td>
        </tr>`).join('') : '<tr><td colspan="4" class="empty"><b>No sources yet</b>Add a syndicate or currency and how much of it you have.</td></tr>';
    }

    const find = (element) => sources.find((s) => s.id === Number(element.closest('tr').dataset.id));

    list.addEventListener('focusin', (event) => { if (event.target.matches('.inline.num')) event.target.select(); });
    list.addEventListener('keydown', (event) => {
        if (!event.target.matches('.inline')) return;
        if (event.key === 'Enter') event.target.blur();
        if (event.key === 'Escape') {
            event.target.value = event.target.defaultValue;
            event.target.blur();
        }
    });
    list.addEventListener('change', async ({ target }) => {
        const source = find(target);
        const value = target.value.trim();
        if (!value) {
            target.value = target.defaultValue;
            return;
        }
        try {
            const saved = await api(`/sources/edit/${source.id}/`, { [target.name]: value });
            Object.assign(source, saved);
            toast(target.name === 'balance' ? `${saved.source_name} is now ${num(saved.balance)}` : `Renamed to ${saved.source_name}`);
            // Redraw this row only, so focus on the next field isn't lost.
            const row = target.closest('tr');
            target.value = target.defaultValue = target.name === 'balance' ? num(saved.balance) : saved.source_name;
            if (source.items) {
                row.querySelector('.reach').innerHTML = `<span class="meter"><i style="width:${(source.affordable / source.items) * 100}%"></i></span>${source.affordable} of ${source.items}`;
            }
        } catch (error) {
            target.value = target.defaultValue;
            toast(error.message, 'error');
        }
    });
    list.addEventListener('click', async (event) => {
        if (!event.target.closest('[data-delete]')) return;
        const source = find(event.target);
        const used = source.items ? ` ${source.items} ${source.items === 1 ? 'item uses' : 'items use'} it and will lose this source.` : '';
        if (!window.confirm(`Delete ${source.source_name}?${used}`)) return;
        try {
            await api(`/sources/delete/${source.id}/`, undefined, 'DELETE');
            sources = sources.filter((s) => s !== source);
            render();
            toast(`${source.source_name} deleted`);
        } catch (error) {
            toast(error.message, 'error');
        }
    });

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        try {
            const saved = await api('/sources/add/', { source_name: form.elements.source_name.value, balance: form.elements.balance.value });
            sources.push(saved);
            render();
            form.reset();
            form.elements.source_name.focus();
            toast(`${saved.source_name} added`);
        } catch (error) {
            toast(error.message, 'error');
        }
    });

    render();
})();
