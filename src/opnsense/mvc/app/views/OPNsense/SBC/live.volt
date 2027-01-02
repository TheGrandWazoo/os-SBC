{#
 # Copyright (C) 2026 KSA Technologies, LLC
 # All rights reserved.
 #
 # Redistribution and use in source and binary forms, with or without
 # modification, are permitted provided that the following conditions are met:
 #
 # 1. Redistributions of source code must retain the above copyright notice,
 #    this list of conditions and the following disclaimer.
 #
 # 2. Redistributions in binary form must reproduce the above copyright
 #    notice, this list of conditions and the following disclaimer in the
 #    documentation and/or other materials provided with the distribution.
 #
 # THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
 # INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 # AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 # AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 # OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 # SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 # INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 # CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 # ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 # POSSIBILITY OF SUCH DAMAGE.
 #}

{#
 # Services > SBC > Live calls (DES-SBC-0003): live calls, load, bans and
 # each trunk's outbound calls against its limits (DES-SBC-0004 section 8),
 # and the busiest remote-phone sources against the per-source limit
 # (section 11, #106),
 # polled every 5 seconds while the page is visible. Every value is written
 # with .text(), never as HTML: caller and callee come from SIP headers that
 # anyone on the internet can write (THR-SBC-0027).
 #}
<script>
    $(document).ready(function () {
        const POLL_MS = 5000;
        const directions = {
            'trunk-in': "{{ lang._('Inbound from trunk') }}",
            'trunk-out': "{{ lang._('Outbound to trunk') }}",
            'phone-in': "{{ lang._('From remote phone') }}",
            'phone-out': "{{ lang._('To remote phone') }}"
        };
        const states = {
            'ringing': "{{ lang._('Ringing') }}",
            'answered': "{{ lang._('Answered') }}",
            'ending': "{{ lang._('Ending') }}"
        };
        let lastRequests = null;
        let timer = null;

        function duration(seconds) {
            const s = Math.max(0, parseInt(seconds, 10) || 0);
            const h = Math.floor(s / 3600);
            const m = Math.floor((s % 3600) / 60);
            const pad = (n) => String(n).padStart(2, '0');
            return (h > 0 ? h + ':' + pad(m) : m) + ':' + pad(s % 60);
        }

        function when(epoch) {
            return epoch > 0 ? new Date(epoch * 1000).toLocaleString() : "{{ lang._('unknown') }}";
        }

        function cell(text) {
            return $('<td/>').text(text === undefined || text === null ? '' : String(text));
        }

        // carrier is undefined unless a trunk lists media networks, which
        // starts the carrier media relay.
        function showStatus(kamailio, rtpproxy, carrier) {
            const ok = kamailio === 'running' && rtpproxy === 'running' &&
                (carrier === undefined || carrier === 'running');
            let text = "{{ lang._('Kamailio') }}: " + kamailio + ', rtpproxy: ' + rtpproxy;
            if (carrier !== undefined) {
                text += ", {{ lang._('carrier media relay') }}: " + carrier;
            }
            $('#sbc_live_status')
                .toggleClass('alert-danger', !ok)
                .toggleClass('alert-success', ok)
                .text(ok ? "{{ lang._('Kamailio and rtpproxy are running.') }}" : text);
        }

        function showStats(data) {
            if (!data || data.status !== 'ok') {
                showStatus('{{ lang._("no answer") }}', '{{ lang._("no answer") }}');
                return;
            }
            showStatus(data.kamailio, data.rtpproxy, data.carrier_relay);
            const s = data.stats || {};
            const now = Date.now() / 1000;
            let rate = '';
            if (s.sip_requests !== undefined) {
                // A counter that went down means Kamailio restarted.
                if (lastRequests && s.sip_requests >= lastRequests.value && now > lastRequests.time) {
                    rate = ((s.sip_requests - lastRequests.value) / (now - lastRequests.time)).toFixed(1);
                }
                lastRequests = {value: s.sip_requests, time: now};
            }
            const shm = s.shm_total > 0 ? Math.round(100 * s.shm_used / s.shm_total) + ' %' : '';
            const rows = [
                ["{{ lang._('Active calls') }}", s.active_calls],
                ["{{ lang._('Ringing calls') }}", s.ringing_calls],
                ["{{ lang._('Active relay sessions') }}", s.relay_sessions],
                ["{{ lang._('SIP requests per second') }}", rate],
                ["{{ lang._('Failed calls since start (password challenges left out)') }}", s.failed_calls],
                ["{{ lang._('Error replies since start') }}", s.error_replies],
                ["{{ lang._('Banned sources') }}", s.banned_sources],
                ["{{ lang._('Kamailio shared memory used') }}", shm]
            ];
            const $body = $('#sbc_live_load_stats').empty();
            rows.forEach(function (row) {
                $body.append($('<tr/>').append(cell(row[0]), cell(row[1])));
            });
        }

        function showCalls(data) {
            const $body = $('#sbc_live_calls tbody').empty();
            if (!data || data.status !== 'ok') {
                $body.append($('<tr/>').append(cell(data && data.status ? data.status : "{{ lang._('no answer') }}").attr('colspan', 6)));
                $('#sbc_live_calls_total').text('');
                return;
            }
            (data.calls || []).forEach(function (c) {
                const peer = c.trunk || (c.phone ? "{{ lang._('Phone') }} " + c.phone : '');
                const time = c.state === 'ringing' ? duration(c.ringing_for) : duration(c.duration);
                $body.append($('<tr/>').append(
                    cell(directions[c.direction] || c.direction),
                    cell(peer),
                    cell(c.caller),
                    cell(c.callee),
                    cell(states[c.state] || c.state),
                    cell(time)
                ));
            });
            if (!(data.calls || []).length) {
                $body.append($('<tr/>').append(cell("{{ lang._('No calls.') }}").attr('colspan', 6)));
            }
            const shown = (data.calls || []).length;
            $('#sbc_live_calls_total').text(data.total > shown
                ? "{{ lang._('Showing the first %s of %s calls.') }}".replace('%s', shown).replace('%s', data.total)
                : '');
        }

        function showBans(data) {
            const $body = $('#sbc_live_bans tbody').empty();
            if (!data || data.status !== 'ok') {
                $body.append($('<tr/>').append(cell(data && data.status ? data.status : "{{ lang._('no answer') }}").attr('colspan', 3)));
                return;
            }
            (data.bans || []).forEach(function (b) {
                $body.append($('<tr/>').append(cell(b.address), cell(when(b.since)), cell(when(b.until))));
            });
            if (!(data.bans || []).length) {
                $body.append($('<tr/>').append(cell("{{ lang._('No banned sources.') }}").attr('colspan', 3)));
            }
        }

        // Trunk health (ADR-SBC-0024): the helper sends only these three words.
        const healthText = {
            'up': "{{ lang._('Up') }}",
            'down': "{{ lang._('Down') }}",
            'not probed': "{{ lang._('Not probed') }}"
        };

        function showTrunks(data) {
            window.sbcKillSwitch.show(data && data.status === 'ok' ? data.outbound_block : null,
                !!(data && data.status === 'ok'));
            const $body = $('#sbc_live_trunks tbody').empty();
            if (!data || data.status !== 'ok') {
                $body.append($('<tr/>').append(cell(data && data.status ? data.status : "{{ lang._('no answer') }}").attr('colspan', 5)));
                return;
            }
            (data.trunks || []).forEach(function (t) {
                $body.append($('<tr/>').append(
                    cell(t.name),
                    cell(healthText[t.health] || ''),
                    cell(t.outbound_now + ' / ' + t.concurrent_limit),
                    cell(t.last_hour + ' / ' + t.hourly_limit),
                    cell(String(t.refused_last_hour))
                ));
            });
            if (!(data.trunks || []).length) {
                $body.append($('<tr/>').append(cell("{{ lang._('No enabled trunks.') }}").attr('colspan', 5)));
            }
        }

        function showSources(data) {
            const ok = !!(data && data.status === 'ok');
            const $load = $('#sbc_live_load_sources').empty();
            $load.append(
                $('<tr/>').append(cell("{{ lang._('Calls at once allowed from one address') }}"), cell(ok ? data.limit : '')),
                $('<tr/>').append(cell("{{ lang._('Refused by that limit in the last hour') }}"), cell(ok ? data.refused_last_hour : ''))
            );
            const $body = $('#sbc_live_sources tbody').empty();
            if (!ok) {
                $body.append($('<tr/>').append(cell(data && data.status ? data.status : "{{ lang._('no answer') }}").attr('colspan', 2)));
                return;
            }
            (data.sources || []).forEach(function (s) {
                $body.append($('<tr/>').append(cell(s.address), cell(s.calls + ' / ' + data.limit)));
            });
            if (!(data.sources || []).length) {
                $body.append($('<tr/>').append(cell("{{ lang._('No calls from remote phones.') }}").attr('colspan', 2)));
            }
        }

        function poll() {
            clearTimeout(timer);
            if (!document.hidden) {
                ajaxGet('/api/sbc/live/stats', {}, showStats);
                ajaxGet('/api/sbc/live/calls', {}, showCalls);
                ajaxGet('/api/sbc/live/bans', {}, showBans);
                ajaxGet('/api/sbc/live/trunks', {}, showTrunks);
                ajaxGet('/api/sbc/live/sources', {}, showSources);
            }
            timer = setTimeout(poll, POLL_MS);
        }

        document.addEventListener('visibilitychange', function () {
            if (!document.hidden) {
                poll();
            }
        });
        poll();
    });
</script>

<div id="sbc_live_status" class="alert alert-info" role="status">{{ lang._('Loading...') }}</div>
{{ partial('OPNsense/SBC/restart') }}
{{ partial('OPNsense/SBC/killswitch') }}

<section class="page-content-main">
    <div class="content-box">
        <table id="sbc_live_calls" class="table table-condensed table-striped">
            <thead>
                <tr>
                    <th>{{ lang._('Direction') }}</th>
                    <th>{{ lang._('Trunk or phone') }}</th>
                    <th>{{ lang._('Caller') }}</th>
                    <th>{{ lang._('Callee') }}</th>
                    <th>{{ lang._('State') }}</th>
                    <th>{{ lang._('Time') }}</th>
                </tr>
            </thead>
            <tbody></tbody>
        </table>
        <p id="sbc_live_calls_total" class="text-muted"></p>
    </div>
    <div class="content-box">
        <table id="sbc_live_trunks" class="table table-condensed table-striped">
            <thead>
                <tr>
                    <th>{{ lang._('Trunk') }}</th>
                    <th>{{ lang._('Health') }}</th>
                    <th>{{ lang._('Outbound calls now / limit') }}</th>
                    <th>{{ lang._('Calls in the last hour / limit') }}</th>
                    <th>{{ lang._('Refused in the last hour') }}</th>
                </tr>
            </thead>
            <tbody></tbody>
        </table>
    </div>
    <div class="row">
        <div class="col-md-6">
            <div class="content-box">
                <table id="sbc_live_load" class="table table-condensed">
                    <thead><tr><th colspan="2">{{ lang._('Load') }}</th></tr></thead>
                    <tbody id="sbc_live_load_stats"></tbody>
                    <tbody id="sbc_live_load_sources"></tbody>
                </table>
            </div>
            <div class="content-box">
                <table id="sbc_live_sources" class="table table-condensed table-striped">
                    <thead>
                        <tr>
                            <th>{{ lang._('Busiest remote-phone sources') }}</th>
                            <th>{{ lang._('Calls now / limit') }}</th>
                        </tr>
                    </thead>
                    <tbody></tbody>
                </table>
            </div>
        </div>
        <div class="col-md-6">
            <div class="content-box">
                <table id="sbc_live_bans" class="table table-condensed table-striped">
                    <thead>
                        <tr>
                            <th>{{ lang._('Banned source') }}</th>
                            <th>{{ lang._('Since') }}</th>
                            <th>{{ lang._('Ends') }}</th>
                        </tr>
                    </thead>
                    <tbody></tbody>
                </table>
            </div>
        </div>
    </div>
</section>
