/*
 * ChronoScope for Open MCT: two views, "ChronoScope answers" and "ChronoScope fleet", read from a running
 * `chronoscope pilot listen` (GET /answers?format=table and GET /fleet?format=table).
 *
 *   <script src="chronoscope-plugin.js"></script>
 *   openmct.install(ChronoScopePlugin({
 *       url: 'https://chronoscope.ops.local:8787',   // where 'pilot listen' runs
 *       token: '...',                                 // use CHRONOSCOPE_READ_TOKEN: it can read, not mark alarms
 *       refreshSeconds: 30
 *   }));
 *
 * Start the listener with --allow-origin set to Open MCT's own address, or the browser will refuse the reply.
 * The token sits in the page's configuration, so give it only the read-only token, and serve both over HTTPS.
 * Every value is shown as text (never parsed as HTML). Tested with Open MCT 4.3.1 (EXP-023).
 */
(function (root) {
    'use strict';

    var NS = 'chronoscope';
    var CAVEAT = 'Channels that behaved unusually, ranked against the satellite\'s own history. Not the cause. ' +
        'Tested on other satellites, not on yours: check the report\'s plots before acting.';
    var VIEWS = {
        answers: {
            name: 'ChronoScope answers', path: '/answers?format=table',
            columns: [['sent_at', 'Sent (UTC)'], ['satellite', 'Satellite'], ['anomaly_start', 'Anomaly from (UTC)'],
                ['look_first', 'Look first at'], ['top1', '1st'], ['top2', '2nd'], ['top3', '3rd'],
                ['summary', 'Summary'], ['report', 'Report file']]
        },
        fleet: {
            name: 'ChronoScope fleet', path: '/fleet?format=table',
            columns: [['satellite', 'Satellite'], ['stands_out', 'Stands out'], ['unusual', 'Unusual channels'],
                ['expected_by_chance', 'Expected by chance'], ['top', 'Top 3'], ['last_data', 'Latest data (UTC)'],
                ['warnings', 'Warnings'], ['error', 'Not ranked because']]
        }
    };

    function el(tag, text, style) {
        var e = document.createElement(tag);
        if (text !== undefined && text !== null) {
            e.textContent = String(text);
        }
        if (style) {
            e.setAttribute('style', style);
        }
        return e;
    }

    function cell(key, value) {
        if (key === 'stands_out') {
            return value ? 'stands out' : '-';
        }
        if (key === 'expected_by_chance' && typeof value === 'number') {
            return value.toFixed(1);
        }
        return value === null || value === undefined ? '' : value;
    }

    function fetchRows(config, path) {
        return fetch(config.url.replace(/\/+$/, '') + path, {
            headers: { Authorization: 'Bearer ' + config.token },
            credentials: 'omit',
            cache: 'no-store'
        }).then(function (r) {
            if (!r.ok) {
                throw new Error('ChronoScope answered ' + r.status + (r.status === 401 ? ' (check the token)' : ''));
            }
            return r.json();
        });
    }

    function render(element, spec, rows, error) {
        element.textContent = '';
        var box = el('div', null, 'padding:8px;overflow:auto;height:100%;box-sizing:border-box');
        box.appendChild(el('div', CAVEAT, 'opacity:.8;margin-bottom:6px'));
        if (error) {
            box.appendChild(el('div', error, 'color:#ff6b6b;margin:6px 0'));
        }
        var table = el('table', null, 'border-collapse:collapse;width:100%');
        var head = el('tr');
        spec.columns.forEach(function (c) {
            head.appendChild(el('th', c[1], 'text-align:left;padding:3px 6px;border-bottom:1px solid #666'));
        });
        table.appendChild(head);
        (rows || []).forEach(function (row) {
            var tr = el('tr');
            if (row.stands_out) {
                tr.setAttribute('data-stands-out', 'true');
                tr.setAttribute('style', 'background:rgba(255,140,0,.25)');
            }
            spec.columns.forEach(function (c) {
                tr.appendChild(el('td', cell(c[0], row[c[0]]), 'padding:3px 6px;border-bottom:1px solid #444'));
            });
            table.appendChild(tr);
        });
        box.appendChild(table);
        if (!rows || !rows.length) {
            box.appendChild(el('div', error ? '' : 'Nothing yet.', 'margin-top:6px'));
        }
        element.appendChild(box);
    }

    function ChronoScopePlugin(options) {
        var config = Object.assign({ refreshSeconds: 30 }, options || {});
        if (!config.url || !config.token) {
            throw new Error('ChronoScopePlugin needs url and token');
        }
        return function install(openmct) {
            openmct.types.addType(NS + '.view', {
                name: 'ChronoScope view',
                description: 'Affected channels from a ChronoScope listener',
                cssClass: 'icon-tabular-realtime',
                creatable: false
            });
            openmct.objects.addRoot({ namespace: NS, key: 'root' });
            openmct.objects.addProvider(NS, {
                get: function (identifier) {
                    if (identifier.key === 'root') {
                        return Promise.resolve({
                            identifier: identifier, name: 'ChronoScope', type: 'folder', location: 'ROOT',
                            composition: Object.keys(VIEWS).map(function (k) { return { namespace: NS, key: k }; })
                        });
                    }
                    var spec = VIEWS[identifier.key];
                    return Promise.resolve(spec ? {
                        identifier: identifier, name: spec.name, type: NS + '.view', location: NS + ':root'
                    } : undefined);
                }
            });
            openmct.objectViews.addProvider({
                key: NS + '.table',
                name: 'ChronoScope table',
                cssClass: 'icon-tabular-realtime',
                canView: function (domainObject) {
                    return domainObject.type === NS + '.view';
                },
                view: function (domainObject) {
                    var spec = VIEWS[domainObject.identifier.key];
                    var timer = null;
                    var target = null;
                    var last = [];
                    function refresh() {
                        fetchRows(config, spec.path).then(function (rows) {
                            last = rows;
                            render(target, spec, rows, '');
                        }).catch(function (e) {
                            render(target, spec, last, String(e.message || e));
                        });
                    }
                    return {
                        show: function (element) {
                            target = element;
                            render(target, spec, [], 'Loading...');
                            refresh();
                            timer = setInterval(refresh, Math.max(5, config.refreshSeconds) * 1000);
                        },
                        destroy: function () {
                            clearInterval(timer);
                        }
                    };
                }
            });
        };
    }

    root.ChronoScopePlugin = ChronoScopePlugin;
}(typeof window !== 'undefined' ? window : this));
