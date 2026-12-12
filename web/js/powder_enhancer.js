import { app } from '../../../scripts/app.js';
import { api } from '../../../scripts/api.js';
import { installNameKeyedPersistence } from './e2go_persistence.js';
import { markSeparator, setWidgetVisible, widgetSecondaryTextColor, widgetFont, trackWidgetDraw, redrawNodeWidgets } from './e2go_hide_utils.js';

const MAGIC = 'Ideogram 4.6 Magic Prompt';

// A multiline widget at a subgraph boundary is promoted by the frontend even
// when the outer input is wired. Keep connected prompt inputs as plain sockets
// by routing them through a native Reroute inside Powder enhancer groups.
// This is a graph migration, not a renderer override; both renderers and the
// API exporter use the same connections. Disconnected/custom groups stay intact.
function normalizeEnhancerInputs(data) {
    const definitions = data.definitions?.subgraphs;
    if (!Array.isArray(definitions)) return;
    const graphs = [data, ...definitions];
    for (const graph of definitions) {
        if (!graph.nodes?.some(n => n.type === 'PowderPromptEnhancer')) continue;
        if (!Array.isArray(graph.links) || !graph.state) continue;
        const hosts = graphs.flatMap(g => (g.nodes ?? []).filter(n => n.type === graph.id));
        if (!hosts.length) continue;
        for (const port of graph.inputs ?? []) {
            if (port.type !== 'STRING' || port.linkIds?.length !== 1) continue;
            const link = graph.links.find(l => l.id === port.linkIds[0]);
            const target = graph.nodes.find(n => n.id === link?.target_id);
            const slot = target?.inputs?.[link?.target_slot];
            if (target?.type !== 'StringConcatenate' || !['string_a', 'string_b'].includes(slot?.name)) continue;
            if (link.origin_id !== graph.inputNode?.id || slot.link !== link.id) continue;
            const feedsEnhancer = graph.links.some(l => l.origin_id === target.id && l.origin_slot === 0 &&
                graph.nodes.some(n => n.id === l.target_id && n.type === 'PowderPromptEnhancer' &&
                    n.inputs?.[l.target_slot]?.name === 'prompt'));
            if (!feedsEnhancer) continue;
            const bindings = hosts.map(host => ({host, input: host.inputs?.find(i => i.name === port.name)}));
            if (bindings.some(({host, input}) => !input?.widget || input.link == null ||
                !Array.isArray(host.widgets_values) ||
                host.widgets_values.length !== host.inputs.filter(i => i.widget).length)) continue;
            // Keep authored fallback text available if its wire is later removed.
            // The bundled groups use empty fallbacks; do not guess for custom ones.
            if (bindings.some(({host, input}) => {
                const index = host.inputs.filter(i => i.widget).indexOf(input);
                const positional = host.widgets_values[index];
                const named = host.widgets_values_named?.[input.widget.name];
                return (positional != null && positional !== '') || (named != null && named !== '');
            })) continue;
            const nodeId = Math.max(graph.state.lastNodeId ?? 0, ...graph.nodes.map(n => Number(n.id) || 0)) + 1;
            const linkId = Math.max(graph.state.lastLinkId ?? 0, ...graph.links.map(l => Number(l.id) || 0)) + 1;
            graph.nodes.push({id: nodeId, type: 'Reroute', pos: [(target.pos?.[0] ?? 0) - 120,
                (target.pos?.[1] ?? 0) + link.target_slot * 40], size: [75, 26], flags: {}, order: 0, mode: 0,
                properties: {}, inputs: [{name: '', type: '*', link: link.id}],
                outputs: [{name: '', type: 'STRING', links: [linkId], slot_index: 0}]});
            graph.links.push({id: linkId, origin_id: nodeId, origin_slot: 0,
                target_id: link.target_id, target_slot: link.target_slot, type: 'STRING'});
            slot.link = linkId;
            link.target_id = nodeId;
            link.target_slot = 0;
            graph.state.lastNodeId = nodeId;
            graph.state.lastLinkId = linkId;
            const label = slot.name === 'string_a' ? 'prompt' : 'extra instructions';
            port.label ||= label;
            for (const {host, input} of bindings) {
                const widgetName = input.widget.name;
                const widgetIndex = host.inputs.filter(i => i.widget).indexOf(input);
                host.widgets_values.splice(widgetIndex, 1);
                if (host.widgets_values_named) delete host.widgets_values_named[widgetName];
                delete input.widget;
                input.label ||= label;
            }
        }
    }
}

function enhancerNodeForExecution(root, id) {
    const parts = String(id ?? '').split(':');
    let graph = root;
    let node;
    for (let i = 0; i < parts.length; i++) {
        if (!parts[i]) return null;
        node = graph?.getNodeById?.(parts[i]);
        if (!node) return null;
        if (i < parts.length - 1) graph = node.subgraph;
    }
    return node;
}

function installEnhancerDetailControl(host) {
    const graph = host?.subgraph;
    if (!graph || typeof host.addWidget !== 'function') return;
    const enhancer = graph._nodes?.find(n => n.comfyClass === 'PowderPromptEnhancer');
    const input = enhancer?.inputs?.find(i => i.name === 'system_prompt');
    const link = graph.links?.get?.(input?.link);
    const selector = graph.getNodeById?.(link?.origin_id);
    const names = ['MINIMAL', 'SIMPLE', 'HIGH DETAILS', 'SUPER DETAILS'];
    if (selector?.comfyClass !== 'PowderSwitcher' || typeof selector._swActivate !== 'function' ||
        selector._sw?.groups?.length !== 4 ||
        !selector._sw.groups.every((g, i) => g.name === names[i])) return;
    let control = host._powderDetailControl;
    if (!control) {
        control = host.addWidget('combo', 'detail', names[0], value => {
            const index = names.indexOf(value);
            if (index >= 0) host._powderDetailSelector?._swActivate(index);
        }, { values: names, serialize: false });
        control.serialize = false;
        control.options.tooltip = 'Choose the enhancement level. Master prompts remain editable inside the subgraph.';
        host._powderDetailControl = control;
    }
    host._powderDetailSelector = selector;
    const sync = () => {
        if (host._powderDetailSelector !== selector) return;
        const index = selector._sw.groups.findIndex(g => g.on);
        control.value = names[index >= 0 ? index : 0];
        host.setDirtyCanvas?.(true, true);
    };
    if (selector._powderDetailHost !== host) {
        const activate = selector._swActivate;
        selector._swActivate = function(...args) {
            const result = activate.apply(this, args);
            sync();
            return result;
        };
        selector._powderDetailHost = host;
    }
    sync();
}

function installGraphDetailControls(graph) {
    for (const node of graph?._nodes ?? []) {
        if (!node.subgraph) continue;
        installEnhancerDetailControl(node);
        installGraphDetailControls(node.subgraph);
    }
}

app.registerExtension({
    name: 'e2go_nodes.PowderPromptEnhancer',
    afterConfigureGraph() {
        installGraphDetailControls(app.rootGraph ?? app.graph);
    },
    beforeConfigureGraph(data) {
        normalizeEnhancerInputs(data);
        const subgraphs = data.definitions?.subgraphs;
        if (!Array.isArray(subgraphs) || !subgraphs.some(g =>
            g.nodes?.some(n => n.type === 'PowderPromptEnhancer'))) return;
        // Native subgraph serialization can emit null for empty floatingLinks.
        // The frontend's reserved-link collector expects an array on reload.
        for (const graph of [data, ...subgraphs]) {
            if (graph.floatingLinks == null) graph.floatingLinks = [];
        }
    },
    nodeCreated(node) {
        if (node.subgraph) {
            const configure = node.onConfigure;
            node.onConfigure = function(...args) {
                const result = configure?.apply(this, args);
                queueMicrotask(() => installEnhancerDetailControl(this));
                return result;
            };
            queueMicrotask(() => installEnhancerDetailControl(node));
            return;
        }
        if (node.comfyClass === 'PowderPromptVariant') {
            const variant = node.widgets?.find(w => w.name === 'variant');
            if (variant) {
                variant.options ||= {};
                variant.options.getOptionLabel = value => String(value).replace(
                    /^([123]) - /, (_, number) => ({
                        1: '1 · As in image — ',
                        2: '2 · Creative details — ',
                        3: '3 · Creative reinterpretation — ',
                    }[number]));
                variant.options.tooltip = '1: visible content only, no invented details. 2: preserve the scene and add interesting details. 3: a bolder creative variation preserving the main subject. Compact / Extended controls description length.';
            }
            return;
        }
        if (node.comfyClass !== 'PowderPromptEnhancer') return;
        let advanced = false;
        let refresh = () => {};
        const { findW } = installNameKeyedPersistence(node, {
            legacyAlign: (values, names) => Object.fromEntries(names.slice(0, values.length).map((n, i) => [n, values[i]])),
            afterRestore: () => refresh(),
        });
        const original = [...node.widgets];
        const section = (name) => {
            const w = node.addWidget('text', `_enhancer_${name}`, '', () => {});
            w.serialize = false;
            markSeparator(w, name, node, 320);
            return w;
        };
        const mode = section('Mode & context');
        const variation = section('Variation');
        const magic = section('Magic Prompt · Qwen3-VL 8B');
        const output = section('Output');
        const more = node.addWidget('button', 'Advanced ▸', null, () => { advanced = !advanced; refresh(); });
        more.serialize = false;
        const hint = node.addWidget('text', '_enhancer_hint', '', () => {});
        hint.serialize = false;
        hint.type = 'powder_enhancer_hint';
        hint.computeSize = () => [320, 52];
        hint.onPointerDown = () => true;
        hint.draw = function(ctx, n, width, y, height) {
            trackWidgetDraw(this, ctx, n, width, y, height);
            const method = findW('method')?.value;
            const lines = [
                method === MAGIC ? 'Magic: structured JSON; dedicated LoRA required.' : 'Auto / Text: compatible text backend, no Magic LoRA.',
                Number(findW('temperature')?.value) === 0 ? 'Temperature 0: seed does not change wording.' : 'Fixed seed: repeat. Randomize: new wording.',
                node._enhancerStatus || 'Encoder compatibility is checked when this node runs.',
            ];
            ctx.save(); ctx.font = widgetFont(11); ctx.textAlign = 'left';
            ctx.beginPath(); ctx.rect(8, y, width - 16, 52); ctx.clip();
            lines.forEach((text, i) => {
                ctx.fillStyle = i === 2 && node._enhancerError ? '#ef9a9a' : widgetSecondaryTextColor();
                ctx.fillText(text, 10, y + 13 + i * 16);
            });
            ctx.restore();
        };
        const take = (...names) => names.map(findW).filter(Boolean);
        const ordered = [mode, ...take('method', 'task'), variation,
            ...take('seed', 'control_after_generate', 'temperature'), output, ...take('max_length'),
            magic, ...take('magic_lora', 'magic_strength'), more, ...take('cache_mode'), hint];
        node.widgets = [...original.filter(w => !ordered.includes(w)), ...ordered];
        refresh = () => {
            const magicMode = findW('method')?.value === MAGIC;
            for (const w of [magic, ...take('magic_lora', 'magic_strength')]) setWidgetVisible(w, magicMode);
            for (const w of take('cache_mode')) setWidgetVisible(w, advanced);
            more.label = advanced ? 'Advanced ▾' : 'Advanced ▸';
            node.setSize([Math.max(360, node.size[0]), node.computeSize()[1]]);
            redrawNodeWidgets(node);
        };
        for (const w of original) {
            const previous = w.callback;
            w.callback = function(...args) {
                const result = previous?.apply(this, args);
                node._enhancerStatus = ''; node._enhancerError = false;
                refresh(); return result;
            };
        }
        const previousConnections = node.onConnectionsChange;
        node.onConnectionsChange = function(...args) {
            const result = previousConnections?.apply(this, args);
            node._enhancerStatus = ''; node._enhancerError = false;
            refresh(); return result;
        };
        node._enhancerRefresh = refresh;
        refresh();
    },
    setup() {
        api.addEventListener('powder.enhancer.status', ({ detail }) => {
            const node = enhancerNodeForExecution(app.rootGraph ?? app.graph?.rootGraph ?? app.graph, detail.node_id);
            if (node?.comfyClass !== 'PowderPromptEnhancer') return;
            node._enhancerStatus = detail.message;
            node._enhancerError = detail.error;
            const hint = node.widgets?.find(w => w.name === '_enhancer_hint');
            if (hint) hint.options = { ...hint.options, tooltip: detail.message };
            node._enhancerRefresh?.();
        });
    },
});
